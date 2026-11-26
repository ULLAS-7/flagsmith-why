"""Local Flagsmith evaluation trace engine (Mode B).

Evaluates a Flagsmith environment document for one feature and identity+traits,
recording the exact step-by-step path, root cause from the 14-code taxonomy,
evidence, and candidate fix options, and cross-checks against `flagsmith evaluate`.
"""

from __future__ import annotations

import argparse
import difflib
import json
import pathlib
import re
import sys
from typing import Any

ROOT_CAUSE_CODES = (
    "FLAG_NOT_FOUND",
    "ENVIRONMENT_MISMATCH",
    "DISABLED_IN_ENV",
    "ENV_DEFAULT",
    "IDENTITY_OVERRIDE",
    "SEGMENT_MATCHED",
    "TRAIT_MISSING",
    "TRAIT_KEY_MISMATCH",
    "VALUE_MISMATCH",
    "TYPE_MISMATCH",
    "RULE_LOGIC",
    "PRIORITY_SHADOWED",
    "SPLIT_BUCKET",
    "VARIANT_ALLOCATION",
)

SUPPORTED_OPERATORS = frozenset(
    {
        "EQUAL",
        "NOT_EQUAL",
        "GREATER_THAN",
        "GREATER_THAN_INCLUSIVE",
        "LESS_THAN",
        "LESS_THAN_INCLUSIVE",
        "CONTAINS",
        "NOT_CONTAINS",
        "REGEX",
        "IN",
        "MODULO",
        "IS_SET",
        "IS_NOT_SET",
        "PERCENTAGE_SPLIT",
    }
)

_SEMVER_COMPARISON_OPS = frozenset(
    {
        "EQUAL",
        "NOT_EQUAL",
        "GREATER_THAN",
        "GREATER_THAN_INCLUSIVE",
        "LESS_THAN",
        "LESS_THAN_INCLUSIVE",
    }
)

_NUMERIC_OPERATORS = {
    "GREATER_THAN",
    "GREATER_THAN_INCLUSIVE",
    "LESS_THAN",
    "LESS_THAN_INCLUSIVE",
    "MODULO",
}

_UNSUPPORTED_SENTINEL = object()


def parse_cli_trait_value(raw: str) -> Any:
    """Match Flagsmith CLI `typedFieldValue`: bool, int, float, else string."""
    low = raw.lower()
    if low == "true":
        return True
    if low == "false":
        return False
    try:
        return int(raw)
    except ValueError:
        pass
    try:
        return float(raw)
    except ValueError:
        pass
    return raw


def parse_trait_pairs(items: list[str] | None) -> dict[str, Any]:
    traits: dict[str, Any] = {}
    for item in items or []:
        if "=" not in item or item.startswith("="):
            raise ValueError(f"Invalid trait {item!r} (expected key=value)")
        k, v = item.split("=", 1)
        traits[k] = parse_cli_trait_value(v)
    return traits


def _is_number(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool)


def _looks_numeric(s: str) -> bool:
    try:
        float(s)
        return True
    except ValueError:
        return False


_SEMVER_RE = re.compile(
    r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
    r"(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?"
    r"(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?$"
)


def _parse_semver(val: str) -> tuple[int, int, int, tuple[tuple[int, int | str], ...]] | None:
    m = _SEMVER_RE.match(val.strip())
    if not m:
        return None
    pre_raw = m.group(4)
    pre_parts: tuple[tuple[int, int | str], ...] = ()
    if pre_raw:
        parsed_parts: list[tuple[int, int | str]] = []
        for ident in pre_raw.split("."):
            if ident.isdigit():
                if len(ident) > 1 and ident.startswith("0"):
                    return None
                parsed_parts.append((0, int(ident)))
            else:
                parsed_parts.append((1, ident))
        pre_parts = tuple(parsed_parts)
    return int(m.group(1)), int(m.group(2)), int(m.group(3)), pre_parts


def _cmp_semver_tuples(
    a: tuple[int, int, int, tuple[tuple[int, int | str], ...]],
    b: tuple[int, int, int, tuple[tuple[int, int | str], ...]],
) -> int:
    if a[:3] != b[:3]:
        return -1 if a[:3] < b[:3] else 1
    pa, pb = a[3], b[3]
    if not pa and not pb:
        return 0
    if not pa:
        return 1
    if not pb:
        return -1
    for ia, ib in zip(pa, pb):
        if ia != ib:
            return -1 if ia < ib else 1
    if len(pa) == len(pb):
        return 0
    return -1 if len(pa) < len(pb) else 1


def _compare_semver(actual: str, target_with_suffix: str, op: str) -> tuple[bool | None, str | None]:
    target = target_with_suffix[:-7] if target_with_suffix.endswith(":semver") else target_with_suffix
    pt = _parse_semver(target)
    if pt is None or op not in _SEMVER_COMPARISON_OPS:
        return None, "unsupported"
    pa = _parse_semver(actual)
    if pa is None:
        return False, "type_mismatch"
    c = _cmp_semver_tuples(pa, pt)
    if op == "EQUAL":
        return c == 0, None
    if op == "NOT_EQUAL":
        return c != 0, None
    if op == "GREATER_THAN":
        return c > 0, None
    if op == "GREATER_THAN_INCLUSIVE":
        return c >= 0, None
    if op == "LESS_THAN":
        return c < 0, None
    if op == "LESS_THAN_INCLUSIVE":
        return c <= 0, None
    return None, "unsupported"


def _parse_in_values(raw: Any) -> set[str]:
    if isinstance(raw, list):
        return {str(v) for v in raw}
    s = str(raw or "")
    if s.startswith("["):
        try:
            parsed = json.loads(s)
            if isinstance(parsed, list):
                return {str(v) for v in parsed}
        except json.JSONDecodeError:
            pass
    return {part for part in s.split(",")}


def _similar_trait_key(expected: str, traits: dict[str, Any]) -> str | None:
    if not traits:
        return None
    exp_norm = re.sub(r"[^a-z0-9]", "", expected.lower())
    for k in traits:
        if k != expected and (
            k.lower() == expected.lower()
            or re.sub(r"[^a-z0-9]", "", k.lower()) == exp_norm
            or expected.lower() in k.lower()
            or k.lower() in expected.lower()
        ):
            return k
    matches = difflib.get_close_matches(expected, list(traits.keys()), n=1, cutoff=0.6)
    return matches[0] if matches else None


def _get_condition_value(
    prop: str,
    identity: str,
    traits: dict[str, Any],
    doc: dict[str, Any],
) -> tuple[Any, bool]:
    """Return (value, supported). Context paths outside supported set return (None, False)."""
    if prop in traits:
        return traits[prop], True
    if prop == "$.identity.identifier":
        return identity, True
    if prop == "$.environment.name":
        env_name = doc.get("name")
        if env_name is None:
            return None, False
        return env_name, True
    if isinstance(prop, str) and prop.startswith("$."):
        # Includes $.identity.key, $.flags.*, $.environment.key, or arbitrary RFC 9535 paths
        return None, False
    return None, True


_INT_RE = re.compile(r"^-?[0-9]+$")
_FLOAT_RE = re.compile(r"^-?[0-9]+\.[0-9]+$")


def _coerce_flagsmith_context_value(val: Any) -> Any:
    """Replicate flag_engine.context.mappers.map_any_value_to_context_value."""
    if isinstance(val, str):
        if _INT_RE.fullmatch(val):
            return int(val)
        if _FLOAT_RE.fullmatch(val):
            return float(val)
    return val


def _unsupported_condition(
    prop: str,
    op: str,
    target_str: str,
    *,
    actual: Any = None,
    confidence_note: str,
    note: str,
) -> dict[str, Any]:
    return {
        "matched": None,
        "bucketed": False,
        "unsupported": True,
        "trait": prop,
        "operator": op,
        "expected": target_str,
        "actual": actual,
        "reason_hint": None,
        "confidence_note": confidence_note,
        "note": note,
    }


def _eval_condition(
    cond: dict[str, Any],
    identity: str,
    traits: dict[str, Any],
    doc: dict[str, Any],
) -> dict[str, Any]:
    prop = cond.get("property_") if "property_" in cond else cond.get("property", "")
    prop = prop or ""
    op = cond.get("operator", "EQUAL")
    target = cond.get("value")
    target_str = "" if target is None else str(target)

    if op == "PERCENTAGE_SPLIT":
        return {
            "matched": None,
            "bucketed": True,
            "trait": prop or "identity",
            "operator": op,
            "expected": target_str,
            "actual": identity,
            "reason_hint": "SPLIT_BUCKET",
            "note": f"Percentage split ({target_str}%) evaluated by Flagsmith bucketing.",
        }

    # Unsupported operators (anything outside the 14 flag_engine operators)
    if op not in SUPPORTED_OPERATORS:
        return _unsupported_condition(
            prop,
            op,
            target_str,
            confidence_note="unsupported_operator",
            note=f"Operator {op!r} is not supported by offline trace; delegating to CLI.",
        )

    raw_actual, prop_supported = _get_condition_value(prop, identity, traits, doc)
    if not prop_supported:
        return _unsupported_condition(
            prop,
            op,
            target_str,
            confidence_note="unsupported_property",
            note=f"Property {prop!r} cannot be evaluated offline; delegating to CLI.",
        )

    actual = _coerce_flagsmith_context_value(raw_actual)

    if op == "IS_SET":
        ok = actual is not None
        return {
            "matched": ok,
            "bucketed": False,
            "trait": prop,
            "operator": op,
            "expected": "(set)",
            "actual": actual,
            "reason_hint": None if ok else ("TRAIT_KEY_MISMATCH" if _similar_trait_key(prop, traits) else "TRAIT_MISSING"),
            "note": "" if ok else f"Trait {prop!r} is not set.",
        }

    if op == "IS_NOT_SET":
        ok = actual is None
        return {
            "matched": ok,
            "bucketed": False,
            "trait": prop,
            "operator": op,
            "expected": "(not set)",
            "actual": actual,
            "reason_hint": None if ok else "VALUE_MISMATCH",
            "note": "" if ok else f"Trait {prop!r} is set ({actual!r}) but IS_NOT_SET required.",
        }

    if actual is None:
        sim = _similar_trait_key(prop, traits)
        if sim:
            return {
                "matched": False,
                "bucketed": False,
                "trait": prop,
                "operator": op,
                "expected": target_str,
                "actual": None,
                "similar_key": sim,
                "reason_hint": "TRAIT_KEY_MISMATCH",
                "note": f"Expected trait {prop!r}, found similar trait key {sim!r}={traits[sim]!r}.",
            }
        return {
            "matched": False,
            "bucketed": False,
            "trait": prop,
            "operator": op,
            "expected": target_str,
            "actual": None,
            "reason_hint": "TRAIT_MISSING",
            "note": f"Identity has no trait {prop!r}.",
        }

    # Check semver suffix (engine checks isinstance(actual, str) and is_semver(target))
    if target_str.endswith(":semver"):
        if op not in _SEMVER_COMPARISON_OPS:
            return _unsupported_condition(
                prop,
                op,
                target_str,
                actual=actual,
                confidence_note="unsupported_semver_operator",
                note=f"SemVer with operator {op!r} is not supported offline; delegating to CLI.",
            )
        if not isinstance(actual, str):
            if _is_number(actual):
                return {
                    "matched": False,
                    "bucketed": False,
                    "trait": prop,
                    "operator": op,
                    "expected": target_str,
                    "actual": actual,
                    "reason_hint": "TYPE_MISMATCH",
                    "note": f"SemVer {op} expects string version, got {type(actual).__name__} ({actual!r}).",
                }
            return _unsupported_condition(
                prop,
                op,
                target_str,
                actual=actual,
                confidence_note="unsupported_semver_type",
                note=f"SemVer with non-string/non-numeric trait {type(actual).__name__} delegated to CLI.",
            )
        ok, err = _compare_semver(actual, target_str, op)
        if ok is None:
            return _unsupported_condition(
                prop,
                op,
                target_str,
                actual=actual,
                confidence_note="unsupported_semver_target",
                note=f"Invalid or unsupported SemVer rule value {target_str!r}; delegating to CLI.",
            )
        return {
            "matched": ok,
            "bucketed": False,
            "trait": prop,
            "operator": op,
            "expected": target_str,
            "actual": actual,
            "reason_hint": None if ok else ("TYPE_MISMATCH" if err == "type_mismatch" else "VALUE_MISMATCH"),
            "note": "" if ok else f"Semver comparison failed: {actual!r} {op} {target_str!r}.",
        }

    # Detect numeric/type mismatches cleanly
    if op == "MODULO":
        if not _is_number(actual):
            return {
                "matched": False,
                "bucketed": False,
                "trait": prop,
                "operator": op,
                "expected": target_str,
                "actual": actual,
                "reason_hint": "TYPE_MISMATCH",
                "note": f"MODULO requires a numeric trait, got {type(actual).__name__} ({actual!r}).",
            }
        try:
            div_s, rem_s = target_str.split("|")
            ok = (actual % float(div_s)) == float(rem_s)
        except ValueError:
            ok = False
        return {
            "matched": ok,
            "bucketed": False,
            "trait": prop,
            "operator": op,
            "expected": target_str,
            "actual": actual,
            "reason_hint": None if ok else "VALUE_MISMATCH",
            "note": "" if ok else f"Modulo {actual} % {target_str} did not match.",
        }

    if op in _NUMERIC_OPERATORS and isinstance(actual, str) and _looks_numeric(target_str):
        return {
            "matched": False,
            "bucketed": False,
            "trait": prop,
            "operator": op,
            "expected": target_str,
            "actual": actual,
            "reason_hint": "TYPE_MISMATCH",
            "note": f"Numeric {op} expects number, got string {actual!r} vs {target_str!r}.",
        }

    if op == "IN":
        in_vals = _parse_in_values(target)
        cmp_val = str(actual) if type(actual) is int else actual
        ok = isinstance(cmp_val, str) and cmp_val in in_vals
        hint = None
        if not ok:
            if not isinstance(cmp_val, str):
                hint = "TYPE_MISMATCH"
            elif any(v.lower() == str(actual).lower() for v in in_vals):
                hint = "VALUE_MISMATCH"
            else:
                hint = "VALUE_MISMATCH"
        return {
            "matched": ok,
            "bucketed": False,
            "trait": prop,
            "operator": op,
            "expected": target_str,
            "actual": actual,
            "reason_hint": hint,
            "note": "" if ok else f"{actual!r} not in {sorted(in_vals)}.",
        }

    if op == "REGEX":
        try:
            ok = re.compile(target_str).match(str(actual)) is not None
        except re.error:
            ok = False
        return {
            "matched": ok,
            "bucketed": False,
            "trait": prop,
            "operator": op,
            "expected": target_str,
            "actual": actual,
            "reason_hint": None if ok else "VALUE_MISMATCH",
            "note": "" if ok else f"{actual!r} did not match regex {target_str!r}.",
        }

    if op == "NOT_CONTAINS":
        if not isinstance(actual, str):
            return {
                "matched": False,
                "bucketed": False,
                "trait": prop,
                "operator": op,
                "expected": target_str,
                "actual": actual,
                "reason_hint": "TYPE_MISMATCH",
                "note": f"NOT_CONTAINS requires string trait, got {type(actual).__name__}.",
            }
        ok = target_str not in actual
        return {
            "matched": ok,
            "bucketed": False,
            "trait": prop,
            "operator": op,
            "expected": target_str,
            "actual": actual,
            "reason_hint": None if ok else "VALUE_MISMATCH",
            "note": "" if ok else f"{actual!r} contains forbidden substring {target_str!r}.",
        }

    # Cast target_str to actual's type (matching Flagsmith get_casting_function)
    try:
        if isinstance(actual, bool):
            cast_target: Any = target_str not in ("False", "false")
        elif isinstance(actual, int):
            cast_target = int(target_str)
        elif isinstance(actual, float):
            cast_target = float(target_str)
        else:
            cast_target = target_str
    except (TypeError, ValueError):
        return {
            "matched": False,
            "bucketed": False,
            "trait": prop,
            "operator": op,
            "expected": target_str,
            "actual": actual,
            "reason_hint": "TYPE_MISMATCH",
            "note": f"Trait {prop!r} has {type(actual).__name__} {actual!r}, cannot cast target {target_str!r}.",
        }

    # Check string trait vs boolean literal mismatch ("true" vs bool, etc.)
    if isinstance(actual, str) and target_str.lower() in ("true", "false") and actual.lower() in ("true", "false") and actual != target_str:
        pass

    ok = False
    if op == "EQUAL":
        ok = actual == cast_target
    elif op == "NOT_EQUAL":
        ok = actual != cast_target
    elif op == "GREATER_THAN":
        ok = actual > cast_target
    elif op == "GREATER_THAN_INCLUSIVE":
        ok = actual >= cast_target
    elif op == "LESS_THAN":
        ok = actual < cast_target
    elif op == "LESS_THAN_INCLUSIVE":
        ok = actual <= cast_target
    elif op == "CONTAINS":
        ok = isinstance(actual, str) and str(cast_target) in actual

    note = ""
    if not ok:
        if isinstance(actual, str) and isinstance(cast_target, str):
            if actual.lower() == cast_target.lower() and actual != cast_target:
                note = f"Case mismatch: expected {cast_target!r}, got {actual!r}."
            elif actual.strip() == cast_target.strip() and actual != cast_target:
                note = f"Whitespace mismatch: expected {cast_target!r}, got {actual!r}."
            else:
                note = f"Expected {cast_target!r}, got {actual!r}."
        else:
            note = f"Expected {op} {cast_target!r}, got {actual!r}."

    return {
        "matched": ok,
        "bucketed": False,
        "trait": prop,
        "operator": op,
        "expected": target_str,
        "actual": actual,
        "reason_hint": None if ok else "VALUE_MISMATCH",
        "note": note,
    }


def _eval_rule(
    rule: dict[str, Any],
    identity: str,
    traits: dict[str, Any],
    doc: dict[str, Any],
) -> dict[str, Any]:
    rtype = rule.get("type", "ALL")
    cond_results = [_eval_condition(c, identity, traits, doc) for c in (rule.get("conditions") or [])]
    sub_results = [_eval_rule(sr, identity, traits, doc) for sr in (rule.get("rules") or [])]

    if any(c.get("unsupported") for c in cond_results) or any(sr.get("unsupported") for sr in sub_results):
        unsup_conds = [c for c in cond_results if c.get("unsupported")] + [
            fc for sr in sub_results if sr.get("unsupported") for fc in (sr.get("failed_conditions") or [])
        ]
        return {
            "matched": None,
            "bucketed": False,
            "unsupported": True,
            "type": rtype,
            "conditions": cond_results,
            "sub_rules": sub_results,
            "failed_conditions": unsup_conds,
            "rule_logic_failure": False,
        }

    if any(c.get("bucketed") for c in cond_results) or any(sr.get("bucketed") for sr in sub_results):
        return {
            "matched": None,
            "bucketed": True,
            "type": rtype,
            "conditions": cond_results,
            "sub_rules": sub_results,
            "failed_conditions": [c for c in cond_results if c.get("bucketed")],
            "rule_logic_failure": False,
        }

    items_bool = [bool(c["matched"]) for c in cond_results] + [bool(sr["matched"]) for sr in sub_results]
    if not items_bool:
        matched = True
    elif rtype == "ALL":
        matched = all(items_bool)
    elif rtype == "ANY":
        matched = any(items_bool)
    elif rtype == "NONE":
        matched = not any(items_bool)
    else:
        matched = False

    failed_conds: list[dict[str, Any]] = []
    rule_logic_failure = False

    if not matched:
        if rtype == "NONE":
            # In NONE, a condition that matched caused the segment to fail!
            for c in cond_results:
                if c["matched"]:
                    c_copy = dict(c)
                    c_copy["reason_hint"] = "RULE_LOGIC"
                    c_copy["note"] = (
                        f"NONE rule excluded identity because {c['trait']} {c['operator']} {c['expected']!r} matched ({c['actual']!r})."
                    )
                    failed_conds.append(c_copy)
            rule_logic_failure = True
        else:
            for c in cond_results:
                if not c["matched"]:
                    failed_conds.append(c)
            for sr in sub_results:
                if not sr["matched"]:
                    failed_conds.extend(sr["failed_conditions"])
                    if sr.get("rule_logic_failure"):
                        rule_logic_failure = True
            # Multi-condition ALL rule where some matched & non-typo value mismatch occurred -> rule logic if nested or mixed
            if rtype == "ALL" and len(cond_results) >= 2:
                passes = sum(1 for c in cond_results if c["matched"])
                if passes >= 1 and any(sr.get("rule_logic_failure") for sr in sub_results):
                    rule_logic_failure = True

    return {
        "matched": matched,
        "bucketed": False,
        "type": rtype,
        "conditions": cond_results,
        "sub_rules": sub_results,
        "failed_conditions": failed_conds,
        "rule_logic_failure": rule_logic_failure,
    }


def _eval_segment(
    seg: dict[str, Any],
    identity: str,
    traits: dict[str, Any],
    doc: dict[str, Any],
) -> dict[str, Any]:
    rules = seg.get("rules") or []
    if not rules:
        return {"matched": False, "bucketed": False, "unsupported": False, "failed_conditions": [], "rule_logic_failure": False}
    rule_res = [_eval_rule(r, identity, traits, doc) for r in rules]
    if any(r.get("unsupported") for r in rule_res):
        return {
            "matched": None,
            "bucketed": False,
            "unsupported": True,
            "failed_conditions": [fc for r in rule_res if r.get("unsupported") for fc in (r.get("failed_conditions") or [])],
            "rule_logic_failure": False,
        }
    if any(r.get("bucketed") for r in rule_res):
        return {
            "matched": None,
            "bucketed": True,
            "unsupported": False,
            "failed_conditions": [fc for r in rule_res for fc in r.get("failed_conditions", [])],
            "rule_logic_failure": False,
        }
    matched = all(bool(r["matched"]) for r in rule_res)
    failed_conds = [fc for r in rule_res if not r["matched"] for fc in r.get("failed_conditions", [])]
    logic_fail = any(r.get("rule_logic_failure") for r in rule_res if not r["matched"])
    return {
        "matched": matched,
        "bucketed": False,
        "unsupported": False,
        "failed_conditions": failed_conds,
        "rule_logic_failure": logic_fail,
    }


def _infer_option_scope(pattern: str) -> str:
    if pattern == "segment_condition":
        return "project"
    if pattern in ("segment_priority", "enable_env"):
        return "environment"
    return "identity"


def _build_fix_options(
    root_cause: str,
    *,
    feature: str,
    environment: str,
    identity: str,
    failed_cond: dict[str, Any] | None = None,
    winning_segment: dict[str, Any] | None = None,
    shadowed_segment: dict[str, Any] | None = None,
    target_segment: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    opts: list[dict[str, Any]] = []
    idx = 1

    def add(summary: str, writes: bool, risk: str, pattern: str, params: dict[str, Any]) -> None:
        nonlocal idx
        opts.append(
            {
                "id": f"F{idx}",
                "pattern": pattern,
                "scope": _infer_option_scope(pattern),
                "summary": summary,
                "writes": writes,
                "risk": risk,
                "params": params,
            }
        )
        idx += 1

    if root_cause in ("TRAIT_MISSING", "TRAIT_KEY_MISMATCH", "VALUE_MISMATCH", "TYPE_MISMATCH"):
        if failed_cond:
            trait = failed_cond.get("trait", "trait")
            expected = failed_cond.get("expected", "")
            sim_key = failed_cond.get("similar_key")
            if root_cause == "TRAIT_KEY_MISMATCH" and sim_key:
                add(
                    f"Rename app trait {sim_key!r} to {trait!r} in SDK call (no Flagsmith write).",
                    False,
                    "low",
                    "app_trait",
                    {"action": "rename_trait", "from": sim_key, "to": trait},
                )
            elif root_cause == "TYPE_MISMATCH":
                add(
                    f"Send trait {trait!r} as the expected numeric/boolean type in app SDK call (no Flagsmith write).",
                    False,
                    "low",
                    "app_trait",
                    {"action": "fix_trait_type", "trait": trait, "expected": expected},
                )
            else:
                add(
                    f"Send trait {trait}={expected} from the app for {identity} (no Flagsmith write).",
                    False,
                    "low",
                    "app_trait",
                    {"action": "send_trait", "trait": trait, "value": expected},
                )
        if target_segment and failed_cond and root_cause in ("VALUE_MISMATCH",):
            add(
                f"Update segment {target_segment['segment']} condition {failed_cond['trait']} to {failed_cond['actual']!r}.",
                True,
                "medium",
                "segment_condition",
                {
                    "segment": target_segment["segment"],
                    "segment_id": target_segment.get("segment_id"),
                    "trait": failed_cond["trait"],
                    "operator": failed_cond["operator"],
                    "new_value": str(failed_cond["actual"]),
                },
            )
        add(
            f"Add identity override enabling {feature} for {identity} in {environment}.",
            True,
            "low",
            "identity_override",
            {"action": "add", "enabled": True},
        )
    elif root_cause == "IDENTITY_OVERRIDE":
        add(
            f"Remove identity override for {identity} on {feature} in {environment}.",
            True,
            "medium",
            "identity_override",
            {"action": "remove"},
        )
    elif root_cause == "PRIORITY_SHADOWED" and winning_segment and shadowed_segment:
        add(
            f"Reorder segment priorities so {shadowed_segment['segment']} precedes {winning_segment['segment']}.",
            True,
            "medium",
            "segment_priority",
            {
                "promote_segment": shadowed_segment["segment"],
                "above_segment": winning_segment["segment"],
            },
        )
        add(
            f"Add identity override for {identity} on {feature} in {environment}.",
            True,
            "low",
            "identity_override",
            {"action": "add", "enabled": True},
        )
    elif root_cause == "DISABLED_IN_ENV":
        add(
            f"Enable {feature} in {environment} environment default.",
            True,
            "high" if "prod" in environment.lower() else "medium",
            "enable_env",
            {"enabled": True},
        )
        add(
            f"Add identity override enabling {feature} for {identity} in {environment}.",
            True,
            "low",
            "identity_override",
            {"action": "add", "enabled": True},
        )
    elif root_cause == "ENV_DEFAULT":
        # Feature is already ON by environment default; offer identity override if disabling for one user
        add(
            f"Add identity override disabling {feature} for {identity} in {environment}.",
            True,
            "low",
            "identity_override",
            {"action": "add", "enabled": False},
        )
    elif root_cause == "RULE_LOGIC" and target_segment:
        add(
            f"Review {target_segment['segment']} rule logic (ALL/ANY/NONE) or add identity override for {identity}.",
            True,
            "low",
            "identity_override",
            {"action": "add", "enabled": True},
        )
    elif root_cause in ("ENVIRONMENT_MISMATCH",):
        add(
            f"Enable {feature} in {environment} or switch query to the target environment.",
            True,
            "high" if "prod" in environment.lower() else "medium",
            "enable_env",
            {"enabled": True},
        )
    return opts


def _find_identity_override(
    doc: dict[str, Any],
    feature: str,
    identity: str,
    api_overrides: list[dict[str, Any]] | None = None,
) -> dict[str, Any] | None:
    env_key = doc.get("api_key", "")
    composite = f"{env_key}_{identity}"
    for ov in doc.get("identity_overrides") or []:
        ov_states = ov.get("identity_features") or ov.get("feature_states") or []
        if ov.get("identifier") == identity or ov.get("identity_uuid") == identity:
            for fs in ov_states:
                if (fs.get("feature") or {}).get("name", "").lower() == feature.lower():
                    return {
                        "enabled": bool(fs.get("enabled")),
                        "value": fs.get("feature_state_value"),
                    }
        if ov.get("composite_key") == composite:
            for fs in ov_states:
                if (fs.get("feature") or {}).get("name", "").lower() == feature.lower():
                    return {
                        "enabled": bool(fs.get("enabled")),
                        "value": fs.get("feature_state_value"),
                    }
    for fs in api_overrides or []:
        fname = (fs.get("feature_name") or (fs.get("feature") or {}).get("name") if isinstance(fs.get("feature"), dict) else "") or ""
        if fname.lower() == feature.lower():
            return {
                "enabled": bool(fs.get("enabled")),
                "value": fs.get("feature_state_value"),
            }
    return None


def _parse_cli_decided_by(cli_reason: str) -> str | None:
    if not cli_reason:
        return None
    if cli_reason in ("STATIC", "DEFAULT"):
        return "environment_default"
    if cli_reason == "TARGETING_MATCH; segment=identity_overrides":
        return "identity_override"
    if cli_reason.startswith("TARGETING_MATCH"):
        return "segment_override"
    if cli_reason.startswith("SPLIT"):
        return "split"
    return None


def _build_cross_check(
    cli_eval: dict[str, Any] | None,
    *,
    decided_by: str,
    local_enabled: bool,
    local_value: Any,
    check_value: bool = True,
    is_multivariate: bool = False,
) -> tuple[dict[str, Any], bool]:
    """Compare local trace result and decided_by against `flagsmith evaluate`."""
    agrees = True
    if cli_eval and check_value:
        agrees = (cli_eval.get("enabled") == local_enabled) and (cli_eval.get("value") == local_value)
    cli_decided_by = _parse_cli_decided_by((cli_eval or {}).get("reason", ""))
    if cli_decided_by is None:
        decider_agrees: bool | None = None
    elif decided_by == "split" and cli_decided_by in ("split", "segment_override", "environment_default"):
        decider_agrees = True
    elif is_multivariate and cli_decided_by == "split":
        decider_agrees = True
    else:
        decider_agrees = cli_decided_by == decided_by
    if decider_agrees is False:
        agrees = False
    return {"cli_result": cli_eval, "agrees": agrees, "decider_agrees": decider_agrees}, agrees


def trace_flag(
    doc: dict[str, Any],
    feature: str,
    identity: str,
    traits: dict[str, Any],
    *,
    cli_eval: dict[str, Any] | None = None,
    api_overrides: list[dict[str, Any]] | None = None,
    project_features: list[str] | None = None,
    other_env_active: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Trace evaluation path and root cause for one feature and identity."""
    env_name = doc.get("name") or "unknown"
    feature_states = doc.get("feature_states") or []
    env_fs = next(
        (fs for fs in feature_states if (fs.get("feature") or {}).get("name", "").lower() == feature.lower()),
        None,
    )

    if env_fs is None:
        all_names = sorted(
            {
                *((fs.get("feature") or {}).get("name", "") for fs in feature_states),
                *(project_features or []),
            }
            - {""}
        )
        close = difflib.get_close_matches(feature, all_names, n=3, cutoff=0.45)
        evidence = [f"Feature {feature!r} does not exist in environment {env_name!r}."]
        if close:
            evidence.append(f"Close matches: {', '.join(close)}.")
        return {
            "feature": feature,
            "environment": env_name,
            "identity": identity,
            "traits": traits,
            "result": {"enabled": False, "value": None, "variant": None, "decided_by": "environment_default"},
            "path": [],
            "root_cause": "FLAG_NOT_FOUND",
            "confidence": "high",
            "evidence": evidence,
            "fix_options": [],
            "cross_check": {"cli_result": cli_eval, "agrees": True, "decider_agrees": None},
            "mode": "B",
        }

    canonical_feature = (env_fs.get("feature") or {}).get("name", feature)
    is_multivariate = (env_fs.get("feature") or {}).get("type") == "MULTIVARIATE" or bool(
        env_fs.get("multivariate_feature_state_values")
    )

    path: list[dict[str, Any]] = []

    # 1. Identity override check
    id_override = _find_identity_override(doc, canonical_feature, identity, api_overrides=api_overrides)
    if id_override is not None:
        path.append(
            {
                "step": "identity_override",
                "matched": True,
                "segment": None,
                "priority": None,
                "failed_condition": None,
            }
        )
        local_enabled = id_override["enabled"]
        local_value = id_override["value"]
        cross_check, ok_all = _build_cross_check(
            cli_eval,
            decided_by="identity_override",
            local_enabled=local_enabled,
            local_value=local_value,
            is_multivariate=is_multivariate,
        )
        return {
            "feature": canonical_feature,
            "environment": env_name,
            "identity": identity,
            "traits": traits,
            "result": {
                "enabled": local_enabled,
                "value": local_value,
                "variant": cli_eval.get("variant") if cli_eval else None,
                "decided_by": "identity_override",
            },
            "path": path,
            "root_cause": "IDENTITY_OVERRIDE",
            "confidence": "high" if ok_all else "low",
            "evidence": [f"Identity override for {identity!r} sets enabled={local_enabled}, value={local_value!r}."],
            "fix_options": _build_fix_options(
                "IDENTITY_OVERRIDE", feature=canonical_feature, environment=env_name, identity=identity
            ),
            "cross_check": cross_check,
            "mode": "B",
        }

    path.append(
        {
            "step": "identity_override",
            "matched": False,
            "segment": None,
            "priority": None,
            "failed_condition": None,
        }
    )

    # 2. Segment overrides in priority order (lowest priority int wins)
    seg_overrides: list[dict[str, Any]] = []
    for seg in (doc.get("project") or {}).get("segments") or []:
        for fs in seg.get("feature_states") or []:
            if (fs.get("feature") or {}).get("name", "").lower() == canonical_feature.lower():
                prio = (fs.get("feature_segment") or {}).get("priority")
                seg_overrides.append(
                    {
                        "segment_id": seg.get("id"),
                        "segment": seg.get("name"),
                        "priority": prio if prio is not None else 999999,
                        "seg_obj": seg,
                        "fs": fs,
                    }
                )
    seg_overrides.sort(key=lambda item: item["priority"])

    matched_segments: list[dict[str, Any]] = []
    failed_segments: list[dict[str, Any]] = []
    bucketed_segments: list[dict[str, Any]] = []
    unsupported_segments: list[dict[str, Any]] = []

    for ov in seg_overrides:
        seg_res = _eval_segment(ov["seg_obj"], identity, traits, doc)
        first_fail = seg_res["failed_conditions"][0] if seg_res["failed_conditions"] else None
        fc_out = None
        if first_fail:
            fc_out = {
                "trait": first_fail.get("trait"),
                "operator": first_fail.get("operator"),
                "expected": first_fail.get("expected"),
                "actual": first_fail.get("actual"),
                "note": first_fail.get("note", ""),
            }
            if first_fail.get("unsupported"):
                fc_out["unsupported"] = True
        step_entry = {
            "step": "segment_override",
            "matched": seg_res["matched"],
            "segment": ov["segment"],
            "segment_id": ov["segment_id"],
            "priority": ov["priority"],
            "failed_condition": fc_out,
            "_raw_fail": first_fail,
            "_all_fails": seg_res["failed_conditions"],
            "_rule_logic_failure": seg_res.get("rule_logic_failure", False),
            "_unsupported": bool(seg_res.get("unsupported")),
            "_fs": ov["fs"],
        }
        path.append(
            {
                "step": step_entry["step"],
                "matched": step_entry["matched"],
                "segment": step_entry["segment"],
                "priority": step_entry["priority"],
                "failed_condition": step_entry["failed_condition"],
            }
        )
        if seg_res.get("unsupported"):
            unsupported_segments.append(step_entry)
        elif seg_res["bucketed"]:
            bucketed_segments.append(step_entry)
        elif seg_res["matched"]:
            matched_segments.append(step_entry)
        else:
            failed_segments.append(step_entry)

    # Unsupported construct guard: never guess or overclaim past an unsupported condition
    if unsupported_segments and (
        not matched_segments or unsupported_segments[0]["priority"] <= matched_segments[0]["priority"]
    ):
        u = unsupported_segments[0]
        uf = u.get("failed_condition") or {}
        cli_enabled = cli_eval.get("enabled") if cli_eval else bool(env_fs.get("enabled"))
        cli_value = cli_eval.get("value") if cli_eval else env_fs.get("feature_state_value")
        cli_variant = cli_eval.get("variant") if cli_eval else None
        cli_reason = (cli_eval or {}).get("reason", "")
        cli_decided_by = _parse_cli_decided_by(cli_reason) or "environment_default"
        if cli_decided_by == "segment_override":
            unsup_code = "VARIANT_ALLOCATION" if cli_variant else "SEGMENT_MATCHED"
        elif cli_decided_by == "split":
            unsup_code = "VARIANT_ALLOCATION" if (is_multivariate or cli_variant) else "SPLIT_BUCKET"
        else:
            unsup_code = "ENV_DEFAULT" if cli_enabled else "DISABLED_IN_ENV"
        cross_check, _ = _build_cross_check(
            cli_eval,
            decided_by=cli_decided_by,
            local_enabled=bool(cli_enabled),
            local_value=cli_value,
            check_value=False,
            is_multivariate=is_multivariate,
        )
        return {
            "feature": canonical_feature,
            "environment": env_name,
            "identity": identity,
            "traits": traits,
            "result": {
                "enabled": bool(cli_enabled),
                "value": cli_value,
                "variant": cli_variant,
                "decided_by": cli_decided_by,
            },
            "path": path,
            "root_cause": unsup_code,
            "confidence": "low",
            "unsupported": True,
            "evidence": [
                f"Segment {u['segment']!r} uses unsupported construct ({uf.get('trait', '')} {uf.get('operator', '')}); not traced locally.",
                f"Took verdict from flagsmith evaluate (enabled={cli_enabled}, value={cli_value!r}, reason={cli_reason or 'n/a'}).",
            ],
            "fix_options": [],
            "cross_check": cross_check,
            "mode": "B",
        }

    # Check if a PERCENTAGE_SPLIT segment was hit (never re-implement bucketing locally!)
    if bucketed_segments and not matched_segments:
        b = bucketed_segments[0]
        cli_enabled = cli_eval.get("enabled") if cli_eval else bool(env_fs.get("enabled"))
        cli_value = cli_eval.get("value") if cli_eval else env_fs.get("feature_state_value")
        cli_variant = cli_eval.get("variant") if cli_eval else None
        reason = (cli_eval or {}).get("reason", "")
        included = "TARGETING_MATCH" in reason
        cross_check, _ = _build_cross_check(
            cli_eval,
            decided_by="split",
            local_enabled=bool(cli_enabled),
            local_value=cli_value,
            check_value=False,
            is_multivariate=is_multivariate,
        )
        return {
            "feature": canonical_feature,
            "environment": env_name,
            "identity": identity,
            "traits": traits,
            "result": {
                "enabled": cli_enabled,
                "value": cli_value,
                "variant": cli_variant,
                "decided_by": "split",
            },
            "path": path,
            "root_cause": "SPLIT_BUCKET",
            "confidence": "high" if cli_eval else "medium",
            "evidence": [
                f"Segment {b['segment']!r} uses PERCENTAGE_SPLIT ({b['failed_condition']['expected']}%).",
                f"CLI evaluation outcome: enabled={cli_enabled}, value={cli_value!r} ({'included' if included else 'excluded'}).",
            ],
            "fix_options": [],
            "cross_check": cross_check,
            "mode": "B",
        }

    # Check if one or more segments matched
    if matched_segments:
        winner = matched_segments[0]
        win_fs = winner["_fs"]
        win_enabled = bool(win_fs.get("enabled"))
        win_value = win_fs.get("feature_state_value")
        win_variants = win_fs.get("multivariate_feature_state_values") or []

        # Priority shadowed if a lower-priority matching segment had a different outcome
        shadowed = next(
            (
                m
                for m in matched_segments[1:]
                if bool(m["_fs"].get("enabled")) != win_enabled
                or m["_fs"].get("feature_state_value") != win_value
            ),
            None,
        )

        # If winning context has multivariate variants, defer variant choice to CLI evaluate
        if (is_multivariate or win_variants) and cli_eval:
            out_enabled = cli_eval.get("enabled", win_enabled)
            out_value = cli_eval.get("value", win_value)
            out_variant = cli_eval.get("variant")
            root_cause = "PRIORITY_SHADOWED" if shadowed else "VARIANT_ALLOCATION"
            evidence = [
                f"Segment {winner['segment']!r} (priority {winner['priority']}) matched and allocated variant {out_variant!r}."
            ]
            if shadowed:
                evidence.append(
                    f"Shadowed lower-priority matching segment {shadowed['segment']!r} (priority {shadowed['priority']})."
                )
            cross_check, ok_all = _build_cross_check(
                cli_eval,
                decided_by="segment_override",
                local_enabled=bool(out_enabled),
                local_value=out_value,
                check_value=False,
                is_multivariate=True,
            )
            return {
                "feature": canonical_feature,
                "environment": env_name,
                "identity": identity,
                "traits": traits,
                "result": {
                    "enabled": out_enabled,
                    "value": out_value,
                    "variant": out_variant,
                    "decided_by": "segment_override",
                },
                "path": path,
                "root_cause": root_cause,
                "confidence": "high" if ok_all else "low",
                "evidence": evidence[:3],
                "fix_options": _build_fix_options(
                    root_cause,
                    feature=canonical_feature,
                    environment=env_name,
                    identity=identity,
                    winning_segment=winner,
                    shadowed_segment=shadowed,
                ),
                "cross_check": cross_check,
                "mode": "B",
            }

        cross_check, ok_all = _build_cross_check(
            cli_eval,
            decided_by="segment_override",
            local_enabled=win_enabled,
            local_value=win_value,
            is_multivariate=is_multivariate,
        )

        if shadowed:
            evidence = [
                f"Higher-priority segment {winner['segment']!r} (priority {winner['priority']}) sets enabled={win_enabled}, value={win_value!r}.",
                f"Lower-priority matching segment {shadowed['segment']!r} (priority {shadowed['priority']}) was shadowed.",
            ]
            root_cause = "PRIORITY_SHADOWED"
        else:
            evidence = [
                f"Segment {winner['segment']!r} (priority {winner['priority']}) matched and sets enabled={win_enabled}, value={win_value!r}."
            ]
            root_cause = "SEGMENT_MATCHED"

        return {
            "feature": canonical_feature,
            "environment": env_name,
            "identity": identity,
            "traits": traits,
            "result": {
                "enabled": win_enabled,
                "value": win_value,
                "variant": cli_eval.get("variant") if cli_eval else None,
                "decided_by": "segment_override",
            },
            "path": path,
            "root_cause": root_cause,
            "confidence": "high" if ok_all else "low",
            "evidence": evidence[:3],
            "fix_options": _build_fix_options(
                root_cause,
                feature=canonical_feature,
                environment=env_name,
                identity=identity,
                winning_segment=winner,
                shadowed_segment=shadowed,
            ),
            "cross_check": cross_check,
            "mode": "B",
        }

    # 3. Environment default
    env_enabled = bool(env_fs.get("enabled"))
    env_value = env_fs.get("feature_state_value")
    env_variants = env_fs.get("multivariate_feature_state_values") or []
    path.append(
        {
            "step": "environment_default",
            "matched": True,
            "segment": None,
            "priority": None,
            "failed_condition": None,
        }
    )

    if (is_multivariate or env_variants) and cli_eval and not failed_segments:
        out_enabled = cli_eval.get("enabled", env_enabled)
        out_value = cli_eval.get("value", env_value)
        out_variant = cli_eval.get("variant")
        cross_check, ok_all = _build_cross_check(
            cli_eval,
            decided_by="environment_default",
            local_enabled=bool(out_enabled),
            local_value=out_value,
            check_value=False,
            is_multivariate=True,
        )
        return {
            "feature": canonical_feature,
            "environment": env_name,
            "identity": identity,
            "traits": traits,
            "result": {
                "enabled": out_enabled,
                "value": out_value,
                "variant": out_variant,
                "decided_by": "environment_default",
            },
            "path": path,
            "root_cause": "VARIANT_ALLOCATION",
            "confidence": "high" if ok_all else "low",
            "evidence": [
                f"Environment default multivariate allocation selected variant {out_variant!r} (value={out_value!r})."
            ],
            "fix_options": [],
            "cross_check": cross_check,
            "mode": "B",
        }

    cross_check, ok_all = _build_cross_check(
        cli_eval,
        decided_by="environment_default",
        local_enabled=env_enabled,
        local_value=env_value,
        check_value=not (is_multivariate or env_variants),
        is_multivariate=(is_multivariate or bool(env_variants)),
    )

    # Determine root cause from failed segment overrides if any exist
    if failed_segments:
        priority_order = [
            "RULE_LOGIC",
            "TRAIT_KEY_MISMATCH",
            "TYPE_MISMATCH",
            "VALUE_MISMATCH",
            "TRAIT_MISSING",
        ]
        chosen_seg = failed_segments[0]
        chosen_fail = chosen_seg.get("_raw_fail")
        chosen_code = None

        for cand_seg in failed_segments:
            if cand_seg.get("_rule_logic_failure"):
                chosen_seg = cand_seg
                chosen_fail = cand_seg.get("_raw_fail")
                chosen_code = "RULE_LOGIC"
                break

        if chosen_code is None:
            for code in priority_order:
                found = False
                for cand_seg in failed_segments:
                    for fcond in cand_seg.get("_all_fails") or []:
                        if fcond.get("reason_hint") == code:
                            chosen_seg = cand_seg
                            chosen_fail = fcond
                            chosen_code = code
                            found = True
                            break
                    if found:
                        break
                if found:
                    break

        if chosen_code is None:
            chosen_code = "VALUE_MISMATCH" if chosen_fail else ("ENV_DEFAULT" if env_enabled else "DISABLED_IN_ENV")

        evidence = [
            f"Segment {chosen_seg['segment']!r} (priority {chosen_seg['priority']}) did not match."
        ]
        if chosen_fail and chosen_fail.get("note"):
            evidence.append(chosen_fail["note"])
        evidence.append(f"Fell back to environment default: enabled={env_enabled}, value={env_value!r}.")

        return {
            "feature": canonical_feature,
            "environment": env_name,
            "identity": identity,
            "traits": traits,
            "result": {
                "enabled": cli_eval.get("enabled", env_enabled) if cli_eval else env_enabled,
                "value": cli_eval.get("value", env_value) if cli_eval else env_value,
                "variant": cli_eval.get("variant") if cli_eval else None,
                "decided_by": "environment_default",
            },
            "path": path,
            "root_cause": chosen_code,
            "confidence": "high" if ok_all else "low",
            "evidence": evidence[:3],
            "fix_options": _build_fix_options(
                chosen_code,
                feature=canonical_feature,
                environment=env_name,
                identity=identity,
                failed_cond=chosen_fail,
                target_segment=chosen_seg,
            ),
            "cross_check": cross_check,
            "mode": "B",
        }

    # No segment overrides on this feature at all: check sibling envs for ENVIRONMENT_MISMATCH
    if not env_enabled and other_env_active:
        active = other_env_active[0]
        return {
            "feature": canonical_feature,
            "environment": env_name,
            "identity": identity,
            "traits": traits,
            "result": {
                "enabled": env_enabled,
                "value": env_value,
                "variant": None,
                "decided_by": "environment_default",
            },
            "path": path,
            "root_cause": "ENVIRONMENT_MISMATCH",
            "confidence": "high" if ok_all else "low",
            "evidence": [
                f"{canonical_feature} is disabled with no overrides in {env_name!r}, but active in {active['environment']!r} (enabled={active['enabled']}, value={active['value']!r})."
            ],
            "fix_options": _build_fix_options(
                "ENVIRONMENT_MISMATCH", feature=canonical_feature, environment=env_name, identity=identity
            ),
            "cross_check": cross_check,
            "mode": "B",
        }

    # Final fallback: environment default decided the result.
    # ENV_DEFAULT = enabled by environment default (no overrides, env default is ON)
    # DISABLED_IN_ENV = env default is OFF and no overrides exist
    final_code = "ENV_DEFAULT" if env_enabled else "DISABLED_IN_ENV"
    return {
        "feature": canonical_feature,
        "environment": env_name,
        "identity": identity,
        "traits": traits,
        "result": {
            "enabled": env_enabled,
            "value": env_value,
            "variant": cli_eval.get("variant") if cli_eval else None,
            "decided_by": "environment_default",
        },
        "path": path,
        "root_cause": final_code,
        "confidence": "high" if ok_all else "low",
        "evidence": [
            f"No identity or segment overrides exist for {canonical_feature}; environment {env_name!r} default is enabled={env_enabled}, value={env_value!r}."
        ],
        "fix_options": _build_fix_options(
            final_code, feature=canonical_feature, environment=env_name, identity=identity
        ),
        "cross_check": cross_check,
        "mode": "B",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="trace.py",
        description="Trace a Flagsmith environment document JSON offline for a feature and identity.",
    )
    parser.add_argument("--doc", required=True, help="Path to saved environment document JSON file.")
    parser.add_argument("--feature", required=True, help="Feature name to trace.")
    parser.add_argument("--identity", required=True, help="Identity identifier.")
    parser.add_argument("--trait", action="append", default=[], help="Trait key=value (repeatable).")
    args = parser.parse_args(argv)
    try:
        doc = json.loads(pathlib.Path(args.doc).read_text(encoding="utf-8"))
        traits = parse_trait_pairs(args.trait)
        out = trace_flag(doc, args.feature, args.identity, traits)
        print(json.dumps(out, indent=2))
        return 0
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
