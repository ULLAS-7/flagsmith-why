# Flagsmith Flag Evaluation Precedence

Flagsmith evaluates a feature flag for an identity in a single environment in strict top-to-bottom order:

1. **Identity Override** (highest precedence)
   - Explicit per-identity feature state (`enabled`, `value`) for `(environment, identity, feature)`.
   - Overrides all segment rules and environment defaults.
   - Note: an identity override sets a concrete state/value, not a multivariate weight distribution.

2. **Segment Overrides** (priority order)
   - Every project segment has a rule tree (`rules[]`). A segment matches iff it has at least one rule and **all** top-level rules evaluate to `true`.
   - Each rule has `type`:
     - `ALL`: every `condition` and nested `sub_rule` must be true.
     - `ANY`: at least one `condition` or nested `sub_rule` must be true.
     - `NONE`: zero `conditions` and zero nested `sub_rules` may be true.
   - If multiple matching segments override the same feature in an environment, **lowest numeric `priority` wins** (`0` beats `1`, `1` beats `2`).
   - Higher-priority segment overrides shadow lower-priority matches (`PRIORITY_SHADOWED`).

3. **Environment Default** (fallback)
   - Used when no identity override exists and no segment override matches.
   - If the feature is `enabled: false` at the default (and no override matched), the flag is off (`DISABLED_IN_ENV`).

4. **Multivariate Variants & Percentage Splits**
   - Applied to whichever winning context was selected above (segment override or environment default).
   - Variants are bucketed deterministically from `[feature.key, identity_key]` into `[0, 100)` in `priority` order (`VARIANT_ALLOCATION`).
   - Unallocated weight (`100 - sum(weights)`) falls back to `"control"` (the winning context's base `value`).
   - A `PERCENTAGE_SPLIT` segment condition hashes `[segment.key, identity_key]` against the threshold (`SPLIT_BUCKET`). Never re-implement bucketing locally—cross-check with `flagsmith evaluate`.
