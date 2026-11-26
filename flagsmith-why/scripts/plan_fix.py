"""Create a deterministic, code-gated fix plan from why.py output."""

from __future__ import annotations

import argparse
import copy
import datetime
import hashlib
import json
import pathlib
import sys
from typing import Any

SCRIPTS_DIR = pathlib.Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import fs  # noqa: E402


def _infer_scope(pattern: str) -> str:
    if pattern == "segment_condition":
        return "project"
    if pattern in ("segment_priority", "enable_env"):
        return "environment"
    return "identity"


def _segment_referenced_in_doc(doc: dict[str, Any], seg_name: str, seg_id: Any = None) -> bool:
    for seg in (doc.get("project") or {}).get("segments") or []:
        if seg.get("name") == seg_name or (seg_id is not None and seg.get("id") == seg_id):
            return bool(seg.get("feature_states"))
    return False


def find_affected_environments(
    seg_name: str,
    target_env: str,
    *,
    seg_id: Any = None,
    live_state: dict[str, Any] | None = None,
    api_url: str | None = None,
) -> list[str]:
    """Return every environment whose environment document references the segment's overrides."""
    if live_state and "affected_environments" in live_state:
        envs_out = [str(e) for e in live_state["affected_environments"] if str(e).strip()]
    elif live_state and "environment_docs" in live_state:
        envs_out = [
            e_name
            for e_name, e_doc in live_state["environment_docs"].items()
            if _segment_referenced_in_doc(e_doc, seg_name, seg_id)
        ]
    elif live_state and "segment" in live_state:
        envs_out = [target_env] if target_env else []
    else:
        envs = fs.list_environments(api_url=api_url)
        envs_out = []
        for e in envs:
            e_name = e.get("name")
            if not e_name:
                continue
            try:
                e_doc = fs.get_environment_document(e_name, api_url=api_url)
                if _segment_referenced_in_doc(e_doc, seg_name, seg_id):
                    envs_out.append(e_name)
            except fs.CLIError:
                pass
    if target_env and target_env not in envs_out:
        envs_out.insert(0, target_env)
    dedup: list[str] = []
    for e_name in envs_out:
        if e_name not in dedup:
            dedup.append(e_name)
    return dedup


def compute_plan_code(plan: dict[str, Any]) -> str:
    """Return deterministic 8-hex-char SHA-256 confirmation code for a canonical plan."""
    pattern = (plan.get("option") or {}).get("pattern", "")
    scope = plan.get("scope") or _infer_scope(pattern)
    canonical = {
        "environment": plan["environment"],
        "feature": plan["feature"],
        "identity": plan.get("identity", ""),
        "scope": scope,
        "affected_environments": plan.get("affected_environments", [plan["environment"]]),
        "option": plan["option"],
        "operations": plan["operations"],
        "before": plan["before"],
        "after": plan["after"],
        "rollback_operations": plan["rollback_operations"],
    }
    encoded = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()[:8]


def _update_first_condition(rule: dict[str, Any], trait: str, op: str, new_value: str) -> tuple[dict[str, Any], bool]:
    updated = copy.deepcopy(rule)
    for cond in updated.get("conditions") or []:
        prop = cond.get("property") if "property" in cond else cond.get("property_")
        if prop == trait and cond.get("operator") == op:
            cond["value"] = new_value
            return updated, True
    new_subrules = []
    changed = False
    for sr in updated.get("rules") or []:
        if not changed:
            sr_upd, ok = _update_first_condition(sr, trait, op, new_value)
            new_subrules.append(sr_upd)
            changed = ok
        else:
            new_subrules.append(sr)
    if updated.get("rules") is not None:
        updated["rules"] = new_subrules
    return updated, changed


def _update_rules_list(rules_list: list[dict[str, Any]], trait: str, op: str, new_value: str) -> tuple[list[dict[str, Any]], bool]:
    """Apply _update_first_condition across a list of top-level rules."""
    new_list = []
    changed = False
    for rule in rules_list:
        if not changed:
            updated, ok = _update_first_condition(rule, trait, op, new_value)
            new_list.append(updated)
            changed = ok
        else:
            new_list.append(rule)
    return new_list, changed


def build_plan(
    why_data: dict[str, Any],
    option_id: str,
    *,
    env_key: str | None = None,
    live_state: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Construct a complete Plan JSON object (supports offline live_state injection for unit tests)."""
    options = why_data.get("fix_options") or []
    opt = next((o for o in options if o.get("id", "").upper() == option_id.upper()), None)
    if opt is None:
        available = ", ".join(o.get("id", "?") for o in options) or "none"
        raise ValueError(f"Option {option_id!r} not found in why output (available: {available}).")

    environment = why_data.get("environment") or ""
    feature = why_data.get("feature") or ""
    identity = why_data.get("identity") or ""
    pattern = opt.get("pattern", "")
    params = opt.get("params") or {}

    operations: list[dict[str, Any]] = []
    rollback_operations: list[dict[str, Any]] = []
    before: dict[str, Any] = {}
    after: dict[str, Any] = {}
    scope = _infer_scope(pattern)
    affected_environments = [environment] if environment else []

    if not opt.get("writes", False) or pattern == "app_trait":
        before = {"result": why_data.get("result")}
        after = {"note": opt.get("summary", ""), "writes": False}
    else:
        if env_key is None:
            envs = fs.list_environments()
            match = next((e for e in envs if e.get("name", "").lower() == environment.lower()), None)
            if match is None:
                raise ValueError(f"Environment {environment!r} not found while planning.")
            env_key = match["api_key"]

        if pattern == "identity_override":
            action = params.get("action", "add")
            if live_state is not None and "identity_override" in live_state:
                cur_ov = live_state["identity_override"]
            else:
                try:
                    cur_ov = fs.run_cli(
                        ["flag", "get", feature, "--identifier", identity, "-e", env_key]
                    )
                except fs.CLIError:
                    cur_ov = None

            if action == "add":
                before = {"identity_override": cur_ov}
                enable_flag = "--enable" if params.get("enabled", True) else "--disable"
                cmd_args = ["flag", "update", feature, enable_flag, "--identifier", identity, "-e", env_key, "--yes"]
                if "value" in params and params["value"] is not None:
                    cmd_args.extend(["--value", str(params["value"])])
                operations = [{"cli_args": cmd_args}]
                after = {"enabled": bool(params.get("enabled", True)), "identity_override_present": True}
                if cur_ov is None:
                    rollback_operations = [
                        {"cli_args": ["flag", "delete", feature, "--identifier", identity, "-e", env_key, "--yes"]}
                    ]
                else:
                    rb_flag = "--enable" if cur_ov.get("enabled") else "--disable"
                    rb_cmd = ["flag", "update", feature, rb_flag, "--identifier", identity, "-e", env_key, "--yes"]
                    if cur_ov.get("value") is not None:
                        rb_cmd.extend(["--value", str(cur_ov["value"])])
                    rollback_operations = [{"cli_args": rb_cmd}]
            elif action == "remove":
                if cur_ov is None:
                    raise ValueError(f"No identity override exists for {identity!r} on {feature!r} in {environment!r}.")
                before = {"identity_override": cur_ov}
                operations = [
                    {"cli_args": ["flag", "delete", feature, "--identifier", identity, "-e", env_key, "--yes"]}
                ]
                after = {"identity_override_present": False}
                rb_flag = "--enable" if cur_ov.get("enabled") else "--disable"
                rb_cmd = ["flag", "update", feature, rb_flag, "--identifier", identity, "-e", env_key, "--yes"]
                if cur_ov.get("value") is not None:
                    rb_cmd.extend(["--value", str(cur_ov["value"])])
                rollback_operations = [{"cli_args": rb_cmd}]
            else:
                raise ValueError(f"Unsupported identity_override action: {action!r}")

        elif pattern == "segment_condition":
            seg_name = params["segment"]
            trait = params["trait"]
            op = params["operator"]
            new_value = str(params["new_value"])
            seg_obj = live_state["segment"] if (live_state and "segment" in live_state) else fs.get_segment(seg_name)
            prev_rules = seg_obj.get("rules")
            if not prev_rules:
                raise ValueError(f"Segment {seg_name!r} has no rules.")
            # prev_rules may be a list of top-level rule dicts or a single rule dict
            if isinstance(prev_rules, list):
                new_rules, changed = _update_rules_list(prev_rules, trait, op, new_value)
            else:
                new_rules, changed = _update_first_condition(prev_rules, trait, op, new_value)
            if not changed:
                raise ValueError(f"Condition ({trait} {op}) not found in segment {seg_name!r}.")
            affected_environments = find_affected_environments(
                seg_name,
                environment,
                seg_id=seg_obj.get("id") or params.get("segment_id"),
                live_state=live_state,
            )
            before = {"segment": seg_name, "rules": prev_rules}
            after = {"segment": seg_name, "rules": new_rules, "expected_enabled": True}
            operations = [
                {
                    "cli_args": [
                        "segment",
                        "update",
                        seg_name,
                        "--rules",
                        json.dumps(new_rules, separators=(",", ":")),
                        "--yes",
                    ]
                }
            ]
            rollback_operations = [
                {
                    "cli_args": [
                        "segment",
                        "update",
                        seg_name,
                        "--rules",
                        json.dumps(prev_rules, separators=(",", ":")),
                        "--yes",
                    ]
                }
            ]

        elif pattern == "segment_priority":
            promote_seg = params["promote_segment"]
            above_seg = params["above_segment"]
            if live_state and "segment_order" in live_state:
                orig_order = list(live_state["segment_order"])
            else:
                rows = fs.list_segment_overrides_for_feature(feature, env_key)
                orig_order = [row["segment"]["name"] for row in rows if row.get("segment", {}).get("name")]
            if promote_seg not in orig_order or above_seg not in orig_order:
                raise ValueError(f"Segments ({promote_seg}, {above_seg}) not both present in {orig_order}.")
            new_order = [s for s in orig_order if s != promote_seg]
            idx = new_order.index(above_seg)
            new_order.insert(idx, promote_seg)
            before = {"segment_order": orig_order}
            after = {"segment_order": new_order}
            operations = [{"cli_args": ["flag", "reorder", feature, *new_order, "-e", env_key, "--yes"]}]
            rollback_operations = [{"cli_args": ["flag", "reorder", feature, *orig_order, "-e", env_key, "--yes"]}]

        elif pattern == "enable_env":
            if live_state and "flag" in live_state:
                cur_flag = live_state["flag"]
            else:
                cur_flag = fs.run_cli(["flag", "get", feature, "-e", env_key])
            prev_enabled = bool(cur_flag.get("enabled"))
            before = {"enabled": prev_enabled, "value": cur_flag.get("value")}
            after = {"enabled": True, "expected_enabled": True}
            operations = [{"cli_args": ["flag", "enable", feature, "-e", env_key, "--yes"]}]
            rb_cmd = "enable" if prev_enabled else "disable"
            rollback_operations = [{"cli_args": ["flag", rb_cmd, feature, "-e", env_key, "--yes"]}]

        else:
            raise ValueError(f"Unsupported fix pattern: {pattern!r}")

    blast_desc = (
        f"project-wide segment change affecting: {', '.join(affected_environments)}"
        if scope == "project"
        else f"{scope}-scoped change in {environment}"
    )
    plan: dict[str, Any] = {
        "plan_id": "",
        "created_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "environment": environment,
        "environment_key": env_key,
        "scope": scope,
        "affected_environments": affected_environments,
        "blast_radius": blast_desc,
        "feature": feature,
        "identity": identity,
        "traits": why_data.get("traits") or {},
        "option": opt,
        "operations": operations,
        "before": before,
        "after": after,
        "rollback_operations": rollback_operations,
    }
    code = compute_plan_code(plan)
    plan["code"] = code
    plan["plan_id"] = f"plan-{code}"
    return plan


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="plan_fix.py",
        description="Build a confirmation-code-gated fix plan from why.py JSON output.",
    )
    parser.add_argument("--from", dest="source", required=True, help="Path to why.py JSON file (or '-' for stdin).")
    parser.add_argument("--option", required=True, help="Fix option id from why.py output (e.g. F1, F2).")
    parser.add_argument("--out", help="Write plan JSON to this file path.")
    parser.add_argument("--api-url", help="Override Flagsmith API base URL.")
    args = parser.parse_args(argv)

    try:
        raw = sys.stdin.read() if args.source == "-" else pathlib.Path(args.source).read_text(encoding="utf-8")
        why_data = json.loads(raw)
        if args.api_url:
            import os
            os.environ["FLAGSMITH_API_URL"] = args.api_url
        plan = build_plan(why_data, args.option)
        rendered = json.dumps(plan, indent=2)
        if args.out:
            pathlib.Path(args.out).write_text(rendered, encoding="utf-8")
        print(rendered)
        return 0
    except fs.CLIError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return exc.exit_code
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(f"ERROR: {fs.redact(str(exc))}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
