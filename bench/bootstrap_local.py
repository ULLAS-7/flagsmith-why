"""Bootstrap local self-hosted Flagsmith instance for M1 and benchmark runs.

Creates an initial admin user (if needed), logs in, ensures an organisation
and Master API key exist (written only to gitignored bench/.env.local),
creates project `skill-bench` with environments `dev` and `prod`, binds
`flagsmith.json`, and seeds the initial 3 vertical-slice scenarios.
"""

from __future__ import annotations

import json
import os
import pathlib
import subprocess
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
BASE = "http://localhost:8000"
EXE = str(ROOT / ".tools" / "bin" / "flagsmith.exe")


def http(method: str, path: str, body: dict | None = None, headers: dict | None = None):
    hdrs = {"Content-Type": "application/json"}
    if headers:
        hdrs.update(headers)
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            raw = r.read().decode()
            return r.status, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as e:
        raw = e.read().decode()
        return e.code, raw


def main() -> None:
    email = "bench-admin@flagsmith.local"
    pw = "LocalBenchPass!2026"

    st, res = http(
        "POST",
        "/api/v1/auth/users/",
        {
            "email": email,
            "password": pw,
            "re_password": pw,
            "first_name": "Bench",
            "last_name": "Admin",
        },
    )
    print("Register status:", st)

    st, login_res = http("POST", "/api/v1/auth/login/", {"email": email, "password": pw})
    if st != 200 or not isinstance(login_res, dict) or "key" not in login_res:
        raise RuntimeError(f"Login failed: status={st} body={login_res}")
    token = login_res["key"]
    auth = {"Authorization": f"Token {token}"}

    st, orgs = http("GET", "/api/v1/organisations/", headers=auth)
    results = orgs.get("results", orgs) if isinstance(orgs, dict) else orgs
    if results:
        org_id = results[0]["id"]
    else:
        st, org = http("POST", "/api/v1/organisations/", {"name": "Skill Bench Org"}, headers=auth)
        if st not in (200, 201):
            raise RuntimeError(f"Org create failed: {st} {org}")
        org_id = org["id"]
    print("Org ID:", org_id)

    env_local = ROOT / "bench" / ".env.local"
    api_key = None
    if env_local.exists():
        for line in env_local.read_text(encoding="utf-8").splitlines():
            if line.startswith("FLAGSMITH_API_KEY_localhost_8000="):
                api_key = line.split("=", 1)[1].strip()
    if not api_key:
        st, key_res = http(
            "POST",
            f"/api/v1/organisations/{org_id}/master-api-keys/",
            {"name": "bench-cli", "is_admin": True},
            headers=auth,
        )
        if st not in (200, 201) or "key" not in key_res:
            raise RuntimeError(f"Master API key create failed: {st} {key_res}")
        api_key = key_res["key"]
        env_local.write_text(
            f"FLAGSMITH_API_URL={BASE}\nFLAGSMITH_API_KEY_localhost_8000={api_key}\n",
            encoding="utf-8",
        )
        print("Saved local key to bench/.env.local (gitignored)")

    cli_env = os.environ.copy()
    cli_env["FLAGSMITH_API_URL"] = BASE
    cli_env["FLAGSMITH_API_KEY_localhost_8000"] = api_key
    cli_env["FLAGSMITH_NO_INPUT"] = "1"

    def cli(*args: str) -> str:
        r = subprocess.run([EXE, *args], capture_output=True, text=True, env=cli_env, cwd=str(ROOT))
        if r.returncode != 0:
            raise RuntimeError(f"CLI failed {args}: rc={r.returncode}\nstderr={r.stderr}\nstdout={r.stdout}")
        return r.stdout

    print("Auth status verified:", len(cli("auth", "status")) > 0)

    projs = json.loads(cli("project", "list", "--json"))
    proj = next((p for p in projs if p["name"] == "skill-bench"), None)
    if not proj:
        proj = json.loads(cli("project", "create", "skill-bench", "--organisation", str(org_id), "--json"))
    print("Project:", proj["id"], proj["name"])

    envs = json.loads(cli("environment", "list", "-p", "skill-bench", "--json"))
    env_names = {e["name"]: e for e in envs}
    if "dev" not in env_names:
        if "Development" in env_names:
            cli("environment", "update", "Development", "--name", "dev", "-p", "skill-bench", "--json")
        else:
            cli("environment", "create", "dev", "-p", "skill-bench", "--json")
    if "prod" not in env_names:
        if "Production" in env_names:
            cli("environment", "update", "Production", "--name", "prod", "-p", "skill-bench", "--json")
        else:
            cli("environment", "create", "prod", "-p", "skill-bench", "--json")

    envs = json.loads(cli("environment", "list", "-p", "skill-bench", "--json"))
    env_map = {e["name"]: e["api_key"] for e in envs}
    print("Environments:", sorted(env_map.keys()))

    cfg_path = ROOT / "flagsmith.json"
    if not cfg_path.exists():
        cli("init", "--api-url", BASE, "--project", "skill-bench", "--environment", env_map["dev"], "--no-input")
    print("flagsmith.json:\n" + cfg_path.read_text(encoding="utf-8"))

    # Seed first 3 scenarios cleanly if not already created
    features = {f["name"]: f for f in json.loads(cli("feature", "list", "--json"))}
    segments = {s["name"]: s for s in json.loads(cli("segment", "list", "--json"))}

    # 1. sso_login (VALUE_MISMATCH in prod: Enterprise vs enterprise)
    if "sso_login" not in features:
        cli("feature", "create", "sso_login", "--value", "disabled", "--description", "Enterprise SSO login", "--json")
    if "enterprise-users" not in segments:
        rules = json.dumps(
            {"type": "ALL", "conditions": [{"property": "plan", "operator": "EQUAL", "value": "Enterprise"}]}
        )
        cli("segment", "create", "enterprise-users", "--rules", rules, "--description", "Enterprise plan users", "--json")
    # Enable segment override in prod
    cli("flag", "update", "sso_login", "--enable", "--value", "enabled", "--segment", "enterprise-users", "-e", env_map["prod"], "--yes", "--json")
    # Persist acme-admin identity with plan=enterprise in prod
    cli("evaluate", "--identity", "acme-admin", "--trait", "plan=enterprise", "--persist", "-e", env_map["prod"], "--json")

    # 2. beta_dashboard (TRAIT_MISSING in dev: requires role=beta)
    if "beta_dashboard" not in features:
        cli("feature", "create", "beta_dashboard", "--value", "v1", "--description", "Beta dashboard rollout", "--json")
    if "beta-testers" not in segments:
        rules = json.dumps(
            {"type": "ALL", "conditions": [{"property": "role", "operator": "EQUAL", "value": "beta"}]}
        )
        cli("segment", "create", "beta-testers", "--rules", rules, "--description", "Beta role testers", "--json")
    cli("flag", "update", "beta_dashboard", "--enable", "--value", "v2", "--segment", "beta-testers", "-e", env_map["dev"], "--yes", "--json")
    cli("evaluate", "--identity", "dev-user-1", "--trait", "tier=free", "--persist", "-e", env_map["dev"], "--json")

    # 3. dark_mode (DISABLED_IN_ENV in dev: default off, no overrides)
    if "dark_mode" not in features:
        cli("feature", "create", "dark_mode", "--value", "off", "--description", "Dark UI theme", "--json")

    # Verify CLI outputs on the 3 seeded scenarios
    print("\n=== EVALUATE sso_login (acme-admin in prod) ===")
    print(cli("evaluate", "sso_login", "--identity", "acme-admin", "-e", env_map["prod"], "--json"))

    print("\n=== EVALUATE beta_dashboard (dev-user-1 in dev) ===")
    print(cli("evaluate", "beta_dashboard", "--identity", "dev-user-1", "-e", env_map["dev"], "--json"))

    print("\n=== EVALUATE dark_mode (dev-user-1 in dev) ===")
    print(cli("evaluate", "dark_mode", "--identity", "dev-user-1", "-e", env_map["dev"], "--json"))

    print("\n=== ENVIRONMENT DOCUMENT prod (structure check) ===")
    doc = json.loads(cli("environment", "document", "prod", "--json"))
    print("Top-level keys:", list(doc.keys()))
    print("Project keys:", list((doc.get("project") or {}).keys()))
    print("Num feature_states:", len(doc.get("feature_states", [])))
    print("Num segments:", len((doc.get("project") or {}).get("segments", [])))
    print("Num identity_overrides:", len(doc.get("identity_overrides", [])))
    # Print sanitized document sample (masking api_key)
    safe_doc = json.loads(json.dumps(doc))
    if "api_key" in safe_doc:
        safe_doc["api_key"] = "<REDACTED_CLIENT_KEY>"
    print(json.dumps(safe_doc, indent=2)[:4000])


if __name__ == "__main__":
    main()
