# Progress Log

## M0 — Discovery (Completed 2026-11-26)
- Verified Windows 11, Python 3.11.9 (system) + 3.13.15 (`.venv`), Docker 29.4.3 / Compose v5.1.3, git 2.55.0, Node v24.13.0, `npx skills` 1.9.0.
- Installed Flagsmith CLI `v2.0.0` locally in `.tools/bin/flagsmith.exe` (SHA256 verified) and recorded `--help` outputs.
- Installed `skills-ref` v0.1.0 in `.venv`.
- Verified `claude` v2.1.325 headless `--output-format json` with `sonnet` (5.26s) and `haiku`.
- Confirmed Track 04 (`Flagsmith Agent Skills`) live on `wemakedevs.org/hackathons/flagsmith` and Antigravity `.agents/skills/` support.
- Confirmed `flagsmith-why` is unused on GitHub and `skills.sh`.
- Initialized repo scaffolding (`PROJECT_SPEC.md`, `IMPLEMENTATION_PLAN.md`, `DECISIONS.md`, `.gitignore`, `LICENSE`, `bench/docker-compose.yml`).
- **Next:** Boot `bench/docker-compose.yml`, bootstrap local Flagsmith admin & API key, run `flagsmith init`, and seed the first 3 scenarios (M1).

## M1 — Flagsmith Stack & Vertical Seed (Completed 2026-11-26)
- Booted pinned Flagsmith `2.295.2` + Postgres `15.5-alpine` via `bench/docker-compose.yml`.
- Bootstrapped initial admin, organisation (`Skill Bench Org`), Master API key (stored only in gitignored `bench/.env.local`), project `skill-bench`, environments `dev` and `prod`, and `flagsmith.json` via `flagsmith init`.
- Seeded 3 vertical-slice scenarios (`sso_login` `VALUE_MISMATCH` in `prod`, `beta_dashboard` `TRAIT_MISSING` in `dev`, `dark_mode` `DISABLED_IN_ENV` in `dev`) and verified `flagsmith evaluate` + `flagsmith environment document` outputs.
- **Next:** Implement `flagsmith-why/SKILL.md`, `scripts/fs.py`, `scripts/trace.py`, `scripts/why.py`, validate with `skills-ref`, and run M2 vertical-slice Claude Code trial.

## M2 / M3 / M4 — Skill, Explain/Compare, Fix Workflow & Tests (Completed 2026-11-26)
- Implemented `flagsmith-why/SKILL.md` (<200 lines), `scripts/{fs.py, trace.py, why.py, plan_fix.py, apply_fix.py}`, and `references/{precedence.md, operators.md, fixes.md, cli.md}`.
- Validated spec compliance via `skills-ref validate ./flagsmith-why` (`Valid skill: flagsmith-why`).
- Seeded all 16 scenarios via `bench/seed.py` and saved sanitized `v2.0.0` environment document fixtures (`tests/unit/fixtures/`).
- Authored `bench/tasks.jsonl` and `bench/answers.json` prior to tuning.
- Passed 23/23 offline unit tests (`tests/unit/`) and 4/4 live integration test suites (`tests/integration/` covering all 12 explain/compare scenarios, `--compare-identity`/`--compare-env`, dev fix cycle + rollback, and prod/allowlist/code refusals).

## M5 / M6 / M7 — Benchmark, Portability, Docs & Final Audit (Completed 2026-11-26)
- Ran calibrated `T02` dry run (`bench/results/20261126T005849Z/`) and full 16-scenario (`--runs 1`, 32-trial) benchmark (`bench/results/20261126T010206Z/`), recording 30/32 trials before hitting Anthropic's 5-hour CLI quota limit (17 clean non-quota trials + 13 quota-error records + 2 missing baseline trials).
- Documented real benchmark metrics, paired comparisons, raw aggregates, failure modes, and quota limitations in `docs/benchmark.md`.
- Verified Antigravity (`.agents/skills/flagsmith-why`) and Claude Code (`.claude/skills/flagsmith-why`) portability via `npx skills add` and 3 live qualitative evaluations.
- Completed `README.md`, `WALKTHROUGH.md`, `DEMO_SCRIPT.md`, `docs/taxonomy.md`, `.github/workflows/ci.yml`, and `TEST_REPORT.md`, plus final unit, integration, `skills-ref validate`, CLI `--help`, and CI secret-scan checks.

## M5 — Benchmark & Report (Completed 2026-11-26)
- Ran calibrated `T02` paired dry run (`bench/results/20261126T005849Z`): `with_skill` achieved `1.0` root-cause accuracy in `5` turns / `30.55s` vs `0.0` / `13` turns / `73.73s`.
- Executed full 16-scenario (`32`-trial `--runs 1 --workers 4`) benchmark (`bench/results/20261126T010206Z`): `30/32` trial files written before Claude CLI hit its external 5-hour quota (`17` clean non-quota completions: `n=8 with_skill` vs `n=9 without_skill`; `13` quota errors; `2` incomplete baseline trials).
- Hardened `bench/run_bench.py` timeout process-tree cleanup and added `completed_only` aggregation alongside `overall` in `bench/grade.py`.
- Documented full results, per-task breakdowns, and honest limitations in `docs/benchmark.md`.

## M6 / M7 — Portability, Docs & Final Audit (Completed 2026-11-26)
- Verified `npx skills add` detection and installation for both `Antigravity` (`.agents/skills/flagsmith-why`) and `Claude Code`, plus 3 live end-to-end qualitative checks under `.agents/skills/flagsmith-why`.
- Authored `README.md`, `TEST_REPORT.md`, and completed the final verification pass (`skills-ref validate`, offline unit tests, live Flagsmith integration tests, CLI `--help` checks, and secret-prefix scan across repo and `bench/results/`).
