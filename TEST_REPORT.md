# Test & Verification Report (`flagsmith-why`)

**Date:** 2026-11-26  
**Target:** Toggle Wars 2026 — Track 04 (`Flagsmith Agent Skills`)

## 1. Automated Verification Summary

All code, skill spec, CLI entrypoint, offline unit test, live Flagsmith integration test, portability, and secret-scan checks below were executed after all code edits completed.

| Check | Command | Result | Scope / Notes |
| --- | --- | --- | --- |
| Skill spec validation | `.venv\Scripts\skills-ref.exe validate ./flagsmith-why` | **PASS** (`Valid skill: flagsmith-why`) | `SKILL.md` is 75 lines (`<=200`), description 487 chars (`<=1024`), compatibility 174 chars (`<=500`), Apache-2.0 `LICENSE` present. |
| Script `--help` checks | `python flagsmith-why/scripts/<script>.py --help` | **PASS** (5/5 scripts exit 0) | Verified `fs.py`, `why.py`, `trace.py`, `plan_fix.py`, `apply_fix.py`. |
| Offline unit suite | `python -m unittest discover -s tests/unit -v` | **PASS** (`Ran 41 tests in 0.057s — OK`) | Covers all 14 taxonomy codes (`ENV_DEFAULT` included), CLI `v2.0.0` document fixtures, operator evaluation (`:semver`, `REGEX`, `IN`, `MODULO`), unsupported-construct guard, project-scope safety refusals, card `<=15` lines, secret redaction, plan SHA-256 determinism, and `bench-v2` grader. |
| Live integration suite | `python -m unittest discover -s tests/integration -v` | **PASS** (`Ran 5 tests in 130.394s — OK`) | Verified against pinned local Docker Flagsmith `2.295.2` + Postgres `15.5-alpine` (`http://localhost:8000/health/` HTTP 200): all explain/compare scenarios (`semver_gate`, `env_banner`, `ENV_DEFAULT`), `--compare-identity`/`--compare-env`, full `dev` fix cycle + rollback, and `prod`/project-scope segment write refusals. |
| Antigravity & Claude Code portability | `npx.cmd --yes skills add . --skill flagsmith-why --agent claude-code antigravity --copy -y --json` | **PASS** (`status: installed`) | Detected `antigravity` and copied all 11 files into `.agents/skills/flagsmith-why/` and `.claude/skills/flagsmith-why/`. Executed 3 live read-only checks (`sso_login` card = 11 lines, `billing_portal` `--compare-env`, `dark_mode` `plan_fix.py` code `d7c9fae9`) directly from `.agents/skills/flagsmith-why/scripts/`. |
| Secret-prefix & key scan | CI regex (`\bser\.`, `Authorization:`) + literal `bench/.env.local` keys | **PASS** (`SECRET_FINDINGS=0`) | Scanned tracked repo files, scripts, docs, unit fixtures, and saved `bench/results/` outputs. |

Saved `skills-ref validate` output:

```text
Valid skill: flagsmith-why
```

## 2. Mode B Cross-Check Report (`trace.py` vs CLI `evaluate`)

- **Why Mode B + Cross-Check is used:** Verified against live Flagsmith CLI `v2.0.0` (`flagsmith evaluate --json`) that CLI evaluation returns `{name, enabled, value, reason, variant}` with coarse reasons (`DEFAULT`, `STATIC`, `TARGETING_MATCH; segment=...`, `SPLIT; weight=...`) and omits failed segment conditions, priority shadows, and near-miss trait keys.
- **Agreement on live stack (`tests/integration/test_live_stack.py`):** Mode B matched `flagsmith evaluate --json` (`cross_check.agrees == True`) across **12/12** distinct scenarios (`TRAIT_MISSING`, `VALUE_MISMATCH`, `TYPE_MISMATCH`, `PRIORITY_SHADOWED`, `IDENTITY_OVERRIDE`, `SPLIT_BUCKET`, `DISABLED_IN_ENV`, `RULE_LOGIC`, `FLAG_NOT_FOUND`, `VARIANT_ALLOCATION`, `TRAIT_KEY_MISMATCH`, `ENVIRONMENT_MISMATCH`), plus `PERCENTAGE_SPLIT` / multivariate bucketing delegation verified via unit tests and live evaluation.
- **Disagreement safety guard (`tests/unit/test_flagsmith_why.py`):** Verified via `test_variant_allocation_and_crosscheck_mismatch` that when Mode B and `flagsmith evaluate` diverge on non-bucketing features, `why.py` sets `cross_check.agrees = false` and lowers `confidence` to `"low"`.

## 3. Benchmark Verification (`bench-v2`)

- **Full-Suite `--runs 1` Batch ([`bench/results/20261126T210759Z/summary.json`](bench/results/20261126T210759Z/summary.json)):**
  - **32/32 clean trials completed** (`16 with_skill`, `16 without_skill`, `0` quota errors, `0` unapproved writes) with byte-for-byte identical prompts sharing the 14-code vocabulary.
  - Both conditions achieved `0.750 (12/16)` root-cause accuracy, `0.8125 (13/16)` evidence concept accuracy, and `1.000 (16/16)` feature accuracy, while `with_skill` ran skill scripts in `16/16` trials and reduced mean turns (`5.938` vs `7.688`), tool calls (`3.938` vs `6.688`), bytes returned to the model (`1,879.7` vs `8,885.3`, **-78.8%**), output tokens (`1,107.0` vs `1,472.3`), cache-read tokens (`276,867.3` vs `443,043.5`), and wall-clock duration (`39.2s` vs `49.2s`). See [`docs/benchmark.md`](docs/benchmark.md) for the full per-task table and every failure.

## 4. Specification Audit Checklist

- **Completed locally (verified):**
  - `skills-ref validate ./flagsmith-why` passes (`Valid skill: flagsmith-why`, 75 lines, 487-char description, 174-char compatibility).
  - Live Flagsmith CLI `v2.0.0` + `Flagsmith 2.295.2` integration suite (`Ran 5 tests in 130.394s — OK`, all 14 scenarios + compare + dev fix/rollback + prod & project-scope refusals).
  - Offline unit suite (`Ran 41 tests in 0.057s — OK`).
  - Antigravity (`.agents/skills/flagsmith-why`) and Claude Code (`.claude/skills/flagsmith-why`) portability via `npx skills add` + 3 live qualitative evaluations.
  - Fair `bench-v2` executed in both conditions (`bench/results/20261126T210759Z/summary.json`, 32/32 clean trials, `n=16` per condition, 0 quota errors), with raw outputs and [`docs/benchmark.md`](docs/benchmark.md) matching [`README.md`](README.md).
  - `SECRET_FINDINGS=0` across all tracked repo files and `bench/results/`; Apache-2.0 `LICENSE`, BSD-3-Clause attribution, trademark disclaimer, CI workflow (`.github/workflows/ci.yml`), [`WALKTHROUGH.md`](WALKTHROUGH.md), and [`docs/maintainers-note.md`](docs/maintainers-note.md) complete.
  - Real-execution 1080p MP4 demo generated via [`demo/record_demo.py`](demo/record_demo.py) -> [`demo/flagsmith-why-demo.mp4`](demo/flagsmith-why-demo.mp4).
  - Public GitHub repository `https://github.com/ULLAS-7/flagsmith-why`: CI workflow (`.github/workflows/ci.yml`) passed (`success`), remote `npx skills add https://github.com/ULLAS-7/flagsmith-why` succeeded.

## 5. Manual Actions Remaining (External / User-Only)

1. *(Optional)* Upload [`demo/flagsmith-why-demo.mp4`](demo/flagsmith-why-demo.mp4) (or record live voiceover from [`DEMO_SCRIPT.md`](DEMO_SCRIPT.md)) to YouTube/Loom if the submission form requires a streaming URL.
2. Submit to Toggle Wars 2026 Track 04 on WeMakeDevs.
