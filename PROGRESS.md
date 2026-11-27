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

## M5 / M6 / M7 — Benchmark, Portability, Demo, Repo Release & Audit (Completed 2026-11-26)
- Ran calibrated `T02` dry run (`bench/results/20261126T005849Z/`) and full 16-scenario (`--runs 1`, `--workers 4`) benchmark (`bench/results/20261126T010206Z/`), recording 30/32 trials before Claude CLI hit Anthropic's external 5-hour quota limit (`17` clean non-quota completions: `n=8 with_skill` vs `n=9 without_skill`; `13` quota errors; `2` missing baseline trials). Hardened `bench/run_bench.py` (`Popen` + Windows `taskkill` on `TimeoutExpired`).
- Documented measured results, paired comparisons, raw aggregates, failure modes, and honest limitations in `docs/benchmark.md` and `README.md`.
- Verified `npx skills add` installation and portability for `Antigravity` (`.agents/skills/flagsmith-why`) and `Claude Code` (`.claude/skills/flagsmith-why`), plus 3 live qualitative evaluations and fresh-clone unit tests.
- Built [`demo/record_demo.py`](demo/record_demo.py) and generated the live-execution 1080p MP4 demo [`demo/flagsmith-why-demo.mp4`](demo/flagsmith-why-demo.mp4) (`164.0s` = `2m44s`).
- Authored `README.md`, `WALKTHROUGH.md`, `DEMO_SCRIPT.md`, `docs/taxonomy.md`, `docs/maintainers-note.md`, `.github/workflows/ci.yml`, and `TEST_REPORT.md`; verified zero secret findings and zero broken links.
- Created public repository `https://github.com/ULLAS-7/flagsmith-why`, pushed `main`, and verified GitHub Actions CI green.

## Phase 6 — Final Pass Fixes & Fair `bench-v2` (2026-11-26 / 2026-11-27)
- **P0 Safety Fix:** Added `scope` (`identity | environment | project`) and `affected_environments` to `plan_fix.py`; `apply_fix.py` refuses project-scoped segment edits unless every affected environment is in `FLAGSMITH_WHY_WRITABLE_ENVS` and all production-like ones are confirmed via `--env-confirm`.
- **P0 Bug Fix:** Added `ENV_DEFAULT` (14th taxonomy code) so `--compare-env` and enabled defaults no longer misreport as `DISABLED_IN_ENV`.
- **P1 Fidelity Guard:** `trace.py` marks unsupported operators, `$.identity.key`, `$.flags.*`, and unknown `$.` paths as `unsupported` with `confidence="low"` and delegates to `flagsmith evaluate`; added `cross_check.decider_agrees` and full SemVer pre-release ordering.
- **P1/P2 Polish:** Updated `SKILL.md` (`python`/`python3` portability, `metadata.author: ULLAS-7`), added `Guard:` CI regression command to cards, and verified `skills-ref validate` + 41 unit tests + 5 live integration tests.
- **Fair `bench-v2` (`20261126T210759Z`):** Fixed Windows `claude.cmd` multiline prompt truncation via `stdin` + space-separated `--allowedTools`. Completed all **32/32 clean trials** (`n=16` per condition) with identical shared-vocabulary prompts: `75.0%` root-cause & `81.25%` evidence parity, with `-78.8%` bytes returned, `-41.1%` tool calls, `-37.5%` cache-read tokens, and `0` unapproved writes. Updated `README.md`, `docs/benchmark.md`, and `TEST_REPORT.md`.

## M8 — Final Pass (`bench-v2`, Safety & Fidelity Fixes, Completed 2026-11-27)
- **Project-scope safety (`plan_fix.py` & `apply_fix.py`):** Tagged every fix plan with `scope` (`identity | environment | project`), listed `affected_environments`, printed blast radius before writes, and refused project-scoped `segment_condition` edits unless every affected environment is in `FLAGSMITH_WHY_WRITABLE_ENVS` and prod-like ones are confirmed with `--env-confirm`.
- **Taxonomy & fidelity fixes (`trace.py`, `why.py`):** Added `ENV_DEFAULT` (14th code, fixing `--compare-env` mislabeling), added unsupported-construct guard (`$.identity.key`, `$.flags.*`, unknown `$.` paths, unknown operators → `confidence="low"` + CLI verdict delegation), added `cross_check.decider_agrees`, and ended every report with a `Guard: flagsmith eval ... --test` line.
- **Fair `bench-v2` (32/32 clean trials, `20261126T210759Z`):** Fixed Windows `claude.cmd` multiline prompt truncation by passing prompts via `stdin` and space-separated `--allowedTools`. Completed all 32 trials (`16 with_skill` vs `16 without_skill`, `0` quota errors): `75.0%` vs `75.0%` root-cause accuracy, `81.25%` vs `81.25%` evidence accuracy, `-78.8%` bytes returned (`1,880` vs `8,885`), `-41.1%` tool calls (`3.94` vs `6.69`), `-37.5%` cache-read tokens, `0` unapproved writes.
- **Verification:** `41/41` unit tests pass, `5/5` live integration tests pass, `skills-ref validate ./flagsmith-why` passes, secret scan `SECRET_FINDINGS=0`. Updated `docs/benchmark.md`, `README.md`, `TEST_REPORT.md`, and `demo/record_demo.py`.
