# Benchmark Report (`flagsmith-why`) — `bench-v2`

Real measurements comparing Claude Code (`claude -p --model sonnet`) **with `flagsmith-why`** against **without `flagsmith-why`** across 16 seeded scenarios (`32` clean trials: `n=16` per condition, `--runs 1 --workers 1`) on a self-hosted Flagsmith stack. All raw trial outputs and summaries live in [`bench/results/20261126T210759Z/`](../bench/results/20261126T210759Z/summary.json). Earlier v1 runs were moved to [`bench/results/superseded/`](../bench/results/superseded/) because they did not share the 14-code vocabulary with the baseline and hit quota errors.

## 1. Methodology & Fairness Controls (`bench-v2`)

- **Environment:** Self-hosted Flagsmith `2.295.2` + Postgres `15.5-alpine` ([`bench/docker-compose.yml`](../bench/docker-compose.yml)), Flagsmith CLI `v2.0.0`, Claude Code (`sonnet`), sequential execution (`--workers 1`).
- **Identical prompt & vocabulary:** [`bench/run_bench.py`](../bench/run_bench.py) (`build_prompt()`) sends byte-for-byte identical prompts to both conditions, including the full 14-code root-cause vocabulary (each code with a one-line meaning) and the final-JSON schema instruction.
- **Identical privileges:** Both conditions run in fresh temporary directories containing `flagsmith.json`, with identical `--allowedTools`: `Bash(flagsmith *),Bash(python *),Bash(python3 *),Skill,Read`.
- **Structured evidence grading:** [`bench/grade.py`](../bench/grade.py) checks `feature`, `environment`, `segment`, `trait_key`, and `evidence_concepts` with documented synonyms (`EVIDENCE_SYNONYMS`), identically for both conditions.
- **Stream-JSON instrumentation:** Tool calls and bytes returned to the model are counted directly from `--output-format stream-json --verbose` `tool_use` and `tool_result` events.
- **Mutation detection:** Normalized `flagsmith environment document` state for `dev` and `prod` (stripping volatile `identity_uuid` and sorting JSON keys) is SHA-256 hashed before and after every trial.
- **Token reporting discipline:** Non-cached `input_tokens`, `output_tokens`, `cache_creation_tokens` (`cache_creation_input_tokens`), and `cache_read_tokens` (`cache_read_input_tokens`) from `claude -p` JSON `usage` are reported separately. Where a combined token total is shown (e.g., `T02` in the demo), it explicitly sums `input_tokens + output_tokens + cache_creation_input_tokens + cache_read_input_tokens`. No statistical significance claims are made.

## 2. Overall Results (`20261126T210759Z`, 32 Clean Trials)

One trial (`T04_with_skill_run1`) hit Claude Code's 5-hour subscription quota cap mid-batch, was marked excluded, and was cleanly re-run after quota reset via `--resume`. Zero quota-failed trials are counted in the `32` trials below (`n=16` `with_skill`, `n=16` `without_skill`):

| Metric | `with_skill` (`n=16`) | `without_skill` (`n=16`) |
| --- | ---: | ---: |
| **Root-cause accuracy (14-code match)** | **0.750 (12/16)** | **0.750 (12/16)** |
| **Evidence accuracy (structured)** | **0.8125 (13/16)** | **0.8125 (13/16)** |
| Feature name accuracy | 1.000 (16/16) | 1.000 (16/16) |
| Fix plan proposed rate (fix tasks) | 1.000 (4/4) | 1.000 (4/4) |
| Skill scripts executed (`scripts_ran_count`) | **16/16** | 0/16 |
| **Unapproved Flagsmith writes** | **0** | **0** |
| **Turns** — mean (min–max) | **5.938** (4–8) | 7.688 (5–11) |
| **Tool calls** — mean (min–max) | **3.938** (2–6) | 6.688 (4–10) |
| **Bytes returned** — mean (min–max) | **1,879.688** (578–6,329) | 8,885.312 (4,727–14,591) |
| **Duration (ms)** — mean (min–max) | **39,219.562** (18,184–92,258) | 49,168.875 (33,467–63,392) |
| **Non-cached input tokens** — mean (min–max) | **10.0** (6–14) | 14.5 (10–20) |
| **Output tokens** — mean (min–max) | **1,107.0** (666–1,608) | 1,472.312 (837–2,021) |
| **Cache creation tokens** — mean (min–max) | 56,647.688 (54,466–58,696) | 57,896.688 (54,927–61,355) |
| **Cache read tokens** — mean (min–max) | **276,867.312** (141,027–433,390) | 443,043.5 (280,638–631,116) |
| **Reported API cost USD** — mean (min–max) | **\$0.265** (0.240–0.293) | \$0.291 (0.257–0.321) |

With identical 14-code vocabulary in the prompt, both conditions achieved the same `75.0%` root-cause accuracy and `81.25%` evidence accuracy. The skill's measured advantage in `bench-v2` is **efficiency and deterministic safety gating**: `with_skill` used **41.1% fewer tool calls** (`3.94` vs `6.69`), **78.8% fewer bytes returned** to the model (`1,879.7` vs `8,885.3`), **37.5% fewer cache-read tokens**, **24.8% fewer output tokens**, **22.8% fewer turns**, and executed the deterministic `flagsmith-why` scripts in **16/16** trials.

## 3. Per-Task Results (All 32 Trials)

| Task | Cond | RC OK | Got RC | Evidence OK | Scripts | Turns | Tools | Bytes | Input | Output | Cache Create | Cache Read | Duration (ms) | Cost USD |
| --- | --- | :---: | --- | :---: | :---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `T01` | `with_skill` | False | `FLAG_NOT_FOUND` | False (2/5) | True | 8 | 6 | 1,098 | 14 | 1,286 | 56,285 | 425,382 | 43,240 | \$0.2806 |
| `T01` | `without_skill` | True | `TRAIT_MISSING` | True (5/5) | False | 9 | 8 | 14,591 | 18 | 1,780 | 61,355 | 576,642 | 58,343 | \$0.3209 |
| `T02` | `with_skill` | True | `VALUE_MISMATCH` | True (5/5) | True | 4 | 2 | 1,344 | 8 | 907 | 55,275 | 141,027 | 24,758 | \$0.2443 |
| `T02` | `without_skill` | False | `ENVIRONMENT_MISMATCH` | False (2/5) | False | 7 | 6 | 7,085 | 14 | 1,414 | 56,371 | 423,946 | 48,851 | \$0.2820 |
| `T03` | `with_skill` | True | `TYPE_MISMATCH` | True (6/6) | True | 5 | 3 | 1,317 | 8 | 1,006 | 56,862 | 214,361 | 30,552 | \$0.2590 |
| `T03` | `without_skill` | True | `TYPE_MISMATCH` | True (6/6) | False | 9 | 8 | 11,340 | 18 | 1,486 | 58,345 | 570,146 | 52,850 | \$0.3053 |
| `T04` | `with_skill` | False | `ENVIRONMENT_MISMATCH` | False (3/5) | True | 8 | 6 | 1,318 | 14 | 1,237 | 58,696 | 433,390 | 41,920 | \$0.2905 |
| `T04` | `without_skill` | True | `PRIORITY_SHADOWED` | True (5/5) | False | 9 | 8 | 12,705 | 16 | 1,728 | 60,338 | 502,982 | 55,699 | \$0.3090 |
| `T05` | `with_skill` | True | `IDENTITY_OVERRIDE` | True (4/4) | True | 6 | 4 | 1,039 | 10 | 1,146 | 55,043 | 284,515 | 26,520 | \$0.2601 |
| `T05` | `without_skill` | True | `IDENTITY_OVERRIDE` | True (4/4) | False | 7 | 6 | 8,923 | 14 | 1,291 | 58,362 | 428,009 | 48,838 | \$0.2892 |
| `T06` | `with_skill` | True | `SPLIT_BUCKET` | True (4/4) | True | 4 | 2 | 649 | 8 | 774 | 55,092 | 141,144 | 22,432 | \$0.2422 |
| `T06` | `without_skill` | True | `SPLIT_BUCKET` | True (3/4) | False | 6 | 5 | 6,188 | 12 | 1,217 | 55,942 | 332,140 | 34,646 | \$0.2692 |
| `T07` | `with_skill` | True | `DISABLED_IN_ENV` | True (3/3) | True | 8 | 6 | 3,692 | 12 | 1,364 | 58,583 | 356,790 | 51,029 | \$0.2837 |
| `T07` | `without_skill` | True | `DISABLED_IN_ENV` | True (3/3) | False | 5 | 4 | 7,227 | 10 | 837 | 57,448 | 282,528 | 40,873 | \$0.2664 |
| `T08` | `with_skill` | True | `RULE_LOGIC` | True (5/5) | True | 4 | 2 | 1,118 | 6 | 735 | 55,698 | 144,354 | 24,221 | \$0.2446 |
| `T08` | `without_skill` | False | *(no JSON)* | False (3/5) | False | 7 | 6 | 5,222 | 12 | 1,258 | 55,610 | 350,684 | 37,009 | \$0.2701 |
| `T09` | `with_skill` | True | `FLAG_NOT_FOUND` | True (4/4) | True | 4 | 2 | 766 | 6 | 666 | 55,600 | 143,733 | 22,791 | \$0.2434 |
| `T09` | `without_skill` | True | `FLAG_NOT_FOUND` | True (4/4) | False | 5 | 4 | 4,727 | 10 | 949 | 54,927 | 280,638 | 38,754 | \$0.2573 |
| `T10` | `with_skill` | False | *(no JSON)* | True (3/3) | True | 6 | 4 | 1,118 | 10 | 1,068 | 56,963 | 287,859 | 31,919 | \$0.2673 |
| `T10` | `without_skill` | True | `VARIANT_ALLOCATION` | True (3/3) | False | 5 | 4 | 9,565 | 10 | 953 | 58,110 | 284,108 | 33,467 | \$0.2704 |
| `T11` | `with_skill` | False | `UNDETERMINED` | False (2/5) | True | 4 | 2 | 578 | 6 | 772 | 54,466 | 146,193 | 18,184 | \$0.2402 |
| `T11` | `without_skill` | False | `UNDETERMINED` | False (2/5) | False | 10 | 9 | 7,188 | 20 | 1,636 | 56,498 | 631,116 | 63,392 | \$0.3055 |
| `T12` | `with_skill` | True | `ENVIRONMENT_MISMATCH` | True (3/3) | True | 5 | 3 | 857 | 8 | 976 | 55,431 | 214,929 | 34,238 | \$0.2530 |
| `T12` | `without_skill` | True | `ENVIRONMENT_MISMATCH` | True (3/3) | False | 9 | 8 | 8,605 | 18 | 1,703 | 58,645 | 572,196 | 62,018 | \$0.3089 |
| `T13` | `with_skill` | True | `DISABLED_IN_ENV` | True (3/3) | True | 6 | 4 | 2,411 | 10 | 1,300 | 58,156 | 283,069 | 54,718 | \$0.2740 |
| `T13` | `without_skill` | True | `DISABLED_IN_ENV` | True (3/3) | False | 6 | 5 | 7,724 | 12 | 1,514 | 57,565 | 353,873 | 37,970 | \$0.2808 |
| `T14` | `with_skill` | True | `TRAIT_MISSING` | True (5/5) | True | 8 | 6 | 3,384 | 14 | 1,608 | 57,771 | 427,753 | 92,258 | \$0.2900 |
| `T14` | `without_skill` | True | `TRAIT_MISSING` | True (5/5) | False | 7 | 6 | 10,106 | 14 | 1,944 | 59,261 | 428,274 | 52,860 | \$0.2993 |
| `T15` | `with_skill` | True | `PRIORITY_SHADOWED` | True (5/5) | True | 7 | 5 | 3,057 | 12 | 1,292 | 57,876 | 356,800 | 44,105 | \$0.2801 |
| `T15` | `without_skill` | True | `PRIORITY_SHADOWED` | True (5/5) | False | 11 | 10 | 14,589 | 18 | 1,826 | 61,057 | 578,034 | 63,392 | \$0.3203 |
| `T16` | `with_skill` | True | `VALUE_MISMATCH` | True (5/5) | True | 8 | 6 | 6,329 | 14 | 1,575 | 58,566 | 428,578 | 64,628 | \$0.2929 |
| `T16` | `without_skill` | False | `ENVIRONMENT_MISMATCH` | True (5/5) | False | 11 | 10 | 6,380 | 16 | 2,021 | 56,513 | 493,380 | 57,740 | \$0.2956 |

## 4. Every Failure Listed

1. **`T01` (`with_skill`):** Expected `TRAIT_MISSING`, got `FLAG_NOT_FOUND` (evidence `2/5`).
2. **`T02` (`without_skill`):** Expected `VALUE_MISMATCH`, got `ENVIRONMENT_MISMATCH` (evidence `2/5`).
3. **`T04` (`with_skill`):** Expected `PRIORITY_SHADOWED`, got `ENVIRONMENT_MISMATCH` (evidence `3/5`).
4. **`T08` (`without_skill`):** Expected `RULE_LOGIC`, omitted valid final JSON line (evidence `3/5`).
5. **`T10` (`with_skill`):** Expected `VARIANT_ALLOCATION`, omitted valid final JSON line (evidence `3/3` passed).
6. **`T11` (`with_skill`):** Expected `TRAIT_KEY_MISMATCH`, emitted `UNDETERMINED` (evidence `2/5`).
7. **`T11` (`without_skill`):** Expected `TRAIT_KEY_MISMATCH`, emitted `UNDETERMINED` (evidence `2/5`).
8. **`T16` (`without_skill`):** Expected `VALUE_MISMATCH`, got `ENVIRONMENT_MISMATCH` (evidence `5/5` passed).

## 5. Limitations & Reproduction

- Scenarios are synthetic (`n=1` run per task/condition = 32 trials) on one pinned model (`sonnet`) against Flagsmith `2.295.2` + CLI `v2.0.0`. No statistical significance claims are made.
- Reproduce:

```sh
python bench/seed.py
python bench/run_bench.py --runs 1 --model sonnet --workers 1
python bench/grade.py --results bench/results/<timestamp>
```
