"""Code-gated apply, precondition check, verification, and rollback writer."""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import sys
from typing import Any

SCRIPTS_DIR = pathlib.Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import fs  # noqa: E402
import plan_fix  # noqa: E402
import why  # noqa: E402


def _writable_envs() -> set[str]:
    raw = os.environ.get("FLAGSMITH_WHY_WRITABLE_ENVS", "")
    return {item.strip().lower() for item in raw.split(",") if item.strip()}


def _is_prod_like(env_name: str) -> bool:
    return "prod" in env_name.lower()


def _normalize_confirmed_envs(env_confirm: str | list[str] | None) -> set[str]:
    if not env_confirm:
        return set()
    items = [env_confirm] if isinstance(env_confirm, str) else list(env_confirm)
    return {part.strip() for item in items for part in str(item).split(",") if part.strip()}


def _check_precondition(plan: dict[str, Any], api_url: str | None = None) -> tuple[bool, str]:
    pattern = (plan.get("option") or {}).get("pattern", "")
    before = plan.get("before") or {}
    env_key = plan.get("environment_key")
    feature = plan.get("feature", "")
    identity = plan.get("identity", "")

    if pattern == "identity_override":
        try:
            cur_ov = fs.run_cli(
                ["flag", "get", feature, "--identifier", identity, "-e", env_key],
                api_url=api_url,
            )
        except fs.CLIError:
            cur_ov = None
        if cur_ov != before.get("identity_override"):
            return False, "Identity override changed since planning; abort and re-plan."
        return True, ""

    if pattern == "segment_condition":
        seg_name = before.get("segment", "")
        cur_seg = fs.get_segment(seg_name, api_url=api_url)
        if cur_seg.get("rules") != before.get("rules"):
            return False, f"Segment {seg_name!r} rules changed since planning; abort and re-plan."
        planned_envs = set(plan.get("affected_environments") or [plan.get("environment", "")])
        try:
            live_envs = plan_fix.find_affected_environments(
                seg_name, plan.get("environment", ""), seg_id=cur_seg.get("id"), api_url=api_url
            )
            extra = [e for e in live_envs if e not in planned_envs]
            if extra:
                return False, f"Segment {seg_name!r} blast radius expanded to {', '.join(extra)}; abort and re-plan."
        except fs.CLIError:
            pass
        return True, ""

    if pattern == "segment_priority":
        rows = fs.list_segment_overrides_for_feature(feature, env_key, api_url=api_url)
        cur_order = [r["segment"]["name"] for r in rows if r.get("segment", {}).get("name")]
        if cur_order != before.get("segment_order"):
            return False, "Segment override priority order changed since planning; abort and re-plan."
        return True, ""

    if pattern == "enable_env":
        cur_flag = fs.run_cli(["flag", "get", feature, "-e", env_key], api_url=api_url)
        if bool(cur_flag.get("enabled")) != bool(before.get("enabled")):
            return False, "Environment flag state changed since planning; abort and re-plan."
        return True, ""

    return True, ""


def _verify_after(plan: dict[str, Any], api_url: str | None = None) -> tuple[bool, dict[str, Any]]:
    pattern = (plan.get("option") or {}).get("pattern", "")
    after = plan.get("after") or {}
    env_name = plan.get("environment", "")
    env_key = plan.get("environment_key")
    feature = plan.get("feature", "")
    identity = plan.get("identity", "")
    traits_dict = plan.get("traits") or {}
    trait_args = [f"{k}={v}" for k, v in traits_dict.items()]

    eval_out = why._evaluate_single(
        env_arg=env_name,
        feature=feature,
        identity=identity,
        trait_args=trait_args,
        api_url=api_url,
        check_siblings=False,
    )
    res = eval_out.get("result") or {}

    if "expected_enabled" in after:
        ok = bool(res.get("enabled")) == bool(after["expected_enabled"])
        return ok, eval_out
    if "enabled" in after:
        ok = bool(res.get("enabled")) == bool(after["enabled"])
        return ok, eval_out
    if pattern == "identity_override" and after.get("identity_override_present") is False:
        try:
            fs.run_cli(["flag", "get", feature, "--identifier", identity, "-e", env_key], api_url=api_url)
            return False, eval_out
        except fs.CLIError:
            return True, eval_out
    if pattern == "segment_priority":
        rows = fs.list_segment_overrides_for_feature(feature, env_key, api_url=api_url)
        cur_order = [r["segment"]["name"] for r in rows if r.get("segment", {}).get("name")]
        return cur_order == after.get("segment_order"), eval_out
    return True, eval_out


def format_rollback_commands(rollback_ops: list[dict[str, Any]]) -> list[str]:
    cmds: list[str] = []
    for op in rollback_ops:
        parts = []
        for arg in op.get("cli_args", []):
            s = str(arg)
            if any(c in s for c in (" ", '"', "'", "{", "[")):
                parts.append(json.dumps(s))
            else:
                parts.append(s)
        cmds.append("flagsmith " + " ".join(parts))
    return cmds


def apply_plan(
    plan: dict[str, Any],
    *,
    confirm_code: str,
    env_confirm: str | list[str] | None = None,
    rollback_out: pathlib.Path | None = None,
    api_url: str | None = None,
    check_precondition_fn: Any = None,
    run_write_fn: Any = None,
    verify_fn: Any = None,
) -> dict[str, Any]:
    """Validate gates, verify preconditions, apply through CLI, verify, and emit rollback."""
    expected_code = plan_fix.compute_plan_code(plan)
    if plan.get("code") != expected_code:
        raise ValueError("Plan integrity check failed: plan code does not match canonical hash.")
    if confirm_code != plan["code"]:
        raise ValueError("Confirmation code mismatch; refusing to write.")

    ops = plan.get("operations") or []
    if not ops:
        return {
            "status": "NOOP",
            "verification": "PASS",
            "scope": plan.get("scope", "identity"),
            "message": "Advisory fix requires no Flagsmith write.",
            "rollback_commands": [],
        }

    pattern = (plan.get("option") or {}).get("pattern", "")
    scope = plan.get("scope") or plan_fix._infer_scope(pattern)
    env_name = plan.get("environment") or ""
    if scope == "project" or pattern == "segment_condition":
        required_envs = list(plan.get("affected_environments") or ([env_name] if env_name else []))
    else:
        required_envs = [env_name] if env_name else []

    blast_radius = f"Blast radius (scope={scope}): affects environments [{', '.join(required_envs)}]."
    print(blast_radius, file=sys.stderr)

    allowed = _writable_envs()
    missing_allow = [e for e in required_envs if e.lower() not in allowed]
    if missing_allow:
        raise ValueError(
            f"Refused (scope={scope}): affected environment(s) {', '.join(missing_allow)} not listed in FLAGSMITH_WHY_WRITABLE_ENVS. {blast_radius}"
        )

    confirmed = _normalize_confirmed_envs(env_confirm)
    missing_prod = [e for e in required_envs if _is_prod_like(e) and e not in confirmed]
    if missing_prod:
        flags_hint = " ".join(f"--env-confirm {e}" for e in missing_prod)
        raise ValueError(
            f"Refused (scope={scope}): production-like affected environment(s) {', '.join(missing_prod)} require {flags_hint}. {blast_radius}"
        )

    pre_fn = check_precondition_fn or _check_precondition
    ok_pre, reason = pre_fn(plan, api_url=api_url)
    if not ok_pre:
        raise ValueError(reason)

    write_fn = run_write_fn or fs.run_write
    applied_results = []
    for op in ops:
        applied_results.append(write_fn(op["cli_args"], api_url=api_url))

    ver_fn = verify_fn or _verify_after
    ok_after, eval_after = ver_fn(plan, api_url=api_url)

    rollback_payload = {
        "plan_id": plan.get("plan_id"),
        "scope": scope,
        "environment": env_name,
        "affected_environments": required_envs,
        "feature": plan.get("feature"),
        "rollback_operations": plan.get("rollback_operations") or [],
    }
    rb_path = rollback_out or pathlib.Path("rollback.json")
    rb_path.write_text(json.dumps(rollback_payload, indent=2), encoding="utf-8")
    rb_cmds = format_rollback_commands(rollback_payload["rollback_operations"])

    return {
        "status": "APPLIED",
        "verification": "PASS" if ok_after else "FAIL",
        "scope": scope,
        "environment": env_name,
        "affected_environments": required_envs,
        "blast_radius": blast_radius,
        "feature": plan.get("feature"),
        "result": (eval_after or {}).get("result"),
        "rollback_file": str(rb_path),
        "rollback_commands": rb_cmds,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="apply_fix.py",
        description="Apply a code-gated Flagsmith fix plan after human confirmation.",
    )
    parser.add_argument("--plan", required=True, help="Path to plan JSON generated by plan_fix.py.")
    parser.add_argument("--confirm", required=True, help="8-character confirmation code from the plan.")
    parser.add_argument(
        "--env-confirm",
        action="append",
        default=[],
        help="Exact production-like affected environment name (repeatable or comma-separated).",
    )
    parser.add_argument("--rollback-out", help="Where to save rollback.json (default next to plan).")
    parser.add_argument("--api-url", help="Override Flagsmith API base URL.")
    args = parser.parse_args(argv)

    try:
        plan_path = pathlib.Path(args.plan)
        plan = json.loads(plan_path.read_text(encoding="utf-8"))
        rb_path = pathlib.Path(args.rollback_out) if args.rollback_out else plan_path.with_name("rollback.json")
        res = apply_plan(
            plan,
            confirm_code=args.confirm.strip(),
            env_confirm=args.env_confirm,
            rollback_out=rb_path,
            api_url=args.api_url,
        )
        print(json.dumps(res, indent=2))
        return 0 if res.get("verification") == "PASS" else 1
    except fs.CLIError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return exc.exit_code
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(f"ERROR: {fs.redact(str(exc))}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
