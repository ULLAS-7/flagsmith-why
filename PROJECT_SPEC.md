# Project Specification: `flagsmith-why`

- **Hackathon:** Toggle Wars 2026 (WeMakeDevs × Flagsmith)
- **Track:** Track 04 — Flagsmith Agent Skills ($500 cash), verified live on `https://www.wemakedevs.org/hackathons/flagsmith`
  - Judging criteria: *Completes the whole job*, *Token efficiency*, *Creative use of the CLI*, *Safety around production changes*.
- **Skill Name:** `flagsmith-why` (Agent Skills specification format, Apache-2.0)
- **Built on:** Official Flagsmith CLI v2 (`v2.0.0`), standard-library Python 3.9+

## Problem
Developers and support engineers frequently ask *"Why doesn't user X see feature Y in environment Z?"* Answering requires tracing Flagsmith's evaluation precedence—identity overrides, segment overrides in priority order, segment rule trees (`ALL` / `ANY` / `NONE`) and condition operators against user traits, percentage splits, multivariate allocations, and environment defaults. Agents without guidance dump large JSON documents into context, burn tokens, and misread precedence.

## Deliverables
1. **`flagsmith-why/`** — Portable Agent Skill (`SKILL.md`, `scripts/{fs.py, why.py, trace.py, plan_fix.py, apply_fix.py}`, `references/{precedence.md, operators.md, fixes.md, cli.md}`, `LICENSE`).
2. **`bench/`** — Self-hosted Flagsmith Docker stack (`docker-compose.yml`), deterministic scenario seeder (`seed.py`), 16 tasks (`tasks.jsonl`), ground truth (`answers.json`), with/without Claude Code headless benchmark harness (`run_bench.py`), grader (`grade.py`), and raw/summary results (`results/`).
3. **`tests/`** — Offline unit tests with saved CLI/environment-document fixtures (`tests/unit/`) and live integration tests against the seeded Docker stack (`tests/integration/`).
4. **Docs & CI** — `README.md`, `WALKTHROUGH.md`, `DEMO_SCRIPT.md`, `docs/{taxonomy.md, benchmark.md}`, `TEST_REPORT.md`, `.github/workflows/ci.yml`.

## Root-Cause Taxonomy (14 Exact Codes)
`FLAG_NOT_FOUND`, `ENVIRONMENT_MISMATCH`, `DISABLED_IN_ENV`, `ENV_DEFAULT`, `IDENTITY_OVERRIDE`, `SEGMENT_MATCHED`, `TRAIT_MISSING`, `TRAIT_KEY_MISMATCH`, `VALUE_MISMATCH`, `TYPE_MISMATCH`, `RULE_LOGIC`, `PRIORITY_SHADOWED`, `SPLIT_BUCKET`, `VARIANT_ALLOCATION`.

## Safety Model
- Read-only by default (`FLAGSMITH_WHY_WRITABLE_ENVS` defaults to empty).
- Only `scripts/apply_fix.py` executes writes through the Flagsmith CLI.
- Every plan has a `scope` (`identity` | `environment` | `project`); `segment_condition` plans are project-wide and list every affected environment (`affected_environments`). `apply_fix.py` prints the blast radius and refuses unless all affected environments are in `FLAGSMITH_WHY_WRITABLE_ENVS`.
- Every write requires an 8-character SHA-256 plan confirmation code (`--confirm`).
- Production-like affected environments (name contains `prod`) also require `--env-confirm <exact_env_name>`.
- Preconditions are re-checked before writing; post-apply runs `why.py` for PASS/FAIL verification and writes `rollback.json` + prints rollback command.
- Keys are never echoed, logged, or stored in the repo; `fs.py` redacts any secret patterns in errors.
