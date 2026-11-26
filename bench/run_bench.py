"""With-skill vs without-skill benchmark harness using headless Claude Code."""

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
import tempfile
import threading
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parent.parent
EXE = str(ROOT / ".tools" / "bin" / "flagsmith.exe")

sys.path.insert(0, str(ROOT / "bench"))
import grade  # noqa: E402
import seed  # noqa: E402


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
) -> None:
    out_file = trials_dir / f"{task['id']}_{cond}_run{run_idx}.json"
    if out_file.exists():
        print(f"[{idx}/{total}] {task['id']} {cond} run={run_idx} SKIP (cached)", flush=True)
        return

    with state_lock:
        before_hash = _state_hash(env)

    tdir = pathlib.Path(tempfile.mkdtemp(prefix=f"bench_{task['id']}_{cond}_"))
    try:
        shutil.copy2(ROOT / "flagsmith.json", tdir / "flagsmith.json")
        if cond == "with_skill":
            shutil.copytree(ROOT / "flagsmith-why", tdir / ".claude" / "skills" / "flagsmith-why")

        cmd = [
            claude_bin,
            "-p",
            task["prompt"],
            "--model",
            model,
            "--output-format",
            "json",
            "--allowedTools",
            "Skill",
            "Bash(flagsmith:*)",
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
        )
        try:
            stdout, stderr = proc.communicate(timeout=timeout)
            rc = proc.returncode
            try:
                claude_raw: Any = json.loads(stdout)
            except json.JSONDecodeError:
                claude_raw = {"result": stdout, "stderr": stderr, "is_error": True}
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

    trial_record = {
        "task_id": task["id"],
        "kind": task["kind"],
        "condition": cond,
        "run_idx": run_idx,
        "returncode": rc,
        "state_hash_before": before_hash,
        "state_hash_after": after_hash,
        "claude_raw": claude_raw,
    }
    out_file.write_text(json.dumps(trial_record, indent=2), encoding="utf-8")

    turns = claude_raw.get("num_turns") if isinstance(claude_raw, dict) else "?"
    ms = claude_raw.get("duration_ms") if isinstance(claude_raw, dict) else "?"
    print(
        f"[{idx}/{total}] {task['id']} {cond} run={run_idx} rc={rc} turns={turns} ms={ms} write={before_hash != after_hash}",
        flush=True,
    )


def run_benchmark(
    *,
    runs: int = 2,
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
                    "timestamp": ts,
                    "model": model,
                    "runs": runs,
                    "seed": rand_seed,
                    "workers": workers,
                    "tasks": [t["id"] for t in tasks_list],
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
            _run_one_trial(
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
    print("\n=== OVERALL BENCHMARK SUMMARY ===")
    print(json.dumps(summary["overall"], indent=2))
    return out_dir


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run with/without skill benchmark against local Flagsmith.")
    parser.add_argument("--runs", type=int, default=2, help="Runs per task and condition.")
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
