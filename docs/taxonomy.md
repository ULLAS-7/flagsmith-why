# Root-Cause Taxonomy (`flagsmith-why`)

`flagsmith-why` classifies every flag evaluation explanation into exactly one of 14 codes:

| Code | Decided By | Meaning | Primary Fix Options |
| --- | --- | --- | --- |
| `FLAG_NOT_FOUND` | — | Feature does not exist in project/environment (suggests close matches) | Verify flag name |
| `ENVIRONMENT_MISMATCH` | `environment_default` | Unknown `--env`, or flag is off with zero overrides in queried env while active in another env | Switch `--env` or enable in target env (`enable_env`) |
| `DISABLED_IN_ENV` | `environment_default` | Environment default is off and no identity/segment override matched | Enable default (`enable_env`) or add override (`identity_override`) |
| `ENV_DEFAULT` | `environment_default` | Environment default is enabled (no identity/segment overrides decided it) | Disable for user (`identity_override`) if unintended |
| `IDENTITY_OVERRIDE` | `identity_override` | Explicit per-identity override decides the flag state/value | Remove override (`identity_override`) |
| `SEGMENT_MATCHED` | `segment_override` | Segment override matched and applied (expected positive case) | — |
| `TRAIT_MISSING` | `environment_default` | Segment condition requires a trait key not present on the identity | Send trait from app (`app_trait`) or add `identity_override` |
| `TRAIT_KEY_MISMATCH` | `environment_default` | Condition trait key missing, but a similarly named trait key exists (e.g. `country` vs `country_code`) | Rename trait in app (`app_trait`) |
| `VALUE_MISMATCH` | `environment_default` | Trait key exists with compatible type, but value differs (e.g. case/whitespace) | Send expected value (`app_trait`) or update segment (`segment_condition`) |
| `TYPE_MISMATCH` | `environment_default` | Runtime trait type conflicts with operator/target (e.g. string `"100"` with `GREATER_THAN 20` or `MODULO`) | Send proper numeric/bool type (`app_trait`) |
| `RULE_LOGIC` | `environment_default` | `ALL` / `ANY` / `NONE` rule combinator rejected the identity (e.g. `NONE` rule matched exclusion condition) | Review segment rule or add `identity_override` |
| `PRIORITY_SHADOWED` | `segment_override` | Higher-priority (lower numeric priority) matching segment override shadows another matching override | Reorder priorities (`segment_priority`) |
| `SPLIT_BUCKET` | `split` | Segment uses `PERCENTAGE_SPLIT`; outcome delegated directly to `flagsmith evaluate` bucketing | — |
| `VARIANT_ALLOCATION` | `segment_override` / `environment_default` | Multivariate weights bucketed identity into a variant or `"control"` | — |
