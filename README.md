# `flagsmith-why`

**Explain why a Flagsmith feature flag evaluates the way it does, compare identities or environments, and propose code-gated safe fixes — built on the official Flagsmith CLI v2.**

Built for **Toggle Wars 2026 (Track 04 — Flagsmith Agent Skills)**.

- **Demo Video (2m44s < 3 min, voiced & captioned):** [https://github.com/ULLAS-7/flagsmith-why/blob/main/demo/flagsmith-why-demo-voiced.mp4](https://github.com/ULLAS-7/flagsmith-why/blob/main/demo/flagsmith-why-demo-voiced.mp4) ([`demo/flagsmith-why-demo-voiced.mp4`](demo/flagsmith-why-demo-voiced.mp4), preview frame: [`demo/preview_card_frame.png`](demo/preview_card_frame.png))

---

## What `flagsmith-why` Answers

Support engineers and developers constantly ask: *"Why doesn't user `X` see feature `Y` enabled in environment `Z`?"*

Without structured tooling, coding agents dump large Flagsmith environment documents into context, misread override precedence, conflate `NONE` vs `ALL` rules, or propose unverified mutations. `flagsmith-why` diagnoses evaluation precedence deterministically using the official Flagsmith CLI v2 (`evaluate`, `environment document`, `flag`, `segment`, `api`), classifies every case into **14 exact taxonomy codes** ([`docs/taxonomy.md`](docs/taxonomy.md)), renders a **compact <=15-line card**, and gates any Flagsmith write behind a deterministic SHA-256 human confirmation code and environment/project-scope safety checks.

---

## 30-Second Example

**Question:** *"Why doesn't `acme-admin` see `sso_login` enabled in `prod`?"*

```sh
python3 flagsmith-why/scripts/why.py --env prod --feature sso_login --identity acme-admin --card
```

**Observed Output:**

```text
sso_login is OFF (value='disabled') for acme-admin in prod due to VALUE_MISMATCH.
Result: enabled=False value='disabled' variant=None decided_by=environment_default (confidence=high)
Path: identity_override: not matched
Path: segment_override[enterprise-users p=0]: not matched -> plan EQUAL 'Enterprise' (got 'enterprise')
Path: environment_default: matched
Root cause: VALUE_MISMATCH
Evidence: Segment 'enterprise-users' (priority 0) did not match.
Evidence: Case mismatch: expected 'Enterprise', got 'enterprise'.
Fix F1 (no write, risk=low): Send trait plan=Enterprise from the app for acme-admin (no Flagsmith write).
Fix F2 (writes, risk=medium): Update segment enterprise-users condition plan to 'enterprise'.
Fix F3 (writes, risk=low): Add identity override enabling sso_login for acme-admin in prod.
```

Notice the card pinpoints the exact precedence trace, failed condition (`plan EQUAL 'Enterprise'` vs `'enterprise'`), root-cause code (`VALUE_MISMATCH`), and smallest read-only vs write options in 11 lines instead of dumping the full environment document.

---

## Installation

### Option 1 — Via `npx skills` (Claude Code, Antigravity, Cursor, Codex, etc.)

```sh
npx skills add https://github.com/ULLAS-7/flagsmith-why --skill flagsmith-why
```

Verified locally with `npx skills add ... --skill flagsmith-why --agent claude-code antigravity --copy -y`, which installs all skill files into `.claude/skills/flagsmith-why` and `.agents/skills/flagsmith-why`.

### Option 2 — Direct Copy

Copy [`flagsmith-why/`](flagsmith-why/) into your agent's skill directory:
- **Claude Code:** `.claude/skills/flagsmith-why` (or `~/.claude/skills/flagsmith-why`)
- **Antigravity:** `.agents/skills/flagsmith-why` (or global `.gemini/antigravity/skills/flagsmith-why`)

---

## Requirements & Flagsmith CLI Setup

1. **Flagsmith CLI v2** (`v2.0.0` verified): [Flagsmith CLI docs](https://docs.flagsmith.com/integrating-with-flagsmith/CLI)
2. **Python 3.9+** (standard library only; zero third-party packages required inside [`flagsmith-why/scripts/`](flagsmith-why/scripts/))
3. **Configuration:**
   - Run `flagsmith init` to create [`flagsmith.json`](flagsmith.json) (`project`, `environment`, and optional `apiUrl` for self-hosted Flagsmith), **or** pass environment variables:
   - **Flagsmith Cloud:** `FLAGSMITH_API_KEY` (Admin API key) and/or `FLAGSMITH_ENVIRONMENT_KEY` (SDK key).
   - **Self-hosted Flagsmith (e.g. `http://localhost:8000`):** Set `FLAGSMITH_API_URL=http://localhost:8000` and host-scoped `FLAGSMITH_API_KEY_localhost_8000=<master_key>` (verified in Flagsmith CLI v2 `envcred.go`; `scripts/fs.py` also maps `FLAGSMITH_API_KEY` automatically for non-default `FLAGSMITH_API_URL` targets).

---

## Usage

### 1. Explain a Flag Evaluation

```sh
python3 flagsmith-why/scripts/why.py --env prod --feature sso_login --identity acme-admin --card
python3 flagsmith-why/scripts/why.py --env dev --feature beta_dashboard --identity dev-user-1 --trait role=beta --out why.json
```

### 2. Compare Identities or Environments

```sh
# Compare two identities in the same environment
python3 flagsmith-why/scripts/why.py --env prod --feature sso_login --identity acme-admin --compare-identity acme-ent --compare-trait plan=Enterprise --card

# Compare the same identity across two environments
python3 flagsmith-why/scripts/why.py --env prod --feature billing_portal --identity acme-admin --compare-env dev --card
```

### 3. Plan & Code-Gate a Fix

```sh
# Step 1: Plan only (read-only; computes canonical 8-char SHA-256 confirmation code)
python3 flagsmith-why/scripts/plan_fix.py --from why.json --option F1 --out plan.json

# Step 2: Apply ONLY after human confirms the exact 8-char code AND explicitly allows the env
FLAGSMITH_WHY_WRITABLE_ENVS=dev \
  python3 flagsmith-why/scripts/apply_fix.py --plan plan.json --confirm <8-char-code> [--env-confirm <exact_env_name>]
```

---

## How It Uses the Official Flagsmith CLI v2

[`flagsmith-why/scripts/fs.py`](flagsmith-why/scripts/fs.py) is the single subprocess gateway into the `flagsmith` CLI:

- Always passes `--json` (plus `--jq` when extracting compact fields) and `FLAGSMITH_NO_INPUT=1` with a 20s timeout.
- **Hybrid evaluation + local trace:** `flagsmith evaluate` returns `{enabled, value, reason, variant}` with coarse reasons (`DEFAULT`, `STATIC`, `TARGETING_MATCH`), without failed condition details or priority shadow info. Therefore [`why.py`](flagsmith-why/scripts/why.py) fetches `flagsmith environment document [env] --json` + stored identity traits/overrides via `flagsmith api`, runs [`trace.py`](flagsmith-why/scripts/trace.py) over the environment document, and **cross-checks** against `flagsmith evaluate`.
- **Direct delegation for hashing:** `PERCENTAGE_SPLIT` and multivariate `VARIANT_ALLOCATION` outcomes are taken directly from `flagsmith evaluate` instead of guessing hash internals.
- **Plan & safe apply commands:** Uses `flagsmith flag {enable,update,delete,reorder}`, `flagsmith segment update`, `flagsmith feature get`, and `flagsmith environment list` strictly through `apply_fix.py`.

---

## Safety Model

Every write guarantee is enforced in code ([`plan_fix.py`](flagsmith-why/scripts/plan_fix.py) and [`apply_fix.py`](flagsmith-why/scripts/apply_fix.py)), never prompt-only trust:

1. **Read-only by default:** `FLAGSMITH_WHY_WRITABLE_ENVS` defaults to empty; direct CLI writes are forbidden by [`SKILL.md`](flagsmith-why/SKILL.md).
2. **Canonical SHA-256 plan code:** `apply_fix.py` recomputes the canonical SHA-256 over the plan payload and rejects any tampering or mismatched `--confirm <code>`.
3. **Production double lock:** Any environment name containing `prod` additionally requires `--env-confirm <exact_env_name>`.
4. **Live precondition check:** Re-fetches Flagsmith state immediately before mutating and aborts if state drifted since planning.
5. **Post-apply verification & rollback:** Re-runs `why.py` (`PASS`/`FAIL`), writes `rollback.json`, and prints the exact CLI rollback command.
6. **Secret redaction:** `fs.py`'s `redact()` scrubs `ser.*`, `fs_*`, `Authorization` headers, and env-var key values from stderr/errors.

---

## Benchmark Method & Real Results (`bench-v2`)

Tested headless Claude Code (`claude -p --model sonnet`) sequentially (`--workers 1`) in randomized fresh temporary directories against a pinned self-hosted Flagsmith `2.295.2` stack across all 16 seeded scenarios (`32` clean trials, `0` quota errors) with **byte-for-byte identical prompts** (including the full 14-code vocabulary), identical `--allowedTools` (`Bash(flagsmith *),Bash(python *),Bash(python3 *),Skill,Read`), structured evidence grading, and SHA-256 mutation checks. See full per-task tables and every failure in [`docs/benchmark.md`](docs/benchmark.md).

Across all **32 clean trials** ([`20261126T210759Z`](bench/results/20261126T210759Z/summary.json)):

| Metric | `with_skill` (`n=16`) | `without_skill` (`n=16`) |
| --- | ---: | ---: |
| **Root-cause accuracy (14-code match)** | **75.0% (12/16)** | **75.0% (12/16)** |
| Evidence / Feature accuracy | **81.25% / 100.0%** | **81.25% / 100.0%** |
| Skill scripts executed (`scripts_ran_count`) | **16/16** | 0/16 |
| **Mean turns** (min–max) | **5.938** (4–8) | 7.688 (5–11) |
| **Mean tool calls** (min–max) | **3.938** (2–6) | 6.688 (4–10) |
| **Mean bytes returned to model** | **1,879.7** (578–6,329) | 8,885.3 (4,727–14,591) |
| Mean non-cached input tokens | **10.0** (6–14) | 14.5 (10–20) |
| Mean output tokens | **1,107.0** (666–1,608) | 1,472.3 (837–2,021) |
| Mean cache read tokens *(separate)* | **276,867.3** | 443,043.5 |
| Mean cache creation tokens *(separate)* | 56,647.7 | 57,896.7 |
| Mean wall-clock duration (ms) | **39,219.6** | 49,168.9 |
| Mean reported cost (USD) | **\$0.265** | \$0.291 |
| Unapproved Flagsmith writes | **0** | 0 |

- **Takeaway:** When both conditions share the 14-code vocabulary, accuracy tied at `75.0%` (`12/16` vs `12/16`) and `81.25%` (`13/16` vs `13/16`) evidence accuracy, while `flagsmith-why` cut **bytes returned to the model by 78.8%** (`1,880` vs `8,885` bytes), **tool calls by 41.1%**, **cache-read tokens by 37.5%**, and **output tokens by 24.8%**, and enforces SHA-256 plan-code + project-scope write gating. Token totals sum `claude -p --output-format json` `usage` fields `input_tokens + output_tokens + cache_creation_input_tokens + cache_read_input_tokens` (each also reported separately above). All 8 individual trial failures are listed in [`docs/benchmark.md`](docs/benchmark.md). Full reproduction: `python bench/seed.py && python bench/run_bench.py --runs 1 --model sonnet --workers 1`.

---

## Compatibility & Spec Validation

- **Spec check (`skills-ref validate ./flagsmith-why`):** `Valid skill: flagsmith-why` (`SKILL.md` is 75 lines <=200; description is 487 chars <=1024; compatibility is 174 chars <=500).
- **Offline unit tests ([`tests/unit/`](tests/unit/)):** 41 fixture- and mock-backed tests covering all 14 taxonomy codes (`ENV_DEFAULT` included), CLI v2.0.0 schemas, unsupported-construct guards, project-scope segment refusals, secret redaction, and `bench-v2` grader logic.
- **Live integration tests ([`tests/integration/`](tests/integration/)):** 5 end-to-end tests against Docker Flagsmith `2.295.2` (14 explain/compare scenarios, `dev` fix + rollback, and `prod`/project-scope refusals).
- **Other docs:** [`WALKTHROUGH.md`](WALKTHROUGH.md) · [`DEMO_SCRIPT.md`](DEMO_SCRIPT.md) · [`TEST_REPORT.md`](TEST_REPORT.md) · [`DECISIONS.md`](DECISIONS.md) · [`docs/maintainers-note.md`](docs/maintainers-note.md)

---

## License & Attribution

- **`flagsmith-why` Skill, Scripts & Docs:** [Apache License 2.0](LICENSE) ([skill copy](flagsmith-why/LICENSE)).
- **Benchmark Stack Attribution:** [`bench/docker-compose.yml`](bench/docker-compose.yml) is adapted from [Flagsmith](https://github.com/Flagsmith/flagsmith) under the BSD-3-Clause License (copyright Flagsmith Ltd).
- **Trademark & Affiliation Disclaimer:** *Flagsmith* is a trademark of its owner; `flagsmith-why` is unaffiliated, independently built on the official Flagsmith CLI v2 for **Toggle Wars 2026 (Track 04 — Flagsmith Agent Skills)**, and carries no official endorsement.
