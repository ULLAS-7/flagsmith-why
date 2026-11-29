# Toggle Wars 2026 — Track 04 Submission (`flagsmith-why`)

- **Repository:** `https://github.com/ULLAS-7/flagsmith-why`
- **Install:** `npx skills add ULLAS-7/flagsmith-why`
- **video:** `<paste link>` (voiced & captioned demo generated in [`demo/flagsmith-why-demo-voiced.mp4`](demo/flagsmith-why-demo-voiced.mp4))

---

## Track 04 Submission Text

**Project:** `flagsmith-why` — Explain why a Flagsmith feature flag evaluates the way it does, compare identities or environments, and propose code-gated, blast-radius-checked fixes on top of the official Flagsmith CLI v2.

### What It Does
- **Hybrid Diagnosis & Compact Card (`why.py`, `trace.py`):** Pairs `flagsmith evaluate --json` with a deterministic precedence trace over `flagsmith environment document`, cross-checks both (`cross_check.agrees` and `cross_check.decider_agrees`), classifies evaluations into a **14-code taxonomy** (including `ENV_DEFAULT`), marks unsupported operators/JSONPath constructs (`$.identity.key`, `$.flags.*`) as `unsupported` with `confidence="low"`, renders a `<=15`-line card, and ends with a runnable CI guard command (`flagsmith eval <feature> --identity <probe> ... --test`).
- **Compare Mode (`--compare-identity`, `--compare-env`):** Pinpoints the exact first divergence step between two identities or two environments.
- **Safety-Gated Fixes (`plan_fix.py`, `apply_fix.py`):** Writes are disabled by default (`FLAGSMITH_WHY_WRITABLE_ENVS` empty). `plan_fix.py` tags every plan with `scope` (`identity | environment | project`), `affected_environments`, and a deterministic 8-char SHA-256 confirmation code. Project-scoped segment edits are refused unless every affected environment is allowlisted and every production-like affected environment is confirmed via `--env-confirm`. Every apply checks live preconditions, verifies `PASS`, and writes `rollback.json`.

### Fair Benchmark (`bench-v2`, 32 Clean Trials, `n=16` per Condition)
Tested headless Claude Code (`claude -p --model sonnet`, `--workers 1`) across 16 seeded Flagsmith `2.295.2` scenarios with byte-for-byte identical prompts (including the shared 14-code vocabulary), identical `--allowedTools`, and `0` quota-failed trials counted:
- **Accuracy tied:** **75.0% (12/16)** vs **75.0% (12/16)** root-cause accuracy; **81.25% (13/16)** vs **81.25% (13/16)** evidence accuracy; **100.0% (16/16)** feature accuracy; **0** unapproved writes.
- **Efficiency gains (`with_skill` vs `without_skill`):**
  - **Bytes returned to model:** **-78.8%** (`1,879.7` vs `8,885.3` bytes)
  - **Tool calls:** **-41.1%** (`3.938` vs `6.688`)
  - **Output tokens:** **-24.8%** (`1,107.0` vs `1,472.3`)
  - **Cache-read tokens:** **-37.5%** (`276,867.3` vs `443,043.5`)
  - **Turns:** **-22.8%** (`5.938` vs `7.688`)
  - **Duration:** **-20.2%** (`39,219.6 ms` vs `49,168.9 ms`)
- **Token fields:** `claude -p` JSON `usage` fields `input_tokens`, `output_tokens`, `cache_creation_input_tokens`, and `cache_read_input_tokens` are reported separately in `docs/benchmark.md`; combined `T02` token totals in the demo sum `input_tokens + output_tokens + cache_creation_input_tokens + cache_read_input_tokens`.
- **All 8 failures documented** in `docs/benchmark.md` (`T01`, `T04`, `T10`, `T11` for `with_skill`; `T02`, `T08`, `T11`, `T16` for `without_skill`).
