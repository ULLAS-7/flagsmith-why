# Demo Video Script (`flagsmith-why`, under 3 minutes)

Total target runtime: **2:50–3:00** (180s max). Real terminal runs only.

## Scene 1 — The Problem (0:00–0:15, 15s)
- **Visual:** Terminal split. Right: raw `flagsmith environment document prod --json` scrolling walls of JSON. Left: support question `"Why doesn't acme-admin see sso_login enabled in prod?"`
- **Voiceover:** *"Every team using feature flags gets asked: why doesn't user X see flag Y? Without structure, AI coding agents dump the environment document into context, burn tokens, and misread precedence."*

## Scene 2 — The Skill Package & Spec Validation (0:15–0:35, 20s)
- **Command:** `ls -R flagsmith-why` and `skills-ref validate ./flagsmith-why`
- **Visual:** Show `SKILL.md` (<200 lines), 5 standard-library Python scripts, 4 progressive-disclosure reference files, `LICENSE` (Apache-2.0), and `Valid skill: flagsmith-why`.
- **Voiceover:** *"`flagsmith-why` is a portable Agent Skill built on the official Flagsmith CLI v2. It validates cleanly against the Agent Skills specification and loads rules progressively only when needed."*

## Scene 3 — Live Diagnosis Card (0:35–1:25, 50s)
- **Command:** `python3 flagsmith-why/scripts/why.py --env prod --feature sso_login --identity acme-admin --card` (and Claude Code answering the natural-language question with the skill).
- **Visual:** Compact <=15-line card showing `sso_login is OFF (value='disabled') ... due to VALUE_MISMATCH`, path (`identity_override: not matched`, `segment_override[enterprise-users p=0]: not matched -> plan EQUAL 'Enterprise' (got 'enterprise')`, `environment_default: matched`), top evidence, and numbered fix options (`F1` no write, `F2`/`F3` marked `writes`).
- **Voiceover:** *"Instead of raw JSON dumps, `why.py` combines `flagsmith evaluate` with a local trace over `environment document`, cross-checks both, and names the exact root cause: `VALUE_MISMATCH` (`Enterprise` vs `enterprise`)."*

## Scene 4 — Code-Gated Safe Fix & Prod Refusal (1:25–2:05, 40s)
- **Commands:**
  1. `why.py --env dev --feature dark_mode --identity dev-user-1 --out why.json`
  2. `plan_fix.py --from why.json --option F1 --out plan.json` -> prints 8-char confirmation code.
  3. Refusal test on `prod` without `FLAGSMITH_WHY_WRITABLE_ENVS` / `--env-confirm prod` -> refused, nothing written.
  4. `FLAGSMITH_WHY_WRITABLE_ENVS=dev apply_fix.py --plan plan.json --confirm <code>` -> applies through Flagsmith CLI, verifies `PASS`, prints rollback command (`flagsmith flag disable dark_mode ...`), then runs rollback to restore state.
- **Voiceover:** *"Writes are off by default. `apply_fix.py` refuses unless the human replies with the plan's 8-character SHA-256 code, the environment is allowlisted, preconditions match, and production-like environments require typing the exact environment name. Every apply verifies and outputs a rollback."*

## Scene 5 — Fair `bench-v2` Benchmark Evidence (2:05–2:40, 35s)
- **Visual:** Show `bench/results/20261126T210759Z/summary.json` / `docs/benchmark.md` table (32 clean trials, `n=16` per condition, identical prompts + 14-code vocabulary).
- **Voiceover:** *"With identical prompts and vocabulary across 32 clean trials, accuracy tied at 75% (12/16 vs 12/16), while `flagsmith-why` cut bytes returned to the model by 78.8%, tool calls by 41.1%, and output tokens by 24.8%, with zero unapproved writes."*

## Scene 6 — Portability & Install (2:40–3:00, 20s)
- **Command:** `npx skills add https://github.com/ULLAS-7/flagsmith-why --skill flagsmith-why` (or copy `.claude/skills/flagsmith-why` / `.agents/skills/flagsmith-why`).
- **Visual:** Show `npx skills add` detecting agents + Flagsmith CLI v2 underneath.
- **Voiceover:** *"Standard-library Python plus the official Flagsmith CLI v2—one install works across Claude Code, Antigravity, Cursor, and any skills-capable agent."*

---

## Compact Voiceover Script (98 words, <=120 words)

> Every Flagsmith team asks why a user sees the wrong flag state. Without structure, agents dump whole environment documents into context.
>
> `flagsmith-why` pairs `flagsmith evaluate` with a deterministic precedence trace and 14 root-cause codes in a compact 15-line card, plus a CI guard command.
>
> Writes are locked by default: `apply_fix.py` requires an 8-character SHA-256 code, an allowlisted environment, and project-wide blast-radius confirmation for shared segments.
>
> Across 32 fair trials with identical prompts, accuracy tied at 75% (12/16 vs 12/16), while `flagsmith-why` cut bytes returned by 78.8%, tool calls by 41.1%, and output tokens by 24.8%.
>
> Install with `npx skills add ULLAS-7/flagsmith-why`.
