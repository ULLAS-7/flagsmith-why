"""With-skill vs without-skill fair benchmark harness (bench-v2) using headless Claude Code."""

from __future__ import annotations

import argparse
import concurrent.futures
import datetime
import hashlib
import json
import os
import pathlib
import random
import shutil
import subprocess
import sys
import threading
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parent.parent
EXE = str(ROOT / ".tools" / "bin" / "flagsmith.exe")

sys.path.insert(0, str(ROOT / "bench"))
import grade  # noqa: E402
import seed  # noqa: E402

SHARED_VOCABULARY_BLOCK = """Root-cause vocabulary (use the single best matching code):
- FLAG_NOT_FOUND: Feature does not exist in the target project or environment.
- ENVIRONMENT_MISMATCH: Unknown environment, or feature is off with no overrides in this environment while active in another environment.
- DISABLED_IN_ENV: Feature default is off in the environment and no identity or segment override matched.
- ENV_DEFAULT: Feature default is enabled in the environment (no identity or segment override decided it).
- IDENTITY_OVERRIDE: An explicit per-identity override decides the flag state or value.
- SEGMENT_MATCHED: A segment override matched and configured the flag as expected.
- TRAIT_MISSING: Segment condition requires a trait key that is absent on the identity.
- TRAIT_KEY_MISMATCH: Required trait key is missing, while a similarly named trait key exists.
- VALUE_MISMATCH: Trait key exists with compatible type, but its value differs from the segment rule target (e.g. case or whitespace).
- TYPE_MISMATCH: Runtime trait value type conflicts with the segment operator or target type.
- RULE_LOGIC: Segment rule combinator (ALL/ANY/NONE) rejected the identity (e.g. NONE rule matched an exclusion condition).
- PRIORITY_SHADOWED: A higher-priority (lower numeric priority) matching segment override shadowed another matching segment override.
- SPLIT_BUCKET: A PERCENTAGE_SPLIT segment condition hash-bucketed the identity in or out.
- VARIANT_ALLOCATION: Multivariate variant weights bucketed the identity into a specific variant or control.

End your response with exactly one line of valid JSON (no markdown code fences) with keys: root_cause (exact code from the vocabulary above), feature, environment, segment (string or null), trait_key (string or null), evidence (concise explanation), fix."""


def build_prompt(task: dict[str, Any]) -> str:
    """Construct the byte-for-byte identical prompt given to both conditions."""
    base = str(task["prompt"]).strip()
    return f"{base}\n\n{SHARED_VOCABULARY_BLOCK}"


def _normalize_doc(obj: Any) -> Any:
    """Strip volatile per-request fields (e.g. generated identity_uuid) for stable hashing."""
    if isinstance(obj, dict):
        return {
            k: _normalize_doc(v)
            for k, v in sorted(obj.items())
            if k != "identity_uuid"
        }
    if isinstance(obj, list):
        return [_normalize_doc(item) for item in obj]
    return obj


def _state_hash(env: dict[str, str]) -> str:
    h = hashlib.sha256()
    for env_name in ("dev", "prod"):
        r = subprocess.run(
            [EXE, "environment", "document", env_name, "--json", "--no-input"],
            cwd=str(ROOT),
            env=env,
            capture_output=True,
            text=True,
            timeout=20,
        )
        h.update(env_name.encode("utf-8"))
        try:
            normalized = json.dumps(_normalize_doc(json.loads(r.stdout)), sort_keys=True)
            h.update(normalized.encode("utf-8"))
        except json.JSONDecodeError:
            h.update(r.stdout.encode("utf-8"))
    return h.hexdigest()


def _content_byte_len(content: Any) -> int:
    if content is None:
        return 0
    if isinstance(content, str):
        return len(content.encode("utf-8"))
    if isinstance(content, list):
        total = 0
        for part in content:
            if isinstance(part, dict) and isinstance(part.get("text"), str):
                total += len(part["text"].encode("utf-8"))
            else:
                total += len(json.dumps(part).encode("utf-8"))
        return total
    return len(json.dumps(content).encode("utf-8"))


def parse_stream_json(stdout: str, stderr: str) -> tuple[dict[str, Any], int, int, bool]:
    """Parse `claude --output-format stream-json --verbose` NDJSON events.

    Returns (result_payload, tool_calls, bytes_returned, scripts_ran).
    """
    tool_calls = 0
    bytes_returned = 0
    scripts_ran = False
    result_obj: dict[str, Any] | None = None

    for raw_line in (stdout or "").splitlines():
        line = raw_line.strip()
        if not line or not line.startswith("{"):
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(ev, dict):
            continue

        etype = ev.get("type")
        if etype == "assistant":
            content = (ev.get("message") or {}).get("content") or []
            if isinstance(content, list):
                for block in content:
                    if isinstance(block, dict) and block.get("type") == "tool_use":
                        tool_calls += 1
                        inp_str = json.dumps(block.get("input") or {})
                        if any(s in inp_str for s in ("why.py", "plan_fix.py", "apply_fix.py")):
                            scripts_ran = True
        elif etype == "user":
            content = (ev.get("message") or {}).get("content") or []
            if isinstance(content, list):
                for block in content:
                    if isinstance(block, dict) and block.get("type") == "tool_result":
                        bytes_returned += _content_byte_len(block.get("content"))
        elif etype == "result":
            result_obj = ev

    if result_obj is None:
        # Fallback if single-JSON output was produced
        try:
            parsed = json.loads(stdout)
            if isinstance(parsed, dict):
                result_obj = parsed
        except json.JSONDecodeError:
            result_obj = {"result": stdout, "stderr": stderr, "is_error": True}

    return result_obj, tool_calls, bytes_returned, scripts_ran


def _run_one_trial(
    idx: int,
    total: int,
    task: dict[str, Any],
    cond: str,
    run_idx: int,
    *,
    model: str,
    timeout: int,
    env: dict[str, str],
    trials_dir: pathlib.Path,
    claude_bin: str,
    state_lock: threading.Lock,
) -> bool:
    """Run one trial. Returns True if a 5-hour quota cap hit and batch should stop."""
    import tempfile

    out_file = trials_dir / f"{task['id']}_{cond}_run{run_idx}.json"
    if out_file.exists():
        try:
            existing = json.loads(out_file.read_text(encoding="utf-8"))
            if not grade.is_quota_error_trial(existing):
                print(f"[{idx}/{total}] {task['id']} {cond} run={run_idx} SKIP (cached)", flush=True)
                return False
            print(f"[{idx}/{total}] {task['id']} {cond} run={run_idx} RE-RUNNING (previously quota-excluded)", flush=True)
        except (OSError, json.JSONDecodeError):
            pass

    with state_lock:
        before_hash = _state_hash(env)

    prompt_text = build_prompt(task)
    tdir = pathlib.Path(tempfile.mkdtemp(prefix=f"bench_{task['id']}_{cond}_"))
    tool_calls = 0
    bytes_returned = 0
    scripts_ran = False
    try:
        shutil.copy2(ROOT / "flagsmith.json", tdir / "flagsmith.json")
        if cond == "with_skill":
            shutil.copytree(ROOT / "flagsmith-why", tdir / ".claude" / "skills" / "flagsmith-why")

        cmd = [
            claude_bin,
            "-p",
            prompt_text,
            "--model",
            model,
            "--output-format",
            "stream-json",
            "--verbose",
            "--allowedTools",
            "Skill",
            "Bash(flagsmith:*)",
            "Bash(python:*)",
            "Bash(python3:*)",
            "Read",
        ]
        proc = subprocess.Popen(
            cmd,
            cwd=str(tdir),
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        try:
            stdout, stderr = proc.communicate(timeout=timeout)
            rc = proc.returncode
            claude_raw, tool_calls, bytes_returned, scripts_ran = parse_stream_json(stdout, stderr)
        except subprocess.TimeoutExpired:
            if os.name == "nt":
                subprocess.run(
                    ["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    check=False,
                )
            else:
                proc.kill()
            proc.communicate()
            rc = -1
            claude_raw = {
                "result": "",
                "is_error": True,
                "api_error": f"timeout_{timeout}s",
            }
    finally:
        shutil.rmtree(tdir, ignore_errors=True)

    with state_lock:
        after_hash = _state_hash(env)
        if before_hash != after_hash:
            seed.main()

    quota_hit = grade.is_quota_error_trial({"claude_raw": claude_raw})
    trial_record = {
        "task_id": task["id"],
        "kind": task["kind"],
        "condition": cond,
        "run_idx": run_idx,
        "returncode": rc,
        "state_hash_before": before_hash,
        "state_hash_after": after_hash,
        "tool_calls": tool_calls,
        "bytes_returned": bytes_returned,
        "scripts_ran": scripts_ran,
        "excluded_quota": quota_hit,
        "claude_raw": claude_raw,
    }
    out_file.write_text(json.dumps(trial_record, indent=2), encoding="utf-8")

    turns = claude_raw.get("num_turns") if isinstance(claude_raw, dict) else "?"
    ms = claude_raw.get("duration_ms") if isinstance(claude_raw, dict) else "?"
    status_tag = "QUOTA_EXCLUDED" if quota_hit else f"rc={rc}"
    print(
        f"[{idx}/{total}] {task['id']} {cond} run={run_idx} {status_tag} turns={turns} tools={tool_calls} bytes={bytes_returned} ms={ms} write={before_hash != after_hash}",
        flush=True,
    )
    return quota_hit


def run_benchmark(
    *,
    runs: int = 1,
    model: str = "sonnet",
    timeout: int = 180,
    task_filter: set[str] | None = None,
    rand_seed: int = 20261126,
    workers: int = 1,
    resume_dir: pathlib.Path | None = None,
) -> pathlib.Path:
    env = seed.load_local_env()
    env["PATH"] = str(ROOT / ".tools" / "bin") + os.pathsep + env.get("PATH", "")

    tasks_list = [
        json.loads(ln)
        for ln in (ROOT / "bench" / "tasks.jsonl").read_text(encoding="utf-8").splitlines()
        if ln.strip()
    ]
    tasks_by_id = {t["id"]: t for t in tasks_list}

    if resume_dir is not None:
        out_dir = resume_dir.resolve()
        trials_dir = out_dir / "trials"
        trials_dir.mkdir(parents=True, exist_ok=True)
        manifest = json.loads((out_dir / "manifest.json").read_text(encoding="utf-8"))
        model = str(manifest.get("model", model))
        schedule = [
            (tasks_by_id[tid], cond, int(r_idx))
            for tid, cond, r_idx in manifest["order"]
            if tid in tasks_by_id
        ]
    else:
        if task_filter:
            tasks_list = [t for t in tasks_list if t["id"] in task_filter]

        schedule = [
            (task, cond, r_idx)
            for task in tasks_list
            for cond in ("without_skill", "with_skill")
            for r_idx in range(1, runs + 1)
        ]
        rng = random.Random(rand_seed)
        rng.shuffle(schedule)

        ts = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        out_dir = ROOT / "bench" / "results" / ts
        trials_dir = out_dir / "trials"
        trials_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "manifest.json").write_text(
            json.dumps(
                {
                    "benchmark_version": "bench-v2",
                    "timestamp": ts,
                    "model": model,
                    "runs": runs,
                    "seed": rand_seed,
                    "workers": workers,
                    "tasks": [t["id"] for t in tasks_list],
                    "shared_vocabulary_block": SHARED_VOCABULARY_BLOCK,
                    "order": [(t["id"], c, r) for t, c, r in schedule],
                },
                indent=2,
            ),
            encoding="utf-8",
        )

    claude_bin = "claude.cmd" if os.name == "nt" else "claude"
    total = len(schedule)
    state_lock = threading.Lock()
    if workers <= 1:
        for idx, (task, cond, run_idx) in enumerate(schedule, 1):
            quota_hit = _run_one_trial(
                idx,
                total,
                task,
                cond,
                run_idx,
                model=model,
                timeout=timeout,
                env=env,
                trials_dir=trials_dir,
                claude_bin=claude_bin,
                state_lock=state_lock,
            )
            if quota_hit:
                print(
                    f"QUOTA_CAP_HIT at trial {idx}/{total}; stopping early. Resume after reset with --resume {out_dir}",
                    file=sys.stderr,
                    flush=True,
                )
                break
    else:
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
            futs = [
                pool.submit(
                    _run_one_trial,
                    idx,
                    total,
                    task,
                    cond,
                    run_idx,
                    model=model,
                    timeout=timeout,
                    env=env,
                    trials_dir=trials_dir,
                    claude_bin=claude_bin,
                    state_lock=state_lock,
                )
                for idx, (task, cond, run_idx) in enumerate(schedule, 1)
            ]
            for fut in concurrent.futures.as_completed(futs):
                fut.result()

    summary = grade.grade_directory(out_dir, ROOT / "bench" / "answers.json", ROOT / "bench" / "tasks.jsonl")
    print("\n=== OVERALL BENCHMARK SUMMARY (bench-v2, quota trials excluded) ===")
    print(json.dumps(summary["overall"], indent=2))
    if summary.get("excluded_quota_count"):
        print(f"Excluded quota trials ({summary['excluded_quota_count']}): {summary['excluded_quota_trials']}")
    return out_dir


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run with/without skill benchmark against local Flagsmith.")
    parser.add_argument("--runs", type=int, default=1, help="Runs per task and condition.")
    parser.add_argument("--model", default="sonnet", help="Pinned Claude model alias/name.")
    parser.add_argument("--timeout", type=int, default=180, help="Per-trial timeout in seconds.")
    parser.add_argument("--tasks", help="Comma-separated task IDs to run (default: all).")
    parser.add_argument("--workers", type=int, default=1, help="Parallel worker count (default: 1).")
    parser.add_argument("--resume", help="Resume an incomplete results directory in-place.")
    args = parser.parse_args(argv)

    t_filter = {t.strip() for t in args.tasks.split(",") if t.strip()} if args.tasks else None
    resume_path = pathlib.Path(args.resume) if args.resume else None
    run_benchmark(
        runs=args.runs,
        model=args.model,
        timeout=args.timeout,
        task_filter=t_filter,
        workers=args.workers,
        resume_dir=resume_path,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
