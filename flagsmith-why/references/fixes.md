# Safe Fix Patterns & Rollbacks (`flagsmith-why`)

Every Flagsmith write is executed **only** by `scripts/apply_fix.py` after `scripts/plan_fix.py` generates an 8-character SHA-256 confirmation code, the human replies with that exact code, `FLAGSMITH_WHY_WRITABLE_ENVS` allows **every affected environment**, and (for any affected environment containing `prod`) `--env-confirm <exact_env_name>` matches each one.

Each plan carries a `scope` (`identity` | `environment` | `project`) and `affected_environments`. Before any write, `apply_fix.py` prints the blast radius.

All Flagsmith endpoints below were verified against local Flagsmith `2.295.2` Swagger (`/api/v1/swagger.json`) and Flagsmith CLI `v2.0.0`.

## 1. `app_trait` — Send or Rename Trait in the Application
- **Writes to Flagsmith:** `false` (no CLI mutation; advisory fix only).
- **Used for:** `TRAIT_MISSING`, `TRAIT_KEY_MISMATCH`, `VALUE_MISMATCH`, `TYPE_MISMATCH`.
- **Action:** Update the application's SDK call (`identify` / `getIdentityFlags`) to send the expected trait key, casing, or native type (e.g., integer instead of string).
- **Risk:** `low`. **Rollback:** Revert the application code change.

## 2. `identity_override` — Add or Remove an Identity Override
- **Scope:** `identity`. **Writes to Flagsmith:** `true`.
- **Used for:** `IDENTITY_OVERRIDE` (remove), or quick single-user override (`TRAIT_MISSING`, `VALUE_MISMATCH`, `PRIORITY_SHADOWED`, `DISABLED_IN_ENV`, `ENV_DEFAULT`, `RULE_LOGIC`).
- **CLI & Endpoint:**
  - Add/update: `flagsmith flag update <feature> --enable|--disable [--value <val>] --identifier <id> -e <env_key> --yes` (`POST`/`PATCH /api/v1/environments/{env_key}/identities/{identity_pk}/featurestates/`).
  - Remove: `flagsmith flag delete <feature> --identifier <id> -e <env_key> --yes` (`DELETE .../featurestates/{id}/`).
- **Risk:** `low` (affects only one identity in one environment).
- **Rollback:** Delete the newly added override, or restore the deleted override's prior state (`enabled`, `value`).

## 3. `segment_condition` — Change One Condition Value in a Segment
- **Scope:** `project`. **Writes to Flagsmith:** `true` (**project-wide** segment rule!).
- **Used for:** `VALUE_MISMATCH` when the segment rule's expected value should match the app's value.
- **Safety gate:** `plan_fix.py` scans every environment document and lists all environments referencing the segment in `affected_environments`. `apply_fix.py` refuses unless **all** affected environments are in `FLAGSMITH_WHY_WRITABLE_ENVS` (and `--env-confirm` covers every `prod`-like affected environment).
- **CLI & Endpoint:**
  - `flagsmith segment update <segment> --rules '<updated_rules_json>' --yes` (`PUT /api/v1/projects/{project_pk}/segments/{id}/`).
- **Risk:** `medium` (segments are project-scoped across environments; updates only the matched condition while preserving all other rules).
- **Rollback:** `flagsmith segment update <segment> --rules '<previous_rules_json>' --yes`.

## 4. `segment_priority` — Reorder Segment Override Priorities
- **Writes to Flagsmith:** `true`.
- **Used for:** `PRIORITY_SHADOWED` when a higher-priority segment override shadows a lower-priority matching segment.
- **CLI & Endpoint:**
  - `flagsmith flag reorder <feature> <seg_1> <seg_2> ... -e <env_key> --yes` (`PATCH /api/__future__/environments/{env_key}/features/{feature_id}/`).
- **Risk:** `medium` (affects all users matching both segments in that environment).
- **Rollback:** `flagsmith flag reorder <feature> <original_seg_order...> -e <env_key> --yes`.

## 5. `enable_env` — Enable Feature in Environment Default
- **Writes to Flagsmith:** `true`.
- **Used for:** `DISABLED_IN_ENV`, `ENVIRONMENT_MISMATCH`.
- **CLI & Endpoint:**
  - `flagsmith flag enable <feature> -e <env_key> --yes` (`PATCH /api/__future__/environments/{env_key}/features/{feature_id}/`).
- **Risk:** `medium` in non-prod, `high` in `prod` (enables default for all identities without overrides).
- **Rollback:** `flagsmith flag disable <feature> -e <env_key> --yes`.
