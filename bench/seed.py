"""Deterministic seeder for all 16 benchmark & integration scenarios on local Flagsmith."""

from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys
import urllib.parse

ROOT = pathlib.Path(__file__).resolve().parent.parent
BASE = "http://localhost:8000"
EXE = str(ROOT / ".tools" / "bin" / "flagsmith.exe")


def load_local_env() -> dict[str, str]:
    env = os.environ.copy()
    env_file = ROOT / "bench" / ".env.local"
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.strip().startswith("#"):
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip()
    env["FLAGSMITH_NO_INPUT"] = "1"
    env.setdefault("FLAGSMITH_API_URL", BASE)
    return env


def main() -> None:
    env = load_local_env()

    def cli(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        r = subprocess.run([EXE, *args], capture_output=True, text=True, env=env, cwd=str(ROOT))
        if check and r.returncode != 0:
            raise RuntimeError(f"CLI failed {args}: rc={r.returncode}\nstderr={r.stderr}\nstdout={r.stdout}")
        return r

    envs = json.loads(cli("environment", "list", "-p", "skill-bench", "--json").stdout)
    env_map = {e["name"]: e["api_key"] for e in envs}
    dev_key = env_map["dev"]
    prod_key = env_map["prod"]

    features = {f["name"]: f for f in json.loads(cli("feature", "list", "--json").stdout)}
    segments = {s["name"]: s for s in json.loads(cli("segment", "list", "--json").stdout)}

    def ensure_feature(name: str, value: str, desc: str, *, enabled: bool = False) -> None:
        if name not in features:
            args = ["feature", "create", name, "--value", value, "--description", desc, "--json"]
            if enabled:
                args.append("--enabled")
            features[name] = json.loads(cli(*args).stdout)

    def ensure_segment(name: str, rules_obj: dict, desc: str) -> None:
        if name not in segments:
            has_null_prop = any(
                c.get("property") is None for c in (rules_obj.get("conditions") or [])
            )
            if has_null_prop:
                # Flagsmith CLI v2.0.0 marshals Property with `omitempty`, whereas
                # Flagsmith server 2.295.2 Condition.property has null=True, blank=False.
                proj_id = json.loads(cli("project", "list", "--json").stdout)[0]["id"]
                payload = {
                    "name": name,
                    "description": desc,
                    "project": proj_id,
                    "rules": [rules_obj],
                }
                p = subprocess.run(
                    [EXE, "api", f"api/v1/projects/{proj_id}/segments/", "-X", "POST", "--input", "-", "--no-input"],
                    input=json.dumps(payload),
                    capture_output=True,
                    text=True,
                    env=env,
                    cwd=str(ROOT),
                )
                if p.returncode != 0:
                    raise RuntimeError(p.stderr or p.stdout)
                segments[name] = json.loads(p.stdout)
            else:
                segments[name] = json.loads(
                    cli("segment", "create", name, "--rules", json.dumps(rules_obj), "--description", desc, "--json").stdout
                )

    def ensure_identity_with_traits(env_key: str, identifier: str, traits: list[tuple[str, str, str]]) -> None:
        # Persist identity first via CLI evaluate
        cli("evaluate", "--identity", identifier, "--persist", "-e", env_key, "--json")
        # Look up numeric identity ID
        enc = urllib.parse.quote(identifier, safe="")
        ident_res = json.loads(cli("api", f"api/v1/environments/{env_key}/identities/?identifier={enc}").stdout)
        ident_id = next(r["id"] for r in ident_res["results"] if r["identifier"] == identifier)
        existing_traits = json.loads(
            cli("api", f"api/v1/environments/{env_key}/identities/{ident_id}/traits/").stdout
        ).get("results", [])
        existing_by_key = {t["trait_key"]: t for t in existing_traits}
        for key, vtype, val in traits:
            body: dict[str, object] = {"trait_key": key, "value_type": vtype}
            if vtype == "int":
                body["integer_value"] = int(val)
                body["string_value"] = None
                body["boolean_value"] = None
            elif vtype == "bool":
                body["boolean_value"] = val.lower() == "true"
                body["string_value"] = None
                body["integer_value"] = None
            else:
                body["string_value"] = str(val)
                body["integer_value"] = None
                body["boolean_value"] = None

            if key in existing_by_key:
                tid = existing_by_key[key]["id"]
                p = subprocess.run(
                    [EXE, "api", f"api/v1/environments/{env_key}/identities/{ident_id}/traits/{tid}/", "-X", "PUT", "--input", "-", "--no-input"],
                    input=json.dumps(body),
                    capture_output=True,
                    text=True,
                    env=env,
                    cwd=str(ROOT),
                )
                if p.returncode != 0:
                    raise RuntimeError(p.stderr)
            else:
                p = subprocess.run(
                    [EXE, "api", f"api/v1/environments/{env_key}/identities/{ident_id}/traits/", "-X", "POST", "--input", "-", "--no-input"],
                    input=json.dumps(body),
                    capture_output=True,
                    text=True,
                    env=env,
                    cwd=str(ROOT),
                )
                if p.returncode != 0:
                    raise RuntimeError(p.stderr)

    # T01: TRAIT_MISSING
    ensure_feature("beta_dashboard", "v1", "Beta dashboard rollout")
    ensure_segment(
        "beta-testers",
        {"type": "ALL", "conditions": [{"property": "role", "operator": "EQUAL", "value": "beta"}]},
        "Beta role testers",
    )
    cli("flag", "update", "beta_dashboard", "--enable", "--value", "v2", "--segment", "beta-testers", "-e", dev_key, "--yes", "--json")
    ensure_identity_with_traits(dev_key, "dev-user-1", [("tier", "unicode", "free")])

    # T02 & T09: VALUE_MISMATCH & FLAG_NOT_FOUND
    ensure_feature("sso_login", "disabled", "Enterprise SSO login")
    ensure_segment(
        "enterprise-users",
        {"type": "ALL", "conditions": [{"property": "plan", "operator": "EQUAL", "value": "Enterprise"}]},
        "Enterprise plan users",
    )
    cli("flag", "update", "sso_login", "--enable", "--value", "enabled", "--segment", "enterprise-users", "-e", prod_key, "--yes", "--json")
    ensure_identity_with_traits(prod_key, "acme-admin", [("plan", "unicode", "enterprise")])

    # T03: TYPE_MISMATCH (string "100+" vs GREATER_THAN "20")
    ensure_feature("bulk_export", "disabled", "High volume bulk CSV export")
    ensure_segment(
        "high-volume",
        {"type": "ALL", "conditions": [{"property": "seats", "operator": "GREATER_THAN", "value": "20"}]},
        "Accounts with > 20 seats",
    )
    cli("flag", "update", "bulk_export", "--enable", "--value", "enabled", "--segment", "high-volume", "-e", dev_key, "--yes", "--json")
    ensure_identity_with_traits(dev_key, "csv-user", [("seats", "unicode", "100+")])

    # T04 & T15: PRIORITY_SHADOWED
    ensure_feature("checkout_v2", "v1", "New checkout flow")
    ensure_segment(
        "legacy-freeze",
        {"type": "ALL", "conditions": [{"property": "region", "operator": "EQUAL", "value": "us"}]},
        "US legacy freeze segment",
    )
    ensure_segment(
        "beta-optin",
        {"type": "ALL", "conditions": [{"property": "beta", "operator": "EQUAL", "value": "true"}]},
        "Beta opt-in users",
    )
    cli("flag", "update", "checkout_v2", "--disable", "--value", "v1", "--segment", "legacy-freeze", "-e", dev_key, "--yes", "--json")
    cli("flag", "update", "checkout_v2", "--enable", "--value", "v2", "--segment", "beta-optin", "-e", dev_key, "--yes", "--json")
    cli("flag", "reorder", "checkout_v2", "legacy-freeze", "beta-optin", "-e", dev_key, "--yes", "--json")
    ensure_identity_with_traits(dev_key, "us-beta-user", [("region", "unicode", "us"), ("beta", "bool", "true")])

    # T05: IDENTITY_OVERRIDE
    ensure_feature("vip_support", "standard", "VIP priority support tier")
    ensure_identity_with_traits(prod_key, "vip-alice", [])
    cli("flag", "update", "vip_support", "--enable", "--value", "priority", "--identifier", "vip-alice", "-e", prod_key, "--yes", "--json")

    # T06: SPLIT_BUCKET
    ensure_feature("ai_assistant", "off", "AI assistant 10% rollout")
    ensure_segment(
        "rollout-10",
        {"type": "ALL", "conditions": [{"property": None, "operator": "PERCENTAGE_SPLIT", "value": "10"}]},
        "10 percent rollout bucket",
    )
    cli("flag", "update", "ai_assistant", "--enable", "--value", "on", "--segment", "rollout-10", "-e", dev_key, "--yes", "--json")
    ensure_identity_with_traits(dev_key, "split-user-1", [])

    # T07 & T13: DISABLED_IN_ENV
    ensure_feature("dark_mode", "off", "Dark UI theme")
    cli("flag", "disable", "dark_mode", "-e", dev_key, "--yes", "--json")
    cli("flag", "disable", "dark_mode", "-e", prod_key, "--yes", "--json")

    # T08: RULE_LOGIC (NONE exclusion rule)
    ensure_feature("early_promo", "none", "Early access promo excluding blocked accounts")
    ensure_segment(
        "eligible-pro",
        {"type": "NONE", "conditions": [{"property": "blocked", "operator": "EQUAL", "value": "true"}]},
        "Exclude blocked accounts",
    )
    cli("flag", "update", "early_promo", "--enable", "--value", "promo20", "--segment", "eligible-pro", "-e", dev_key, "--yes", "--json")
    ensure_identity_with_traits(dev_key, "blocked-pro", [("blocked", "bool", "true")])

    # T10: VARIANT_ALLOCATION (multivariate feature)
    if "cta_button" not in features:
        cli("feature", "create", "cta_button", "--value", "control", "--enabled", "--description", "CTA button color experiment", "--json")
        cli("feature", "variant", "add", "cta_button", "--key", "green", "--value", "green", "--weight", "50", "--json")
        cli("feature", "variant", "add", "cta_button", "--key", "blue", "--value", "blue", "--weight", "50", "--json")
        features["cta_button"] = json.loads(cli("feature", "get", "cta_button", "--json").stdout)
    cli("flag", "enable", "cta_button", "-e", dev_key, "--yes", "--json")
    ensure_identity_with_traits(dev_key, "var-user-1", [])

    # T11: TRAIT_KEY_MISMATCH
    ensure_feature("eu_consent", "off", "EU GDPR consent banner")
    ensure_segment(
        "eu-region",
        {"type": "ALL", "conditions": [{"property": "country_code", "operator": "EQUAL", "value": "DE"}]},
        "EU country_code segment",
    )
    cli("flag", "update", "eu_consent", "--enable", "--value", "on", "--segment", "eu-region", "-e", dev_key, "--yes", "--json")
    ensure_identity_with_traits(dev_key, "de-user", [("country", "unicode", "DE")])

    # T12: ENVIRONMENT_MISMATCH (enabled in dev, disabled with 0 overrides in prod)
    ensure_feature("billing_portal", "off", "Self-serve billing portal")
    cli("flag", "enable", "billing_portal", "-e", dev_key, "--yes", "--json")
    cli("flag", "update", "billing_portal", "--value", "on", "-e", dev_key, "--yes", "--json")
    cli("flag", "disable", "billing_portal", "-e", prod_key, "--yes", "--json")
    ensure_identity_with_traits(dev_key, "acme-admin", [("plan", "unicode", "enterprise")])

    # Integration & fidelity scenarios (SemVer, Environment Name, Project-wide Shared Segment)
    ensure_feature("semver_gate", "off", "SemVer minimum app version gate")
    ensure_segment(
        "semver-min-app",
        {"type": "ALL", "conditions": [{"property": "app_ver", "operator": "GREATER_THAN_INCLUSIVE", "value": "2.1.0:semver"}]},
        "Requires app_ver >= 2.1.0:semver",
    )
    cli("flag", "update", "semver_gate", "--enable", "--value", "on", "--segment", "semver-min-app", "-e", dev_key, "--yes", "--json")
    ensure_identity_with_traits(dev_key, "semver-alpha", [("app_ver", "unicode", "2.1.0-alpha")])
    ensure_identity_with_traits(dev_key, "semver-ok", [("app_ver", "unicode", "2.1.0")])

    ensure_feature("env_banner", "off", "Environment-name targeted banner")
    ensure_segment(
        "env-dev-only",
        {"type": "ALL", "conditions": [{"property": "$.environment.name", "operator": "EQUAL", "value": "dev"}]},
        "Matches only environment name == dev",
    )
    cli("flag", "update", "env_banner", "--enable", "--value", "dev-banner", "--segment", "env-dev-only", "-e", dev_key, "--yes", "--json")
    cli("flag", "update", "env_banner", "--enable", "--value", "prod-banner", "--segment", "env-dev-only", "-e", prod_key, "--yes", "--json")

    ensure_feature("shared_gate", "off", "Feature with project-shared segment in dev and prod")
    ensure_segment(
        "shared-canary",
        {"type": "ALL", "conditions": [{"property": "plan", "operator": "EQUAL", "value": "Canary"}]},
        "Shared canary segment referenced across dev and prod",
    )
    cli("flag", "update", "shared_gate", "--enable", "--value", "on", "--segment", "shared-canary", "-e", dev_key, "--yes", "--json")
    cli("flag", "update", "shared_gate", "--enable", "--value", "on", "--segment", "shared-canary", "-e", prod_key, "--yes", "--json")
    ensure_identity_with_traits(dev_key, "canary-user", [("plan", "unicode", "canary")])

    # Save sanitized CLI v2.0.0 fixtures for unit tests
    fixtures_dir = ROOT / "tests" / "unit" / "fixtures"
    fixtures_dir.mkdir(parents=True, exist_ok=True)
    for env_name in ("dev", "prod"):
        doc = json.loads(cli("environment", "document", env_name, "--json").stdout)
        doc["api_key"] = f"<REDACTED_{env_name.upper()}_KEY>"
        (fixtures_dir / f"env_{env_name}_cli_v2.0.0.json").write_text(json.dumps(doc, indent=2), encoding="utf-8")

    print("Seeded all benchmark & fidelity scenarios cleanly and saved sanitized unit-test fixtures.")


if __name__ == "__main__":
    main()
