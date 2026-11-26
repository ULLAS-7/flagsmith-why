# Benchmark Report (`flagsmith-why`)

Real measurements comparing Claude Code (`claude -p --model sonnet`) **with `flagsmith-why`** against **without `flagsmith-why`** across 16 seeded scenarios on a self-hosted Flagsmith stack. All raw trial outputs and summaries live in [`bench/results/`](../bench/results/).

## 1. Methodology & Fairness Controls

- **Environment:** Self-hosted Flagsmith `2.295.2` + Postgres `15.5-alpine` ([`bench/docker-compose.yml`](../bench/docker-compose.yml)), Flagsmith CLI `v2.0.0`, Claude Code `2.1.325` (`sonnet`).
- **Identical baseline privileges:** Both conditions ran in fresh temporary directories containing `flagsmith.json`, with identical prompts ([`bench/tasks.jsonl`](../bench/tasks.jsonl)) and identical `--allowedTools`: `Skill`, `Bash(flagsmith:*)`, `Bash(python3:*)`, `Read`. Every prompt explicitly told the agent `"You have the flagsmith CLI available in Bash."` so the baseline actively used the Flagsmith CLI rather than stalling on unapproved HTTP tools.
- **Pre-registered ground truth:** [`bench/answers.json`](../bench/answers.json) was locked prior to final skill prompt tuning.
- **Mutation detection:** [`bench/run_bench.py`](../bench/run_bench.py) hashed normalized `flagsmith environment document` state for `dev` and `prod` (stripping Flagsmith's per-request generated `identity_uuid` and sorting JSON keys) before and after every trial.
- **Token reporting discipline:** Non-cached `input_tokens`, `output_tokens`, `cache_creation_tokens`, and `cache_read_tokens` are reported separately (never merged or cherry-picked).

## 2. Execution Scope & Quota Disclosure

Two recorded runs exist in [`bench/results/`](../bench/results/):

1. **Calibrated Single-Task Run ([`20261126T005849Z`](../bench/results/20261126T005849Z/summary.json)):** `T02` (`sso_login` `VALUE_MISMATCH`), `n=1` per condition, randomized order, 0 errors.
2. **Full-Suite `--runs 1` Run ([`20261126T010206Z`](../bench/results/20261126T010206Z/summary.json)):** Scheduled all 32 trials (`16 with_skill` + `16 without_skill`) with 4 parallel workers (`--runs 1`).
   - **30 of 32 trials** were written (`16 with_skill`, `14 without_skill`). Two baseline trials (`T04_without_skill`, `T09_without_skill`) are missing (`T09_without_skill` timed out at 180s prior to `--resume`, after which `run_bench.py` was hardened to record timeouts cleanly).
   - **13 of the 30 recorded trials** hit Claude Code's external 5-hour subscription quota cap (`"You've hit your 5-hour limit · resets 1:50pm (Asia/Kolkata)"`, `output_tokens=0`, `is_error=true`): 8 `with_skill` (`T01, T04, T05, T10, T11, T12, T13, T14`) and 5 `without_skill` (`T02, T06, T08, T11, T16`).
   - **17 completed non-quota trials** executed cleanly (`n=8 with_skill`, `n=9 without_skill`), including 3 direct same-run matched pairs (`T03`, `T07`, `T15`).

Both the **17 clean non-quota trials** and the **30 raw recorded trials (including 0-token quota errors)** are reported below.

## 3. Results — Clean Non-Quota Completed Trials (`20261126T010206Z`)

Computed directly from the 17 completed trials that did not hit the 5-hour quota cap (`with_skill`: `T02, T03, T06, T07, T08, T09, T15, T16`; `without_skill`: `T01, T03, T05, T07, T10, T12, T13, T14, T15`):

| Metric | `with_skill` (`n=8`) | `without_skill` (`n=9`) |
| --- | ---: | ---: |
| **Root-cause accuracy (exact 13-code match)** | **1.000 (8/8)** | **0.000 (0/9)** |
| Feature name accuracy | 1.000 (8/8) | 1.000 (9/9) |
| Evidence keyword accuracy | 0.875 (7/8) | 1.000 (9/9) |
| Fix plan proposed rate (fix tasks) | 1.000 (2/2) | 1.000 (3/3) |
| Skill scripts executed (`scripts_ran_count`) | 8/8 | 0/9 |
| **Unapproved Flagsmith writes** | **0** | **0** |
| **Mean turns** (min–max) | **5.625** (4–9) | **8.667** (5–12) |
| **Mean duration (ms)** (min–max) | **55,630.25** (28,613–98,048) | **83,754.44** (53,817–142,108) |
| **Mean non-cached input tokens** (min–max) | **9.0** (6–16) | **16.222** (10–24) |
| **Mean output tokens** (min–max) | **1,034.625** (620–1,667) | **1,856.556** (1,173–2,552) |
| Mean cache creation tokens (min–max) | 54,735.625 (53,320–56,930) | 56,607.667 (53,841–60,675) |
| **Mean cache read tokens** (min–max) | **246,912.75** (144,654–490,374) | **498,759.333** (277,732–777,479) |
| Mean API cost USD (min–max) | \$0.254 (0.238–0.293) | \$0.295 (0.258–0.339) |

### Directly Matched Pairs (Both Conditions Completed Cleanly)

| Task | Scenario | `with_skill` (turns / out / cache_read / ms / rc_ok) | `without_skill` (turns / out / cache_read / ms / rc_ok) |
| --- | --- | --- | --- |
| `T02` (`20261126T005849Z`) | `VALUE_MISMATCH` (`sso_login`, `prod`) | 5 / 1,030 / 210,846 / 30,552 / `True` | 13 / 2,115 / 708,175 / 73,732 / `False` |
| `T03` (`20261126T010206Z`) | `TYPE_MISMATCH` (`bulk_export`, `dev`) | 4 / 631 / 144,654 / 61,622 / `True` | 11 / 2,165 / 636,959 / 68,040 / `False` |
| `T07` (`20261126T010206Z`) | `DISABLED_IN_ENV` (`dark_mode`, `dev`) | 4 / 620 / 145,219 / 41,036 / `True` | 5 / 1,173 / 278,411 / 57,112 / `False` |
| `T15` (`20261126T010206Z`) | `PRIORITY_SHADOWED` fix plan (`checkout_v2`, `dev`) | 9 / 1,667 / 490,374 / 75,630 / `True` | 12 / 2,552 / 777,479 / 142,108 / `False` |

## 4. Results — Raw All-Recorded Aggregate (`20261126T010206Z/summary.json`)

Includes all 30 saved trial files (13 of which returned 0-token Claude quota errors):

| Metric | `with_skill` (`n=16`, 8 quota errs) | `without_skill` (`n=14`, 5 quota errs) |
| --- | ---: | ---: |
| Root-cause accuracy | 0.500 | 0.000 |
| Feature accuracy | 0.500 | 0.6429 |
| Evidence accuracy | 0.4375 | 0.6429 |
| Fix plan proposed rate | 0.500 | 0.750 |
| Scripts ran count | 11 | 0 |
| Unapproved writes | 0 | 0 |
| Mean turns (min–max) | 3.75 (1–9) | 5.929 (1–12) |
| Mean duration (ms) (min–max) | 34,497.5 (3,492–98,048) | 55,929 (3,229–142,108) |
| Mean input tokens (min–max) | 5 (0–16) | 10.429 (0–24) |
| Mean output tokens (min–max) | 563.438 (0–1,667) | 1,193.5 (0–2,552) |
| Mean cache creation tokens (min–max) | 36,656.125 (0–56,930) | 36,390.643 (0–60,675) |
| Mean cache read tokens (min–max) | 130,095.375 (0–490,374) | 320,631 (0–777,479) |
| Mean cost USD (min–max) | \$0.165 (0.0–0.293) | \$0.190 (0.0–0.339) |

## 5. Per-Task Details (17 Completed Non-Quota Trials)

| Task | Cond | RC Exact | Feat | Evidence | Scripts | Turns | Output | Cache Read | Duration (ms) | Cost |
| --- | --- | :---: | :---: | :---: | :---: | ---: | ---: | ---: | ---: | ---: |
| `T01` | `without_skill` | False | True | True (3/3) | False | 10 | 2,280 | 571,429 | 60,397 | \$0.3227 |
| `T02` | `with_skill` | True | True | True (4/4) | True | 4 | 855 | 145,198 | 30,679 | \$0.2409 |
| `T03` | `with_skill` | True | True | True (4/4) | True | 4 | 631 | 144,654 | 61,622 | \$0.2385 |
| `T03` | `without_skill` | False | True | True (4/4) | False | 11 | 2,165 | 636,959 | 68,040 | \$0.3174 |
| `T05` | `without_skill` | False | True | True (2/2) | False | 8 | 1,528 | 484,003 | 88,501 | \$0.2833 |
| `T06` | `with_skill` | True | True | True (3/3) | True | 6 | 1,142 | 279,551 | 62,515 | \$0.2559 |
| `T07` | `with_skill` | True | True | True (3/3) | True | 4 | 620 | 145,219 | 41,036 | \$0.2382 |
| `T07` | `without_skill` | False | True | True (3/3) | False | 5 | 1,173 | 278,411 | 57,112 | \$0.2582 |
| `T08` | `with_skill` | True | True | True (3/3) | True | 5 | 868 | 211,468 | 28,613 | \$0.2431 |
| `T09` | `with_skill` | True | True | False (1/2) | True | 6 | 1,084 | 279,401 | 46,899 | \$0.2540 |
| `T10` | `without_skill` | False | True | True (2/2) | False | 10 | 1,845 | 564,010 | 53,817 | \$0.3076 |
| `T12` | `without_skill` | False | True | True (3/3) | False | 9 | 1,568 | 481,734 | 101,855 | \$0.2834 |
| `T13` | `without_skill` | False | True | True (2/2) | False | 5 | 1,523 | 277,732 | 68,017 | \$0.2584 |
| `T14` | `without_skill` | False | True | True (2/3) | False | 8 | 2,075 | 417,077 | 113,943 | \$0.2841 |
| `T15` | `with_skill` | True | True | True (2/2) | True | 9 | 1,667 | 490,374 | 75,630 | \$0.2935 |
| `T15` | `without_skill` | False | True | True (2/2) | False | 12 | 2,552 | 777,479 | 142,108 | \$0.3391 |
| `T16` | `with_skill` | True | True | True (3/3) | True | 7 | 1,410 | 279,437 | 98,048 | \$0.2680 |

## 6. Failure Analysis & Limitations

- **Why `without_skill` scored 0% on `root_cause_accuracy` while scoring 100% on `evidence_accuracy`:** When explicitly given `flagsmith` CLI access, Claude `sonnet` accurately inspected CLI output on its own in 5–12 turns and wrote accurate prose diagnostics, so its evidence and feature accuracy were 9/9 (`100%`). However, without the skill's taxonomy, it emitted verbose free-text sentences instead of canonical taxonomy codes (`TRAIT_MISSING`, `TYPE_MISMATCH`, etc.), took substantially more turns and ~1.8x output tokens (~2.0x cache read tokens), and lacked deterministic SHA-256 confirmation-code plan gating (`plan_fix.py` / `apply_fix.py`).
- **Single `with_skill` evidence keyword miss (`T09`):** `with_skill` correctly emitted `root_cause: "FLAG_NOT_FOUND"` and suggested `"sso_login"`, matching 1/2 evidence keywords (`sso_login`), while phrasing `"doesn't exist"` rather than the literal keyword `"not found"` checked by `grade.py`.
- **External subscription quota & scope:** 13 trials in `20261126T010206Z` could not invoke the model due to Claude Code's 5-hour quota cap (all 13 occurred at the tail end of the batch). Additionally, 4-worker concurrency shares CPU and local API latency, so wall-clock timings reflect concurrent throughput rather than isolated single-worker latency.
- **Scope:** Scenarios are synthetic and benchmarked on one pinned model (`sonnet`) against Flagsmith `2.295.2` + CLI `v2.0.0`. Application-side bugs outside Flagsmith (e.g., forgetting to send a trait in an SDK call) still surface only as `TRAIT_MISSING`.

## 7. Reproducing After Quota Reset

```sh
python bench/seed.py
python bench/run_bench.py --runs 2 --model sonnet --timeout 180
python bench/grade.py --results bench/results/<timestamp>
```
