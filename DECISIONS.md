# Decisions & Verification Log (`DECISIONS.md`)

All tools, endpoints, flags, and hackathon facts verified directly before use.

## 1. Hackathon Track & Rules Verification (2026-11-26)
- **Source:** `https://www.wemakedevs.org/hackathons/flagsmith`, `/rules`, `/resources`
- **Verified Finding:** **Track 04 (`Flagsmith Agent Skills`, $500 cash)** IS live on the official hackathon page (contrary to the Nov 25 pre-event brief note).
  - Track 04 brief: *"Build an Agent Skill that takes an agent through a whole Flagsmith job with the Flagsmith CLI: a complete workflow, not a single command. Winning skills get merged into the official Flagsmith skills repo."*
  - Track 04 judging bullets: **Completes the whole job · Token efficiency · Creative use of the CLI · Safety around production changes**.
  - Resources page explicitly links Flagsmith CLI docs (*"What Track 04 skills are built on."*) and Agent Skills spec (*"The format a Track 04 skill follows."*).
- **Decision:** Target **Track 04 — Flagsmith Agent Skills** as the primary track.

## 2. Environment & Tooling Discovery (M0)
- **OS:** Microsoft Windows NT 10.0.26200.0 (Windows 11)
- **Python:** System `3.11.9` (`C:\Users\ullas\AppData\Local\Programs\Python\Python311\python.exe`); `.venv` `3.13.15` via `uv`
- **Docker:** `29.4.3`, Compose `v5.1.3` (Docker Desktop running via daemonized `docker desktop start`)
- **Git:** `2.55.0.windows.3`; **Node:** `v24.13.0`; **npx skills CLI:** `1.9.0`
- **Flagsmith CLI (`flagsmith`):** Installed locally in `.tools/bin/flagsmith.exe` from official `v2.0.0` release `flagsmith_2.0.0_windows_amd64.zip` (SHA256 `e4f5b33df93199c81142546e9cb1af5a9a48e28673084b54f6c2d4f5dcb66e19` verified against `checksums.txt`).
  - `flagsmith --version` -> `flagsmith version v2.0.0`
- **`skills-ref`:** Installed `skills-ref 0.1.0` into `.venv` from `github.com/agentskills/agentskills` (`skills-ref` subdir). Commands: `validate`, `read-properties`, `to-prompt`.
- **Claude Code CLI:** `2.1.325 (Claude Code)`.
  - Verified headless invocation (`"" | claude -p "Reply OK" --model sonnet --output-format json`):
    - Returns JSON with `result`, `session_id`, `num_turns`, `duration_ms`, `total_cost_usd`, `usage.{input_tokens, output_tokens, cache_creation_input_tokens, cache_read_input_tokens}`, `modelUsage`.
    - Supports `--model`, `--allowedTools`, `--json-schema`, `--output-format json`.
    - PowerShell note: `claude -p` waits 3s for stdin if none is closed; Python harness must pass `stdin=subprocess.DEVNULL`.
    - Pin model `sonnet` (`claude-sonnet-5-5`, 5.26s smoke test) or `haiku` (`claude-haiku-5-5`). Using `sonnet` for realistic coding-agent performance + fast execution (5.2s vs 187s observed on haiku).
- **Name availability:**
  - GitHub repo search `q=flagsmith-why`: `total_count: 0` (available).
  - `skills.sh/api/search?q=flagsmith`: 10 results (`membranedev/application-skills/flagsmith`, etc.), no `flagsmith-why` (available).
- **Antigravity Skills Support:**
  - Verified in built-in `agy-customizations` (`SKILL.md` and `docs/skills.md`): Antigravity natively discovers `.agents/skills/<name>/SKILL.md` with progressive disclosure (name + description loaded upfront, body on activation).

## 3. Flagsmith CLI v2.0.0 `--help` & Source Findings (M0)
Verified directly against `flagsmith.exe` v2.0.0 and `github.com/Flagsmith/flagsmith-cli` (`main`):
- **Global flags:** `--api-url` (`FLAGSMITH_API_URL`), `-c/--config-path`, `-e/--environment` (client-side SDK key), `--json` (`FLAGSMITH_JSON_OUTPUT`), `--jq <expr>`, `--no-input` (`FLAGSMITH_NO_INPUT`), `--organisation`, `-p/--project`, `--sdk-api-url`, `--yes`.
- **`flagsmith evaluate [feature]` (alias `eval`):**
  - Flags: `-i/--identity <id>`, `--trait <key=value>` (repeatable), `--persist`, `--js`, `--test`.
  - Source inspection (`internal/cmd/evaluate.go`): calls SDK API (`/api/v1/identities/`), returns `{name, enabled, value, reason?, variant?}` when naming a feature or `{"$schema": ..., "flags": {...}}` for all flags.
  - **Key finding:** Remote SDK evaluation against Flagsmith API does **not** return failed segment condition details, priority trace, or missing/mismatched trait hints. Therefore, **Mode B (`scripts/trace.py`) over `flagsmith environment document --json` cross-checked with `flagsmith evaluate`** is essential for complete root-cause diagnosis (`--cross_check`).
- **`flagsmith environment document [environment]`:**
  - Calls `/api/v1/environments/<api_key>/document/`, always outputs JSON, supports `--jq`.
- **`flagsmith flag`:**
  - `flag list [--feature <f> [--identities] | --segment <s>]`
  - `flag get <feature> [--segment <s> | -i/--identifier <id>]`
  - `flag update <feature> [--enable|--disable] [--value V --type T] [--segment S --priority P] [-i/--identifier ID] [--weight k=pct]`
  - `flag enable|disable <feature> [--segment S | -i/--identifier ID]`
  - `flag delete <feature> (--segment S | -i/--identifier ID)`
  - `flag reorder <feature> <segment>...` (must list every overridden segment in priority order).
  - Requires Flagsmith server `>= 2.263.0` for `flag update/enable/disable/reorder/delete` (satisfied by pinned `2.295.2`).
- **`flagsmith feature`:** `list`, `get`, `create`, `update`, `delete`, `variant {list, add, update, delete}`.
- **`flagsmith segment`:** `list`, `get`, `create`, `update`, `delete`.
- **`flagsmith api <path>`:** Arbitrary Admin (`Authorization: Api-Key`) or `--sdk` API call with `-X`, `-F`, `-f`, `--input`.

## 4. Flagsmith Engine Evaluation Semantics (`Flagsmith/flagsmith-engine`)
Verified directly against `flag_engine/segments/evaluator.py`, `constants.py`, `utils/types.py`, `utils/semver.py`:
- **Precedence:** Identity override > Segment overrides (lowest numeric `priority` wins; tie broken by first seen) > Environment default.
- **Multivariate variants:** Evaluated on the winning feature context using hashed percentage bucketing (`get_hashed_percentage_for_object_ids`); buckets in `priority` order; falls back to `"control"` (`feature_context.value`) if total weight < 100.
- **Segment matching:** A segment matches iff it has non-empty `rules` and **all** top-level rules match (`all(context_matches_rule(...) for rule in rules)`).
- **Rule logic:** `ALL` -> `all(...)`, `ANY` -> `any(...)`, `NONE` -> `not any(...)`; both `conditions` and nested `rules` in a rule must satisfy the rule type.
- **Operators:** `EQUAL`, `NOT_EQUAL`, `GREATER_THAN`, `GREATER_THAN_INCLUSIVE`, `LESS_THAN`, `LESS_THAN_INCLUSIVE`, `CONTAINS`, `NOT_CONTAINS`, `REGEX` (`re.compile(seg).match(str(ctx))` — note Python `re.match`, anchored at start!), `IN` (JSON list or CSV split, int cast to str), `MODULO` (`divisor|remainder`), `IS_SET`, `IS_NOT_SET`, `PERCENTAGE_SPLIT` (hashed bucketing — `trace.py` reports as split-bucketed and takes authoritative outcome from CLI `evaluate`!).
- **Type casting (`get_casting_function`):** Casts condition's string value to the trait's runtime type (`int`, `float`, `bool` where `v not in ("False", "false")`, `str`, or `semver` when `:semver` suffix present). Fails silently (`False`) on `TypeError`/`ValueError` — critical for detecting `TYPE_MISMATCH`!

## 5. Docker Pinning Decision
- Pinned Flagsmith image to `docker.flagsmith.com/flagsmith/flagsmith:2.295.2` (verified OCI manifest exists) and `postgres:15.5-alpine` in `bench/docker-compose.yml`, adapted from `Flagsmith/flagsmith` `docker-compose.yml` (BSD-3-Clause).

## 6. M1 Live Verification Findings (2026-11-26)
- **Self-hosted stack:** `bench/docker-compose.yml` booted cleanly (`flagsmith:2.295.2` + `postgres:15.5-alpine`), `http://localhost:8000/health/` returned HTTP 200, Swagger live at `http://localhost:8000/api/v1/swagger.json`.
- **Self-hosted auth variable:** Verified from `flagsmith-cli/internal/cmd/envcred.go` and live execution: against `http://localhost:8000`, Flagsmith CLI ignores unscoped `FLAGSMITH_API_KEY` and reads `FLAGSMITH_API_KEY_localhost_8000` (plus `FLAGSMITH_API_URL=http://localhost:8000`).
- **Segment create `--rules` shape:** Takes a single JSON object (`{"type": "ALL", "conditions": [...]}`), not a list.
- **`flagsmith evaluate` JSON fields:** Returns `{name, enabled, value, reason, variant?}` (`reason` is `DEFAULT`, `STATIC`, `TARGETING_MATCH; segment=...`, or `SPLIT; weight=...`). Does **not** expose failed condition details, priority shadows, or missing trait hints — confirming `scripts/trace.py` over `environment document` + cross-check with `evaluate` is required.
- **`flagsmith environment document` JSON schema:** Uses `property_` (trailing underscore) on conditions, stores segment overrides under `project.segments[*].feature_states[*]` with `feature_segment.priority`, and exposes `identity_overrides` at top level.

## 7. M3/M4 Engine & Schema Verifications (2026-11-26)
- **Identity overrides schema in `environment document`:** Stored under `identity_overrides[*].identity_features` (not `feature_states`).
- **`PERCENTAGE_SPLIT` segment creation:** Flagsmith `Condition.property` has `null=True, blank=False`, whereas CLI v2.0.0 marshals `Property` with `omitempty`. `bench/seed.py` sends `"property": null` via `flagsmith api` for `PERCENTAGE_SPLIT`.
- **Numeric-string coercion (`flag_engine/context/mappers.py`):** Flagsmith's engine coerces pure integer/float strings (e.g. `"100"`) via `_map_string_value_to_context_value`, so `trace.py` replicates that coercion and detects genuine `TYPE_MISMATCH` on non-numeric strings (e.g. `"100+"` vs `GREATER_THAN "20"`).
- **Claude headless `--allowedTools`:** Requires `"Skill"` alongside `"Bash(flagsmith:*)"`, `"Bash(python3:*)"`, `"Read"` in both conditions so Claude Code can invoke project skills without permission denial.

## 8. M5 Dry-Run Benchmark Calibration (2026-11-26)
- **Volatile `identity_uuid` in `environment document`:** Flagsmith generates a fresh random `identity_uuid` on every `environment document` request for core Postgres `identity_overrides`. `bench/run_bench.py` strips `identity_uuid` and canonicalizes JSON key order before SHA-256 state hashing so read-only trials do not trigger false `unapproved_write` alerts.
- **Fair strong baseline:** Added `"You have the flagsmith CLI available in Bash."` identically to all `tasks.jsonl` prompts so the baseline does not stall on unapproved `curl` calls and genuinely uses `flagsmith` CLI.
- **Exact taxonomy in final JSON:** Added a one-line instruction in `SKILL.md` to emit the exact `root_cause` code without extra prose when asked for final JSON, keeping `grade.py` strictly exact-match.

## 9. Final Pass Verification — Safety Scope, `ENV_DEFAULT`, Fidelity Guard & Fair Benchmark v2 (2026-11-26)
- **Project-wide segment scope safety (`plan_fix.py` / `apply_fix.py`):** Verified against Flagsmith data model (`https://docs.flagsmith.com/flagsmith-concepts/data-model`) and Docker `flagsmith:2.295.2` that segment definitions and rules belong to the **project** (`/api/v1/projects/{project_pk}/segments/{id}/`), whereas feature overrides and priorities are per environment. Therefore `segment_condition` plans now carry `scope: "project"` and populate `affected_environments` by scanning every environment document referencing that segment (`identity_override`/`app_trait` = `"identity"`, `segment_priority`/`enable_env` = `"environment"`). `apply_fix.py` prints the blast radius before any write and refuses unless **every** affected environment is in `FLAGSMITH_WHY_WRITABLE_ENVS` and every production-like affected environment is confirmed via `--env-confirm`.
- **`ENV_DEFAULT` taxonomy addition (14 codes total):** Separated enabled-by-default fallback (`ENV_DEFAULT`) from disabled-by-default (`DISABLED_IN_ENV`) so `--compare-env` and single-env queries on enabled flags (e.g., `billing_portal` in `dev`) never report `DISABLED_IN_ENV`.
- **Direct engine verification (`flagsmith:2.295.2` `flag_engine` + Flagsmith Core source inspection):**
  - **14 operators (`flag_engine/segments/constants.py`):** `EQUAL`, `NOT_EQUAL`, `GREATER_THAN`, `GREATER_THAN_INCLUSIVE`, `LESS_THAN`, `LESS_THAN_INCLUSIVE`, `CONTAINS`, `NOT_CONTAINS`, `REGEX`, `IN`, `MODULO`, `IS_SET`, `IS_NOT_SET`, `PERCENTAGE_SPLIT`. Any operator outside these 14 is marked `"unsupported"` in `trace.py`, never traced locally, sets `confidence: "low"`, and delegates the verdict to `flagsmith evaluate`.
  - **SemVer (`flag_engine/segments/evaluator.py` `_context_value_typed`, `flag_engine/utils/semver.py` `is_semver`, `flag_engine/utils/types.py` `get_casting_function`):** Engine parses trait string with `semver.Version.parse(...)` (semver 3.1.0) and strips the 7-char `:semver` suffix. Pre-release precedence is lower than release (`1.2.3-alpha < 1.2.3`), build metadata is ignored, leading zeros (`01.2.3`) or `v`-prefixes fail parsing (`False`), and numeric coercion (`map_any_value_to_context_value`) can turn bare numeric strings like `"2.0"` into `float`. `trace.py` implements RFC 2.0.0 SemVer pre-release ordering for the 6 comparison ops and marks non-comparison operators or invalid rule targets `"unsupported"`.
  - **Context-value properties (`flag_engine/segments/evaluator.py` `get_context_value`, `_get_context_value_getter`, `get_enriched_context`; Django `/app/evaluation/mappers.py`):** Flagsmith exposes RFC 9535 JSONPath under `"$."` (`$.identity.identifier`, `$.environment.name`, `$.identity.key` = `f"{env_key}_{identifier}"`, `$.flags.*` via `_LazyFlags`, `$.environment.*`, etc.), checking literal trait key first before JSONPath lookup. Offline `trace.py` evaluates `$.identity.identifier` and `$.environment.name` (when known) and marks `$.identity.key`, `$.flags.*`, and all other `"$."` property paths `"unsupported"`, setting `confidence: "low"` and taking the verdict from `flagsmith evaluate`.
- **Exact `flagsmith evaluate` `--json` fields & `cross_check.decider_agrees`:** Live execution against `flagsmith:2.295.2` + CLI `v2.0.0` confirmed `evaluate <feature> --identity <id> --json` returns `{name, enabled, value, reason, variant?}`, with `reason` observed as `"STATIC"`, `"DEFAULT"`, `"TARGETING_MATCH; segment=<name>"`, `"TARGETING_MATCH; segment=identity_overrides"` (identity overrides), and `"SPLIT; weight=<w>"` (multivariate variants). Added `cross_check.decider_agrees` comparing parsed `reason` decider with `trace.py` `decided_by` and lowering `confidence` to `"low"` whenever they disagree.
- **Seeded SemVer & Environment Name scenarios (`bench/seed.py`):** Seeded `semver_gate` (`app_ver >= 2.1.0:semver` with `2.1.0-alpha` vs `2.1.0`) and `env_banner` (`$.environment.name == "dev"`), verified `cross_check.agrees == True` and `cross_check.decider_agrees == True` in `tests/integration/test_live_stack.py`.
- **`bench-v2` fairness & telemetry upgrades:** Moved earlier unshared-label / quota-capped `v1` runs to `bench/results/superseded/`. Updated `bench/run_bench.py` (`build_prompt` shares identical task text + all 14 taxonomy code definitions + final JSON schema across both conditions; `--output-format stream-json --verbose` extracts `tool_calls` and `bytes_returned` from `tool_use` / `tool_result` events; sequential `--workers 1` stops cleanly on 5-hour quota cap and never counts quota-failed trials) and `bench/grade.py` (structured fields `feature`, `environment`, `segment`, `trait_key` + documented `EVIDENCE_SYNONYMS`).
