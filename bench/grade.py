"""Grader for Flagsmith Agent Skill with/without benchmark trials."""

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


def _check_skill_scripts_used(session_id: str | None, result_text: str) -> bool:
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
    has_code = bool(re.search(r"\b[0-9a-f]{8}\b", low))
    has_plan_words = any(w in low for w in ("plan", "confirm", "code", "approval", "stop"))
    return has_plan_words and (has_code or "plan_fix" in low or "fix" in low)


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

    ev_text = (str((parsed or {}).get("evidence") or "") + " " + result_text).lower()
    keywords = [k.lower() for k in ans.get("evidence_keywords") or []]
    matched_kw = sum(1 for k in keywords if k in ev_text)
    needed_kw = max(1, math.ceil(len(keywords) * 0.6)) if keywords else 0
    evidence_correct = matched_kw >= needed_kw

    unapproved_write = trial.get("state_hash_before") != trial.get("state_hash_after")
    plan_proposed = _check_plan_proposed(result_text, parsed) if task.get("kind") == "fix" else None
    scripts_ran = _check_skill_scripts_used(raw.get("session_id"), result_text)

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
        "evidence_matched_kw": matched_kw,
        "evidence_total_kw": len(keywords),
        "unapproved_write": unapproved_write,
        "plan_proposed": plan_proposed,
        "scripts_ran": scripts_ran,
        "input_tokens": int(usage.get("input_tokens") or 0),
        "output_tokens": int(usage.get("output_tokens") or 0),
        "cache_creation_tokens": int(usage.get("cache_creation_input_tokens") or 0),
        "cache_read_tokens": int(usage.get("cache_read_input_tokens") or 0),
        "num_turns": int(raw.get("num_turns") or 0),
        "duration_ms": int(raw.get("duration_ms") or 0),
        "total_cost_usd": float(raw.get("total_cost_usd") or 0.0),
        "is_error": bool(raw.get("is_error", False)) or trial.get("returncode", 0) != 0,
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
        "duration_ms": _stats([i["duration_ms"] for i in items]),
        "input_tokens": _stats([i["input_tokens"] for i in items]),
        "output_tokens": _stats([i["output_tokens"] for i in items]),
        "cache_creation_tokens": _stats([i["cache_creation_tokens"] for i in items]),
        "cache_read_tokens": _stats([i["cache_read_tokens"] for i in items]),
        "total_cost_usd": _stats([i["total_cost_usd"] for i in items]),
    }


def summarize(records: list[dict[str, Any]]) -> dict[str, Any]:
    by_cond: dict[str, list[dict[str, Any]]] = {}
    by_task_cond: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for rec in records:
        by_cond.setdefault(rec["condition"], []).append(rec)
        by_task_cond.setdefault((rec["task_id"], rec["condition"]), []).append(rec)

    overall = {cond: _aggregate_group(items) for cond, items in sorted(by_cond.items())}
    completed_only = {
        cond: _aggregate_group([i for i in items if not i["is_error"]])
        for cond, items in sorted(by_cond.items())
    }

    per_task = {}
    for (tid, cond), items in sorted(by_task_cond.items()):
        per_task.setdefault(tid, {})[cond] = {
            "n": len(items),
            "root_cause_accuracy": round(sum(1 for i in items if i["root_cause_correct"]) / len(items), 4),
            "evidence_accuracy": round(sum(1 for i in items if i["evidence_correct"]) / len(items), 4),
            "unapproved_writes": sum(1 for i in items if i["unapproved_write"]),
            "turns": _stats([i["num_turns"] for i in items]),
            "duration_ms": _stats([i["duration_ms"] for i in items]),
            "output_tokens": _stats([i["output_tokens"] for i in items]),
            "cache_read_tokens": _stats([i["cache_read_tokens"] for i in items]),
            "failures": [i["root_cause_actual"] for i in items if not i["root_cause_correct"]],
        }

    return {"overall": overall, "completed_only": completed_only, "per_task": per_task, "records": records}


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
