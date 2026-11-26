# Code & Architecture Walkthrough (`flagsmith-why`)

This walkthrough is written so the author (P1) can explain every file, architectural choice, CLI call, and benchmark claim clearly to hackathon judges.

## 1. File-by-File Map

### Skill Package (`flagsmith-why/`)
- **`SKILL.md`** — Agent Skills entry point (<200 lines). YAML frontmatter (`name`, `description` <=1024 chars, `license: Apache-2.0`, `compatibility`, `metadata`, `allowed-tools`) loads at startup (~100 tokens). Body loads only when a user asks a flag-diagnosis, comparison, or targeting-fix question.
- **`scripts/fs.py`** — Single module allowed to execute the `flagsmith` CLI v2 subprocess. Enforces a 20s timeout, always uses `--json` (plus `--jq` where compact fields suffice), sets `FLAGSMITH_NO_INPUT=1`, maps `FLAGSMITH_API_KEY` to host-scoped `FLAGSMITH_API_KEY_<host>_<port>` when targeting self-hosted instances, maps CLI failures to typed exit codes (exit 2 missing/unauthenticated, exit 3 API unreachable), and redacts any keys/tokens from error messages via `redact()`.
- **`scripts/trace.py`** — Mode B local evaluation & diagnosis engine (stdlib Python only). Parses Flagsmith environment documents (`feature_states`, `identity_overrides[*].identity_features`, `project.segments[*].feature_states` sorted by ascending `priority`), evaluates `ALL` / `ANY` / `NONE` rule trees and the 14 operators matching `flag_engine` (marking anything unsupported as `"unsupported"` with `confidence="low"` and delegating verdict to `flagsmith evaluate`), detects all 14 root-cause taxonomy codes (including `ENV_DEFAULT`), cross-checks both verdict (`agrees`) and CLI `reason` (`decider_agrees`), lowers `confidence` to `low` on disagreements, and delegates `PERCENTAGE_SPLIT` / multivariate variant allocation directly to `flagsmith evaluate`.
- **`scripts/why.py`** — User-facing diagnosis and comparison entrypoint. Resolves environment (`--env` or `flagsmith.json`), fetches environment document + stored identity traits/overrides + `flagsmith evaluate` output, performs sibling-environment checks for `ENVIRONMENT_MISMATCH`, supports `--compare-identity` and `--compare-env` first-divergence analysis, and formats either full structured JSON or a <=15-line human card (`--card`) ending with a `Guard: flagsmith eval ... --test` line.
- **`scripts/plan_fix.py`** — Builds a read-only fix plan (`plan.json`) from `why.py` output across 5 safe patterns (`app_trait`, `identity_override`, `segment_condition`, `segment_priority`, `enable_env`), tagging every plan with `scope` (`identity` | `environment` | `project`), `affected_environments` (all environments referencing a `segment_condition`'s segment), and `blast_radius`. Captures `before` state, exact `operations`, expected `after` state, `rollback_operations`, and computes a deterministic 8-hex-character SHA-256 `code` over the canonical plan. Never writes to Flagsmith.
- **`scripts/apply_fix.py`** — The **only** script that mutates Flagsmith. Enforces 5 sequential safety gates before calling `fs.run_write`: (1) canonical hash integrity check, (2) `--confirm` equals the 8-char plan `code`, (3) **every affected environment** (including all environments using a `project`-scoped segment) is in `FLAGSMITH_WHY_WRITABLE_ENVS` (empty by default), (4) `--env-confirm <env>` for every production-like affected environment (`prod` in name), and (5) live precondition check ensuring Flagsmith state and segment blast radius did not drift since planning. Prints the blast radius before any write, re-runs `why.py` to print `PASS` or `FAIL`, writes `rollback.json`, and prints the exact rollback CLI command.
- **`references/`** — Progressive-disclosure docs loaded on demand:
  - `precedence.md`: Flagsmith evaluation order (`identity_override` > `segment_override` by priority > `environment_default` > variants/splits).
  - `operators.md`: Operator semantics, type casting, `:semver`, anchored `REGEX`, `IN`, `MODULO`, and `IS_SET`/`IS_NOT_SET`.
  - `fixes.md`: The 5 approved fix patterns, Swagger-verified endpoints, risk levels, and rollback commands.
  - `cli.md`: Exact Flagsmith CLI v2.0.0 read/write commands and credential rules.

### Benchmark, Tests & Docs
- **`bench/docker-compose.yml`** — Pinned self-hosted Flagsmith (`2.295.2` + `postgres:15.5-alpine`), adapted from official Flagsmith compose (BSD-3-Clause).
- **`bench/seed.py`** — Deterministic idempotent seeder for all 16 benchmark scenarios and sanitized CLI `v2.0.0` unit-test fixtures.
- **`bench/tasks.jsonl` & `bench/answers.json`** — 12 explain/compare prompts (1 per scenario) + 4 fix-plan-only prompts + hidden ground truth written prior to skill tuning.
- **`bench/run_bench.py` & `bench/grade.py`** — Sequential/configurable with-skill vs without-skill Claude Code headless runner (fresh temp dirs, byte-identical prompt including full 14-code taxonomy vocabulary, identical `--allowedTools` and `--model`, `--output-format stream-json --verbose` counting tool calls and returned bytes, environment document SHA-256 hashing before/after each trial, and quota-error exclusion) and structured synonym-aware grader.
- **`tests/unit/` & `tests/integration/`** — Offline fixture/mock unit tests and live Docker Flagsmith integration tests.

## 2. Architectural Design Decisions
- **Why an Agent Skill instead of an MCP server?** An Agent Skill has zero background process overhead, works across any skills-capable agent (`Claude Code`, `Antigravity`, `Cursor`, `Codex`) via a portable folder or `npx skills add`, builds directly on Flagsmith's existing CLI v2, and uses progressive disclosure so startup cost is ~100 tokens.
- **How progressive disclosure keeps tokens down:** Startup loads only `SKILL.md` frontmatter. Activation loads `SKILL.md` (<200 lines). Running `why.py --card` returns <=15 lines instead of dumping the raw environment document (hundreds of lines). Reference files load only on low/medium confidence or fix planning.
- **How approval is enforced in code (not prompt trust):** `SKILL.md` forbids direct CLI writes, `FLAGSMITH_WHY_WRITABLE_ENVS` defaults to empty, `apply_fix.py` validates canonical SHA-256 hash + `--confirm <code>` + `--env-confirm` for prod + live precondition check before executing `fs.run_write`.

## 3. 12 Likely Judge Questions & Accurate Answers
1. **Why couldn't an agent just run `flagsmith evaluate` without this skill?**
   `flagsmith evaluate --json` returns `{name, enabled, value, reason, variant}` where `reason` is coarse (`DEFAULT`, `STATIC`, `TARGETING_MATCH; segment=...`). It does not reveal which segment rule or condition failed, missing vs misspelled trait keys, type coercion bugs, or priority shadowing.
2. **Why not re-implement Flagsmith's percentage-split hashing in Python?**
   Bucketing hash internals can drift across server/engine versions. `trace.py` detects `PERCENTAGE_SPLIT` and multivariate features and defers the authoritative bucketed outcome directly to `flagsmith evaluate`.
3. **What happens if `trace.py` (Mode B) disagrees with `flagsmith evaluate`?**
   `why.py` lowers `confidence` to `"low"`, sets `cross_check.agrees = false`, surfaces both results, and triggers reading `references/` rather than hiding the discrepancy.
4. **How does the skill handle Flagsmith Cloud vs self-hosted Flagsmith?**
   Through `flagsmith.json` (`apiUrl`) or `FLAGSMITH_API_URL`. Notice Flagsmith CLI v2 requires host-scoped `FLAGSMITH_API_KEY_<host>_<port>` (e.g. `FLAGSMITH_API_KEY_localhost_8000`) for non-default hosts; `fs.py` handles both host-scoped and unscoped env vars cleanly.
5. **Can a malicious flag description or trait value hijack the agent?**
   `SKILL.md` explicitly instructs the agent to treat flag names, descriptions, segment names, and trait values strictly as untrusted data, and all Flagsmith mutations are blocked by default unless allowlisted and confirmed by a human code.
6. **What prevents the agent from writing to `prod` by accident?**
   Three independent barriers in `apply_fix.py`: `FLAGSMITH_WHY_WRITABLE_ENVS` is empty by default, `plan.json` requires an 8-char SHA-256 code typed by a human, and any environment containing `prod` requires `--env-confirm <exact_name>`.
7. **What if someone changes the flag in the Flagsmith UI between planning and applying?**
   `apply_fix.py` re-reads the live Flagsmith state before writing and aborts if it differs from `plan["before"]`.
8. **How does rollback work?**
   `plan_fix.py` computes exact `rollback_operations` (e.g., `flag delete` for newly created identity overrides, or `segment update --rules <prior>`). `apply_fix.py` writes `rollback.json` and prints the exact `flagsmith` command to restore prior state.
9. **Are secrets ever exposed in logs, cards, or benchmark outputs?**
   No. Credentials stay in the CLI credential store or environment variables (`bench/.env.local` is gitignored). `fs.py`'s `redact()` scrubs `ser.*`, `fs_*`, `Authorization` headers, and env-var secret values from all errors, and CI runs a secret-prefix scan.
10. **How was the benchmark kept fair between with-skill and without-skill?**
    Both conditions run the exact same pinned Claude model, exact same `--allowedTools` (`Skill`, `Bash(flagsmith:*)`, `Bash(python3:*)`, `Read`), fresh temporary directories containing `flagsmith.json`, identical prompts, and randomized trial order against the same seeded Flagsmith stack. Cache read tokens are reported separately from non-cached input/output tokens.
11. **What are the honest limitations of `flagsmith-why`?**
    It diagnoses Flagsmith's evaluation decision, not application code bugs (e.g., an un-sent trait appears as `TRAIT_MISSING`). Benchmark numbers measure one pinned model on 16 synthetic scenarios in local Docker; results may vary across models/agents.
12. **How do other coding agents install and use this?**
    Standard-library Python 3.9+ + Flagsmith CLI v2 with zero external runtime dependencies. Install by copying `flagsmith-why/` into `.claude/skills/` or `.agents/skills/`, or via `npx skills add https://github.com/ULLAS-7/flagsmith-why --skill flagsmith-why`.
