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
