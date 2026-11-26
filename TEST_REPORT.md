# Test & Verification Report (`flagsmith-why`)

**Date:** 2026-11-26  
**Target:** Toggle Wars 2026 — Track 04 (`Flagsmith Agent Skills`)

## 1. Automated Verification Summary

All code, skill spec, CLI entrypoint, offline unit test, live Flagsmith integration test, portability, and secret-scan checks below were executed after all code edits completed.

| Check | Command | Result | Scope / Notes |
| --- | --- | --- | --- |
| Skill spec validation | `.venv\Scripts\skills-ref.exe validate ./flagsmith-why` | **PASS** (`Valid skill: flagsmith-why`) | `SKILL.md` is 75 lines (`<=200`), description 487 chars (`<=1024`), compatibility 174 chars (`<=500`), Apache-2.0 `LICENSE` present. |
| Script `--help` checks | `python flagsmith-why/scripts/<script>.py --help` | **PASS** (5/5 scripts exit 0) | Verified `fs.py`, `why.py`, `trace.py`, `plan_fix.py`, `apply_fix.py`. |
| Offline unit suite | `python -m unittest discover -s tests/unit -v` | **PASS** (`Ran 23 tests in 0.024s — OK`) | Covers all 13 taxonomy codes, CLI `v2.0.0` document fixtures, operator evaluation (`:semver`, `REGEX`, `IN`, `MODULO`), card `<=15` lines, secret redaction, plan SHA-256 determinism, safety refusals, and benchmark grader. |
| Live integration suite | `python -m unittest discover -s tests/integration -v` | **PASS** (`Ran 4 tests in 58.539s — OK`) | Verified against pinned local Docker Flagsmith `2.295.2` + Postgres `15.5-alpine` (`http://localhost:8000/health/` HTTP 200): all 12 explain/compare scenarios (`cross_check.agrees == True`), `--compare-identity`/`--compare-env`, full `dev` fix cycle + rollback, and `prod` write refusals. |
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

## 3. Benchmark Verification & Known Quota Gap

- **Calibrated Dry Run ([`bench/results/20261126T005849Z/summary.json`](bench/results/20261126T005849Z/summary.json)):**
  - `T02` (`VALUE_MISMATCH`): `with_skill` (`n=1`) scored `root_cause_accuracy=1.0`, `evidence_accuracy=1.0`, `5` turns, `30,552 ms`, `1,030` output tokens, `210,846` cache read tokens, `0` writes; `without_skill` (`n=1`) scored `0.0` exact taxonomy match (`1.0` prose evidence), `13` turns, `73,732 ms`, `2,115` output tokens, `708,175` cache read tokens, `0` writes.
- **Full-Suite `--runs 1` Batch ([`bench/results/20261126T010206Z/summary.json`](bench/results/20261126T010206Z/summary.json)):**
  - **30/32 scheduled trials recorded** (`16 with_skill`, `14 without_skill`; `2` missing: `T04_without_skill`, `T09_without_skill`, after `T09_without_skill` hit the 180s timeout prior to resume).
  - **13 trials hit Claude Code's external 5-hour quota limit** (`"You've hit your 5-hour limit · resets 1:50pm (Asia/Kolkata)"`, `0` output tokens).
  - Across the **17 clean non-quota completed trials** (`n=8 with_skill`, `n=9 without_skill`), `with_skill` achieved `1.000 (8/8)` exact root-cause taxonomy accuracy vs `0.000 (0/9)` for `without_skill` (`1.000` evidence accuracy vs `0.875` `with_skill` due to phrasing `"doesn't exist"` rather than `"not found"` on `T09`), `5.625` vs `8.667` mean turns, `1,034.625` vs `1,856.556` mean output tokens, `246,912.75` vs `498,759.333` mean cache read tokens, and `0` unapproved writes in all trials. See [`docs/benchmark.md`](docs/benchmark.md) for both the clean and raw-all tables.
  - Full `--runs 2` uncapped benchmark awaits quota reset (`1:50pm Asia/Kolkata`).

## 4. Specification Audit Checklist

- **Completed locally (verified):**
  - `skills-ref validate ./flagsmith-why` passes (`Valid skill: flagsmith-why`, 75 lines, 487-char description, 174-char compatibility).
  - Live Flagsmith CLI `v2.0.0` + `Flagsmith 2.295.2` integration suite (`Ran 4 tests — OK`, all 12 scenarios + compare + dev fix/rollback + prod refusals).
  - Offline unit suite (`Ran 23 tests — OK`).
  - Antigravity (`.agents/skills/flagsmith-why`) and Claude Code (`.claude/skills/flagsmith-why`) portability via `npx skills add` + 3 live qualitative evaluations.
  - Benchmark executed in both conditions (`bench/results/20261126T005849Z/` calibrated `T02`, and `bench/results/20261126T010206Z/` with 30/32 recorded trials / 17 non-quota completed trials before 5-hour quota limit), with raw outputs and [`docs/benchmark.md`](docs/benchmark.md) matching [`README.md`](README.md).
  - `SECRET_FINDINGS=0` across all tracked repo files and `bench/results/`; Apache-2.0 `LICENSE`, BSD-3-Clause attribution, trademark disclaimer, CI workflow (`.github/workflows/ci.yml`), [`WALKTHROUGH.md`](WALKTHROUGH.md), and [`docs/maintainers-note.md`](docs/maintainers-note.md) complete.
  - Real-execution 1080p MP4 demo generated via [`demo/record_demo.py`](demo/record_demo.py) -> [`demo/flagsmith-why-demo.mp4`](demo/flagsmith-why-demo.mp4) (`164.0s` = `2m44s`, `2,416,778 bytes`; `dark_mode` dev rollback restored and re-verified `DISABLED_IN_ENV`).
  - Public GitHub repository `https://github.com/ULLAS-7/flagsmith-why`: CI workflow (`.github/workflows/ci.yml`) passed (`success`), remote `npx skills add https://github.com/ULLAS-7/flagsmith-why` succeeded, and fresh `git clone` unit tests passed (`23/23`).

## 5. Manual Actions Remaining (External / User-Only)

1. *(Optional after `1:50pm Asia/Kolkata` quota reset)* Re-run `python bench/seed.py && python bench/run_bench.py --runs 2 --model sonnet` if you want all 64 uncapped trials in `docs/benchmark.md` / `README.md`.
2. *(Optional)* Upload [`demo/flagsmith-why-demo.mp4`](demo/flagsmith-why-demo.mp4) (or record live voiceover from [`DEMO_SCRIPT.md`](DEMO_SCRIPT.md)) to YouTube/Loom if the submission form requires a streaming URL.
3. Submit to Toggle Wars 2026 Track 04 on WeMakeDevs.
