# Superseded Benchmark Runs (`v1`)

These early runs (`20261126T005849Z` and `20261126T010206Z`) are archived and **superseded** by `bench-v2` for two reasons:

1. **Unshared vocabulary in prompt (unfair taxonomy comparison):** Prompts in `v1` did not give the baseline (`without_skill`) the taxonomy code list or one-line meanings. Measuring exact taxonomy string matches when only `with_skill` knew the 13 code names conflated label knowledge with diagnostic accuracy (the baseline actually achieved `100%` prose evidence accuracy vs `87.5%` for `with_skill` on completed trials).
2. **Quota interruptions & missing tool-result metrics:** `20261126T010206Z` ran `--workers 4` and hit Claude Code's 5-hour quota cap on 13 of 30 recorded trials (plus 2 missing baseline trials), and did not capture `tool_calls` count or `bytes_returned` from `stream-json` `tool_result` events.

All active benchmark measurements after `bench-v2` share the identical task text, full 14-code taxonomy vocabulary, final-JSON instruction, and structured synonym-aware evidence grader across both conditions, run sequentially (`--workers 1`), and exclude any quota-failed trials.
