"""Explain and compare Flagsmith feature flag evaluation outcomes.

Outputs compact JSON (default) or a <=15-line human card (--card) with
result, evaluation path, root cause, top evidence, and fix options.
"""

from __future__ import annotations

import argparse
import difflib
import json
import pathlib
import sys
from typing import Any

SCRIPTS_DIR = pathlib.Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import fs  # noqa: E402
import trace  # noqa: E402


def _resolve_environment(
    env_arg: str | None,
    envs: list[dict[str, Any]],
) -> tuple[dict[str, Any] | None, list[str]]:
    if not envs:
        return None, []
    names = [e["name"] for e in envs if e.get("name")]
    if env_arg:
        for e in envs:
            if e.get("name", "").lower() == env_arg.lower() or e.get("api_key") == env_arg:
                return e, names
        close = difflib.get_close_matches(env_arg, names, n=3, cutoff=0.4)
        return None, close or names

    _, cfg = fs.find_flagsmith_config()
    cfg_env = cfg.get("environment")
    if cfg_env:
        for e in envs:
            if e.get("api_key") == cfg_env or e.get("name", "").lower() == str(cfg_env).lower():
                return e, names
    return envs[0], names


def _evaluate_single(
    *,
    env_arg: str | None,
    feature: str,
    identity: str,
    trait_args: list[str],
    api_url: str | None = None,
    check_siblings: bool = True,
) -> dict[str, Any]:
    envs = fs.list_environments(api_url=api_url)
    target_env, env_candidates = _resolve_environment(env_arg, envs)
    if target_env is None:
        return {
            "feature": feature,
            "environment": env_arg or "",
            "identity": identity,
            "traits": trace.parse_trait_pairs(trait_args),
            "result": {"enabled": False, "value": None, "variant": None, "decided_by": "environment_default"},
            "path": [],
            "root_cause": "ENVIRONMENT_MISMATCH",
            "confidence": "high",
            "evidence": [
                f"Environment {env_arg!r} not found. Available: {', '.join(env_candidates)}."
            ],
            "fix_options": [],
            "cross_check": {"cli_result": None, "agrees": True},
            "mode": "B",
        }

    env_name = target_env["name"]
    env_key = target_env["api_key"]
    doc = fs.get_environment_document(env_name, api_url=api_url)

    cli_traits = trace.parse_trait_pairs(trait_args)
    ident_found, stored_traits, api_overrides = fs.get_identity_state(env_key, identity, api_url=api_url)
    merged_traits = {**stored_traits, **cli_traits}

    # Verify feature existence in doc or project before calling evaluate (avoids generic evaluate error on typos)
    doc_features = {(s.get("feature") or {}).get("name", "").lower() for s in doc.get("feature_states") or []}
    cli_eval = None
    if feature.lower() in doc_features:
        try:
            cli_eval = fs.evaluate_flag(
                feature,
                identity=identity,
                traits=trait_args,
                env_key=env_key,
                api_url=api_url,
            )
        except fs.CLIError:
            cli_eval = None

    project_features = None
    if feature.lower() not in doc_features:
        try:
            project_features = [f["name"] for f in fs.list_features_compact(api_url=api_url) if f.get("name")]
        except fs.CLIError:
            project_features = []

    other_env_active: list[dict[str, Any]] = []
    if check_siblings and feature.lower() in doc_features and len(envs) > 1:
        # Check sibling envs if target env feature looks disabled with no overrides
        target_fs = next(
            (s for s in doc.get("feature_states") or [] if (s.get("feature") or {}).get("name", "").lower() == feature.lower()),
            None,
        )
        has_seg_ov = any(
            (fs_item.get("feature") or {}).get("name", "").lower() == feature.lower()
            for seg in (doc.get("project") or {}).get("segments") or []
            for fs_item in seg.get("feature_states") or []
        )
        if target_fs and not target_fs.get("enabled") and not has_seg_ov and not api_overrides:
            for sib in envs:
                if sib["api_key"] == env_key:
                    continue
                try:
                    sib_eval = fs.evaluate_flag(
                        feature, identity=identity, traits=trait_args, env_key=sib["api_key"], api_url=api_url
                    )
                    if sib_eval.get("enabled"):
                        other_env_active.append(
                            {
                                "environment": sib["name"],
                                "enabled": sib_eval.get("enabled"),
                                "value": sib_eval.get("value"),
                            }
                        )
                except fs.CLIError:
                    pass

    result = trace.trace_flag(
        doc,
        feature,
        identity,
        merged_traits,
        cli_eval=cli_eval,
        api_overrides=api_overrides,
        project_features=project_features,
        other_env_active=other_env_active,
    )
    if not ident_found and not stored_traits:
        result["stored_traits_note"] = "Identity has no stored traits; evaluated using supplied traits only."
    return result


def _first_divergence(left: dict[str, Any], right: dict[str, Any]) -> dict[str, Any]:
    lp = left.get("path") or []
    rp = right.get("path") or []
    for idx in range(max(len(lp), len(rp))):
        l_step = lp[idx] if idx < len(lp) else None
        r_step = rp[idx] if idx < len(rp) else None
        if l_step != r_step:
            step_name = (l_step or r_step or {}).get("step", f"step_{idx}")
            seg = (l_step or r_step or {}).get("segment")
            return {
                "step": step_name,
                "segment": seg,
                "left_matched": l_step.get("matched") if l_step else None,
                "right_matched": r_step.get("matched") if r_step else None,
                "left_failed": l_step.get("failed_condition") if l_step else None,
                "right_failed": r_step.get("failed_condition") if r_step else None,
            }
    if left.get("result") != right.get("result"):
        return {
            "step": "result",
            "segment": None,
            "left_result": left.get("result"),
            "right_result": right.get("result"),
        }
    return {"step": "none", "detail": "Both evaluation paths and outcomes match."}


def build_guard_command(data: dict[str, Any]) -> str:
    """Build deterministic CLI regression-guard command for CI/verification."""
    feat = data.get("feature") or "<feature>"
    ident = data.get("identity") or "<probe>"
    parts = ["flagsmith", "eval", feat, "--identity", ident]
    traits = data.get("traits") or {}
    for k in sorted(traits.keys())[:4]:
        v = traits[k]
        val_s = json.dumps(v) if isinstance(v, str) and any(c in v for c in (" ", '"', "'")) else str(v)
        parts.extend(["--trait", f"{k}={val_s}"])
    parts.append("--test")
    return " ".join(parts)


def format_card(data: dict[str, Any]) -> str:
    """Render a compact <=15-line human diagnosis or comparison card."""
    guard_line = f"Guard: {data.get('guard_command') or build_guard_command(data)}"
    if "comparison" in data:
        comp = data["comparison"]
        left = comp["left"]
        right = comp["right"]
        div = comp["first_divergence"]
        lr = left["result"]
        rr = right["result"]
        lines = [
            f"Compare {left['feature']}: {left['identity']}@{left['environment']} vs {right['identity']}@{right['environment']}.",
            f"Left:  enabled={lr['enabled']} value={lr['value']!r} via {lr['decided_by']} ({left['root_cause']})",
            f"Right: enabled={rr['enabled']} value={rr['value']!r} via {rr['decided_by']} ({right['root_cause']})",
            f"First divergence: step={div.get('step')} segment={div.get('segment') or '-'} (left={div.get('left_matched')}, right={div.get('right_matched')})",
        ]
        if div.get("left_failed"):
            lines.append(f"Left note: {div['left_failed'].get('note', '')}")
        if div.get("right_failed"):
            lines.append(f"Right note: {div['right_failed'].get('note', '')}")
        return "\n".join([*lines[:14], guard_line])

    res = data["result"]
    lines = [
        f"{data['feature']} is {'ON' if res['enabled'] else 'OFF'} (value={res['value']!r}) for {data['identity']} in {data['environment']} due to {data['root_cause']}.",
        f"Result: enabled={res['enabled']} value={res['value']!r} variant={res.get('variant')} decided_by={res['decided_by']} (confidence={data['confidence']})",
    ]
    for p in (data.get("path") or [])[:4]:
        fc = p.get("failed_condition")
        if fc and fc.get("unsupported"):
            status = "unsupported"
        elif p.get("matched"):
            status = "matched"
        elif p.get("matched") is None:
            status = "bucketed" if (fc and fc.get("operator") == "PERCENTAGE_SPLIT") else "unsupported"
        else:
            status = "not matched"
        label = f"{p['step']}" + (f"[{p['segment']} p={p['priority']}]" if p.get("segment") else "")
        extra = f" -> {fc['trait']} {fc['operator']} {fc['expected']!r} (got {fc['actual']!r})" if fc else ""
        lines.append(f"Path: {label}: {status}{extra}")
    lines.append(f"Root cause: {data['root_cause']}")
    for ev in (data.get("evidence") or [])[:2]:
        lines.append(f"Evidence: {ev}")
    if data.get("stored_traits_note"):
        lines.append(f"Note: {data['stored_traits_note']}")
    for opt in (data.get("fix_options") or [])[:3]:
        tag = "writes" if opt.get("writes") else "no write"
        scope = opt.get("scope") or ("project" if opt.get("pattern") == "segment_condition" else ("environment" if opt.get("pattern") in ("segment_priority", "enable_env") else "identity"))
        lines.append(f"Fix {opt['id']} ({tag}, scope={scope}, risk={opt['risk']}): {opt['summary']}")
    has_unsup = data.get("unsupported") or any((p.get("failed_condition") or {}).get("unsupported") for p in (data.get("path") or []))
    if has_unsup and not any("unsupported" in ln.lower() for ln in lines):
        lines.append("Note: Unsupported condition skipped locally; verdict taken from flagsmith evaluate (low confidence).")
    return "\n".join([*lines[:14], guard_line])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="why.py",
        description="Explain why a user/identity receives a Flagsmith feature flag value.",
    )
    parser.add_argument("--env", help="Environment name or SDK key (defaults from flagsmith.json).")
    parser.add_argument("--feature", required=True, help="Feature flag name.")
    parser.add_argument("--identity", required=True, help="Identity identifier.")
    parser.add_argument("--trait", action="append", default=[], help="Trait key=value (repeatable).")
    parser.add_argument("--compare-identity", help="Second identity to compare against.")
    parser.add_argument("--compare-trait", action="append", default=[], help="Traits for --compare-identity.")
    parser.add_argument("--compare-env", help="Second environment to compare against.")
    parser.add_argument("--card", action="store_true", help="Print <=15-line human card instead of JSON.")
    parser.add_argument("--out", help="Write full JSON output to this file path.")
    parser.add_argument("--api-url", help="Override Flagsmith API base URL.")
    args = parser.parse_args(argv)

    try:
        primary = _evaluate_single(
            env_arg=args.env,
            feature=args.feature,
            identity=args.identity,
            trait_args=args.trait,
            api_url=args.api_url,
        )
        if args.compare_identity or args.compare_env:
            secondary = _evaluate_single(
                env_arg=args.compare_env or args.env,
                feature=args.feature,
                identity=args.compare_identity or args.identity,
                trait_args=args.compare_trait if args.compare_identity else args.trait,
                api_url=args.api_url,
            )
            div = _first_divergence(primary, secondary)
            comp_root = primary["root_cause"]
            if args.compare_env and primary["result"] != secondary["result"]:
                comp_root = (
                    "ENVIRONMENT_MISMATCH"
                    if primary["root_cause"] in ("DISABLED_IN_ENV", "ENV_DEFAULT")
                    else primary["root_cause"]
                )
            output: dict[str, Any] = {
                **primary,
                "root_cause": comp_root,
                "guard_command": build_guard_command(primary),
                "comparison": {
                    "left": primary,
                    "right": secondary,
                    "first_divergence": div,
                },
            }
        else:
            output = {**primary, "guard_command": build_guard_command(primary)}

        if args.out:
            pathlib.Path(args.out).write_text(json.dumps(output, indent=2), encoding="utf-8")

        if args.card:
            print(format_card(output))
        else:
            print(json.dumps(output, indent=2))
        return 0
    except fs.CLIError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return exc.exit_code
    except ValueError as exc:
        print(f"ERROR: {fs.redact(str(exc))}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
