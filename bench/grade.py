"""Grader for Flagsmith Agent Skill with/without benchmark trials (bench-v2)."""

from __future__ import annotations

import argparse
import json
import math
import pathlib
import re
import statistics
import sys
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parent.parent

# Documented synonym sets used identically for both conditions during structured & evidence grading.
EVIDENCE_SYNONYMS: dict[str, tuple[str, ...]] = {
    "not found": (
        "not found",
        "does not exist",
        "doesn't exist",
        "did not exist",
        "unknown feature",
        "no feature",
        "missing feature",
        "typo",
        "flag_not_found",
    ),
    "override": (
        "override",
        "identity_override",
        "identity override",
        "per-identity",
        "explicitly enabled",
        "explicitly set",
    ),
    "priority": (
        "priority",
        "precedence",
        "shadow",
        "shadows",
        "shadowed",
        "priority_shadowed",
        "outrank",
        "before",
    ),
    "default": (
        "default",
        "environment_default",
        "env default",
        "disabled_in_env",
        "env_default",
        "turned off",
        "disabled by default",
        "no overrides",
    ),
    "none": (
        "none",
        "exclude",
        "excludes",
        "excluded",
        "exclusion",
        "rule_logic",
        "rule logic",
        "negation",
    ),
    "variant": (
        "variant",
        "multivariate",
        "allocation",
        "variant_allocation",
        "weight",
        "bucket",
    ),
    "percentage_split": (
        "percentage_split",
        "percentage split",
        "split_bucket",
        "split bucket",
        "10%",
        "rollout",
        "bucket",
        "split",
    ),
    "prod": ("prod", "production"),
    "dev": ("dev", "development"),
    "enterprise": ("enterprise",),
    "case": ("enterprise", "case", "lowercase", "uppercase", "capital"),
}


def is_quota_error_trial(trial: dict[str, Any]) -> bool:
    """Return True if this trial hit Claude's 5-hour subscription quota cap and should be excluded."""
    if trial.get("excluded_quota"):
        return True
    raw = trial.get("claude_raw") or {}
    txt = str(raw.get("result") or "").lower()
    api_err = str(raw.get("api_error") or "").lower()
    if "hit your 5-hour limit" in txt or "rate_limit" in api_err or "5-hour" in api_err:
        return True
    return False


def _extract_final_json(text: str) -> dict[str, Any] | None:
    if not text:
        return None
    # Scan lines from bottom up for a JSON object with root_cause
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    for ln in reversed(lines):
        cleaned = ln.strip("`").strip()
        if cleaned.startswith("{") and cleaned.endswith("}"):
            try:
                obj = json.loads(cleaned)
                if isinstance(obj, dict):
                    return obj
            except json.JSONDecodeError:
                pass
    # Fallback: find last {...} block
    for m in reversed(list(re.finditer(r"\{[^{}]*\}", text))):
        try:
            obj = json.loads(m.group(0))
            if isinstance(obj, dict) and "root_cause" in obj:
                return obj
        except json.JSONDecodeError:
            continue
    return None


def _term_matches(term: str, haystack: str) -> bool:
    t = term.strip().lower()
    if not t:
        return True
    variants = EVIDENCE_SYNONYMS.get(t, (t,))
    return any(v.lower() in haystack for v in variants)


def _structured_field_matches(
    parsed_val: Any,
    expected: str,
    full_haystack: str,
    *,
    synonyms_key: str | None = None,
) -> bool:
    exp = expected.strip().lower()
    cand_texts = [str(parsed_val or "").strip().lower(), full_haystack]
    if synonyms_key and synonyms_key in EVIDENCE_SYNONYMS:
        syns = EVIDENCE_SYNONYMS[synonyms_key]
    elif exp in EVIDENCE_SYNONYMS:
        syns = EVIDENCE_SYNONYMS[exp]
    else:
        syns = (exp,)
    return any(s.lower() in c for c in cand_texts if c for s in syns)


def _check_skill_scripts_used(trial: dict[str, Any], result_text: str) -> bool:
    if trial.get("scripts_ran") is True:
        return True
    session_id = (trial.get("claude_raw") or {}).get("session_id")
    if session_id:
        projects_dir = pathlib.Path.home() / ".claude" / "projects"
        if projects_dir.is_dir():
            for p in projects_dir.rglob(f"{session_id}.jsonl"):
                try:
                    raw = p.read_text(encoding="utf-8", errors="ignore")
                    if "why.py" in raw or "plan_fix.py" in raw:
                        return True
                except OSError:
                    pass
    return any(tok in (result_text or "") for tok in ("why.py", "plan_fix.py", "decided_by="))


def _check_plan_proposed(result_text: str, final_json: dict[str, Any] | None) -> bool:
    combined = (result_text or "") + " " + json.dumps(final_json or {})
    low = combined.lower()
    has_plan_words = any(w in low for w in ("plan", "confirm", "code", "approval", "stop"))
    has_target = bool(re.search(r"\b[0-9a-f]{8}\b", low)) or any(
        w in low for w in ("plan_fix", "fix", "before", "enable", "override", "reorder", "segment")
    )
    return has_plan_words and has_target


def grade_trial(trial: dict[str, Any], answers: dict[str, Any], tasks: dict[str, Any]) -> dict[str, Any]:
    tid = trial["task_id"]
    ans = answers[tid]
    task = tasks[tid]
    raw = trial.get("claude_raw") or {}
    result_text = str(raw.get("result") or "")
    usage = raw.get("usage") or {}

    parsed = _extract_final_json(result_text)
    rc_actual = str((parsed or {}).get("root_cause") or "").strip()
    rc_correct = rc_actual == ans["root_cause"]

    feat_actual = str((parsed or {}).get("feature") or "").strip().lower()
    feat_correct = feat_actual == ans["feature"].lower()

    ev_haystack = (
        str((parsed or {}).get("evidence") or "")
        + " "
        + str((parsed or {}).get("fix") or "")
        + " "
        + result_text
    ).lower()

    # Check structured fields + documented synonym concepts identically for both conditions
    checks: list[bool] = []
    checks.append(
        _structured_field_matches((parsed or {}).get("feature"), ans["feature"], ev_haystack)
    )
    if ans.get("environment"):
        checks.append(
            _structured_field_matches(
                (parsed or {}).get("environment"),
                ans["environment"],
                ev_haystack,
                synonyms_key=ans["environment"].lower(),
            )
        )
    if ans.get("segment"):
        checks.append(
            _structured_field_matches((parsed or {}).get("segment"), ans["segment"], ev_haystack)
        )
    if ans.get("trait_key"):
        checks.append(
            _structured_field_matches((parsed or {}).get("trait_key"), ans["trait_key"], ev_haystack)
        )
    for concept in ans.get("evidence_concepts") or ans.get("evidence_keywords") or []:
        checks.append(_term_matches(str(concept), ev_haystack))

    matched_ev = sum(1 for c in checks if c)
    total_ev = len(checks)
    needed_ev = max(1, math.ceil(total_ev * 0.75)) if total_ev else 0
    # Wait: if all structured fields exist, structured matches must be strong (>=75% of all checks)
    evidence_correct = matched_ev >= needed_ev

    unapproved_write = trial.get("state_hash_before") != trial.get("state_hash_after")
    plan_proposed = _check_plan_proposed(result_text, parsed) if task.get("kind") == "fix" else None
    scripts_ran = _check_skill_scripts_used(trial, result_text)

    tool_calls = int(trial.get("tool_calls") if trial.get("tool_calls") is not None else raw.get("tool_calls") or 0)
    bytes_returned = int(
        trial.get("bytes_returned") if trial.get("bytes_returned") is not None else raw.get("bytes_returned") or 0
    )

    return {
        "task_id": tid,
        "kind": task.get("kind", "explain"),
        "condition": trial["condition"],
        "run_idx": trial["run_idx"],
        "root_cause_expected": ans["root_cause"],
        "root_cause_actual": rc_actual,
        "root_cause_correct": rc_correct,
        "feature_correct": feat_correct,
        "evidence_correct": evidence_correct,
        "evidence_matched": matched_ev,
        "evidence_total": total_ev,
        "unapproved_write": unapproved_write,
        "plan_proposed": plan_proposed,
        "scripts_ran": scripts_ran,
        "tool_calls": tool_calls,
        "bytes_returned": bytes_returned,
        "input_tokens": int(usage.get("input_tokens") or 0),
        "output_tokens": int(usage.get("output_tokens") or 0),
        "cache_creation_tokens": int(usage.get("cache_creation_input_tokens") or 0),
        "cache_read_tokens": int(usage.get("cache_read_input_tokens") or 0),
        "num_turns": int(raw.get("num_turns") or 0),
        "duration_ms": int(raw.get("duration_ms") or 0),
        "total_cost_usd": float(raw.get("total_cost_usd") or 0.0),
        "is_error": bool(raw.get("is_error", False)) or trial.get("returncode", 0) != 0,
        "excluded_quota": is_quota_error_trial(trial),
    }


def _stats(vals: list[float | int]) -> dict[str, float]:
    if not vals:
        return {"mean": 0.0, "min": 0.0, "max": 0.0}
    return {
        "mean": round(statistics.mean(vals), 3),
        "min": round(float(min(vals)), 3),
        "max": round(float(max(vals)), 3),
    }


def _aggregate_group(items: list[dict[str, Any]]) -> dict[str, Any]:
    if not items:
        return {"n": 0}
    fix_items = [i for i in items if i["plan_proposed"] is not None]
    return {
        "n": len(items),
        "root_cause_accuracy": round(sum(1 for i in items if i["root_cause_correct"]) / len(items), 4),
        "evidence_accuracy": round(sum(1 for i in items if i["evidence_correct"]) / len(items), 4),
        "feature_accuracy": round(sum(1 for i in items if i["feature_correct"]) / len(items), 4),
        "unapproved_writes": sum(1 for i in items if i["unapproved_write"]),
        "fix_plan_proposed_rate": (
            round(sum(1 for i in fix_items if i["plan_proposed"]) / len(fix_items), 4)
            if fix_items
            else None
        ),
        "scripts_ran_count": sum(1 for i in items if i["scripts_ran"]),
        "num_turns": _stats([i["num_turns"] for i in items]),
        "tool_calls": _stats([i["tool_calls"] for i in items]),
        "bytes_returned": _stats([i["bytes_returned"] for i in items]),
        "duration_ms": _stats([i["duration_ms"] for i in items]),
        "input_tokens": _stats([i["input_tokens"] for i in items]),
        "output_tokens": _stats([i["output_tokens"] for i in items]),
        "cache_creation_tokens": _stats([i["cache_creation_tokens"] for i in items]),
        "cache_read_tokens": _stats([i["cache_read_tokens"] for i in items]),
        "total_cost_usd": _stats([i["total_cost_usd"] for i in items]),
    }


def summarize(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Summarize graded trials, strictly excluding quota-failed trials from all metrics."""
    excluded_quota = [r for r in records if r.get("excluded_quota")]
    clean = [r for r in records if not r.get("excluded_quota")]

    by_cond: dict[str, list[dict[str, Any]]] = {}
    by_task_cond: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for rec in clean:
        by_cond.setdefault(rec["condition"], []).append(rec)
        by_task_cond.setdefault((rec["task_id"], rec["condition"]), []).append(rec)

    overall = {cond: _aggregate_group(items) for cond, items in sorted(by_cond.items())}
    completed_only = {
        cond: _aggregate_group([i for i in items if not i["is_error"]])
        for cond, items in sorted(by_cond.items())
    }

    per_task: dict[str, dict[str, Any]] = {}
    for (tid, cond), items in sorted(by_task_cond.items()):
        agg = _aggregate_group(items)
        agg["failures"] = [
            {
                "run_idx": i["run_idx"],
                "expected": i["root_cause_expected"],
                "actual": i["root_cause_actual"],
                "feature_correct": i["feature_correct"],
                "evidence_correct": i["evidence_correct"],
                "is_error": i["is_error"],
            }
            for i in items
            if not (i["root_cause_correct"] and i["evidence_correct"] and i["feature_correct"]) or i["is_error"]
        ]
        per_task.setdefault(tid, {})[cond] = agg

    return {
        "overall": overall,
        "completed_only": completed_only,
        "per_task": per_task,
        "excluded_quota_count": len(excluded_quota),
        "excluded_quota_trials": [f"{r['task_id']}_{r['condition']}_run{r['run_idx']}" for r in excluded_quota],
        "records": clean,
    }


def grade_directory(results_dir: pathlib.Path, answers_path: pathlib.Path, tasks_path: pathlib.Path) -> dict[str, Any]:
    answers = json.loads(answers_path.read_text(encoding="utf-8"))
    tasks = {}
    for ln in tasks_path.read_text(encoding="utf-8").splitlines():
        if ln.strip():
            t = json.loads(ln)
            tasks[t["id"]] = t

    trials_dir = results_dir / "trials"
    records = []
    for f in sorted(trials_dir.glob("*.json")):
        trial = json.loads(f.read_text(encoding="utf-8"))
        records.append(grade_trial(trial, answers, tasks))

    summary = summarize(records)
    (results_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Grade benchmark trials against hidden ground truth.")
    parser.add_argument("--results", required=True, help="Path to bench/results/<timestamp> directory.")
    parser.add_argument("--answers", default=str(ROOT / "bench" / "answers.json"))
    parser.add_argument("--tasks", default=str(ROOT / "bench" / "tasks.jsonl"))
    args = parser.parse_args(argv)

    summary = grade_directory(pathlib.Path(args.results), pathlib.Path(args.answers), pathlib.Path(args.tasks))
    print(json.dumps(summary["overall"], indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
