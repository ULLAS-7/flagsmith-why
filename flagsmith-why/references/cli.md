# Flagsmith CLI v2 Reference (`flagsmith-why`)

Verified against `flagsmith version v2.0.0`. All reads/writes go through `scripts/fs.py` with `--json`, optional `--jq`, and a 20s subprocess timeout.

## Authentication & Context
- Config file: `flagsmith.json` (`project`, `environment`, optional `apiUrl` without `/api/v1`).
- Env vars: `FLAGSMITH_API_KEY` (Admin API), `FLAGSMITH_ENVIRONMENT_KEY` (SDK key), `FLAGSMITH_API_URL` (self-hosted base URL, e.g. `http://localhost:8000`), `FLAGSMITH_NO_INPUT=1`.
- Never pass or print API keys on command lines or stdout/stderr.

## Read Commands Used
- `flagsmith evaluate [feature] --identity <id> [--trait k=v ...] [-e <env_key>] --json`
  - Evaluates transiently via the SDK API without persisting traits.
- `flagsmith environment list --json`
  - Lists project environments (`name`, `api_key`, `description`).
- `flagsmith environment document [environment] --json [--jq <expr>]`
  - Fetches the local-evaluation environment document (`features`, `segments`, `feature_states`, `identity_overrides`).
- `flagsmith flag list [--feature <name> [--identities]] --json`
  - Inspects feature states, segment override priority order, or identity overrides.
- `flagsmith flag get <feature> [--segment <id> | --identifier <id>] --json`
  - Reads exact current state before planning/applying fixes.
- `flagsmith feature get <feature> --json`
  - Reads feature metadata and multivariate variants.
- `flagsmith api <path> [--jq <expr>]`
  - Calls Admin API endpoints (e.g. `api/v1/environments/<env_key>/identities/?identifier=<id>` or `api/v1/projects/<pid>/segments/<sid>/`) with CLI credentials.

## Write Commands Used (via `scripts/apply_fix.py` ONLY)
- `flagsmith flag enable <feature> -e <env_key> --yes`
- `flagsmith flag update <feature> --enable|--disable --value <v> [--segment <id> | -i <id>] -e <env_key> --yes`
- `flagsmith flag delete <feature> -i <id> -e <env_key> --yes`
- `flagsmith flag reorder <feature> <seg1> <seg2> ... -e <env_key> --yes`
- `flagsmith segment update <segment> --rules <json> --yes`
