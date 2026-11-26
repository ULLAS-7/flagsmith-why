# Flagsmith Segment Condition Operators & Type Rules

Verified against `flagsmith-engine` (`flag_engine/segments/evaluator.py` and `utils/types.py`).

## Trait Lookup
- Standard trait keys read `identity.traits[property]`.
- JSONPath properties starting with `$.` evaluate RFC 9535 JSONPath against the evaluation context (`$.identity.identifier`, `$.environment.name`, etc.) if not found as a literal trait key.
- If a condition requires a trait that is `None` / absent:
  - `IS_NOT_SET` returns `true`.
  - `IS_SET` returns `false`.
  - All other trait operators (except empty-property `PERCENTAGE_SPLIT`) return `false` (`TRAIT_MISSING`, or `TRAIT_KEY_MISMATCH` if a similarly named trait key exists).

## Type Casting & `TYPE_MISMATCH`
Flagsmith stores condition target `value` as a string and casts it to the runtime type of the identity's trait value:
- `int` trait -> `int(condition_value)` (fails silently to `false` if non-integer string -> `TYPE_MISMATCH`).
- `float` trait -> `float(condition_value)` (fails silently to `false` -> `TYPE_MISMATCH`).
- `bool` trait -> `condition_value not in ("False", "false")` (comparing a `"true"` string trait against a `bool` or vice-versa causes type mismatch).
- `str` trait + `:semver` suffix on `condition_value` (e.g., `2.1.0:semver`) -> `semver.Version.parse(trait_value)` compared against stripped semver.
- `str` trait (default) -> string comparison (**case-sensitive** -> `VALUE_MISMATCH` if case/whitespace differs).

## Operators
| Operator | Semantics | Notes |
| --- | --- | --- |
| `EQUAL` | `trait == target` | Case-sensitive for strings |
| `NOT_EQUAL` | `trait != target` | Case-sensitive for strings |
| `GREATER_THAN` / `_INCLUSIVE` | `trait > target` / `>=` | Numeric or `:semver` |
| `LESS_THAN` / `_INCLUSIVE` | `trait < target` / `<=` | Numeric or `:semver` |
| `CONTAINS` | `target in trait` | Substring check on strings |
| `NOT_CONTAINS` | `isinstance(trait, str) and target not in trait` | Requires `str` trait |
| `REGEX` | `re.compile(target).match(str(trait))` | **Anchored at start (`re.match`)** |
| `IN` | `str(trait) in parsed_list` | JSON array `["a","b"]` or CSV `a,b`; `int` cast to `str` |
| `MODULO` | `trait % divisor == remainder` | Format `divisor|remainder`; requires `int`/`float` |
| `IS_SET` | `trait is not None` | Presence check |
| `IS_NOT_SET` | `trait is None` | Absence check |
| `PERCENTAGE_SPLIT` | Hashed bucketing `<= float(target)` | Uses `flagsmith evaluate` for outcome |

## JSONPath Properties (Context-Value Conditions)

Supported by `flag_engine` via `get_enriched_context()`:

| Property | Offline trace support | Notes |
|---|---|---|
| `$.identity.identifier` | ✅ Supported | Returns the identity's `identifier` string |
| `$.environment.name` | ✅ Supported | Returns the environment name from the doc |
| `$.identity.key` | ❌ Unsupported offline | Composite key = `{env_key}_{identifier}`; needs live env key → delegates to CLI |
| `$.flags.*` | ❌ Unsupported offline | Flag-dependency conditions require re-entrant evaluation → delegates to CLI |

## SemVer Rules (`:semver` suffix)

Engine uses `semver 3.1.0` (`semver.Version.parse()`):
- Pre-release ordering: `1.2.3-alpha < 1.2.3` (pre-release is lower than release).
- Build metadata is **ignored** in comparison: `1.2.3+b1 == 1.2.3+b2`.
- Leading zeros are invalid: `01.2.3` and `v1.2.3` parse as invalid → `TYPE_MISMATCH`.
- Offline trace implements the same pre-release ordering via `_compare_semver()`.
