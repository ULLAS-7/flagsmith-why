# Skill-Authoring Notes for Flagsmith Maintainers (`flagsmith-why`)

Notes captured while building `flagsmith-why` on **Flagsmith CLI `v2.0.0`** and **Flagsmith `2.295.2`** (Toggle Wars 2026 Track 04):

1. **Coarse `reason` in `flagsmith evaluate --json`:** `evaluate` returns `{name, enabled, value, reason, variant}` (`DEFAULT`, `STATIC`, `TARGETING_MATCH; segment=...`), omitting which condition failed, near-miss trait keys, or shadowed overrides. Adding an optional `--explain` / `--trace` JSON field to `flagsmith evaluate` (or SDK evaluation metadata) would eliminate the need for clients/skills to inspect `environment document` separately.
2. **Self-hosted host-scoped credentials (`envcred.go`):** Against self-hosted instances (`FLAGSMITH_API_URL=http://localhost:8000`), Flagsmith CLI `v2.0.0` ignores unscoped `FLAGSMITH_API_KEY` and reads host-scoped `FLAGSMITH_API_KEY_<host>_<port>`. Documenting this prominently on the CLI setup page avoids auth friction for self-hosted users.
3. **`PERCENTAGE_SPLIT` condition property serialization:** Flagsmith `2.295.2` rejects empty-string `""` for `Condition.property` on `PERCENTAGE_SPLIT` segments and requires JSON `null`. Because `flagsmith segment create` marshals `Property` with `omitempty`, `PERCENTAGE_SPLIT` creation currently requires `flagsmith api` with explicit `"property": null`.
4. **Environment document volatile UUIDs:** `flagsmith environment document` regenerates `identity_uuid` on every request for identity overrides. Excluding `identity_uuid` during canonical document diffs keeps change detection deterministic.
