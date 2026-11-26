"""Live integration tests against the seeded local Flagsmith Docker stack."""

from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "flagsmith-why" / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import fs  # noqa: E402


def _load_env() -> dict[str, str]:
    env = os.environ.copy()
    env_file = ROOT / "bench" / ".env.local"
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.strip().startswith("#"):
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip()
    env["FLAGSMITH_NO_INPUT"] = "1"
    return env


class TestLiveFlagsmithStack(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.env = _load_env()

    def _run_script(self, script: str, args: list[str], extra_env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        env = dict(self.env)
        if extra_env:
            env.update(extra_env)
        return subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / script), *args],
            cwd=str(ROOT),
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )

    def test_all_12_explain_and_compare_scenarios(self) -> None:
        cases = [
            ("dev", "beta_dashboard", "dev-user-1", [], "TRAIT_MISSING"),
            ("prod", "sso_login", "acme-admin", [], "VALUE_MISMATCH"),
            ("dev", "bulk_export", "csv-user", [], "TYPE_MISMATCH"),
            ("dev", "checkout_v2", "us-beta-user", [], "PRIORITY_SHADOWED"),
            ("prod", "vip_support", "vip-alice", [], "IDENTITY_OVERRIDE"),
            ("dev", "ai_assistant", "split-user-1", [], "SPLIT_BUCKET"),
            ("dev", "dark_mode", "dev-user-1", [], "DISABLED_IN_ENV"),
            ("dev", "early_promo", "blocked-pro", [], "RULE_LOGIC"),
            ("prod", "sso_logn", "acme-admin", [], "FLAG_NOT_FOUND"),
            ("dev", "cta_button", "var-user-1", [], "VARIANT_ALLOCATION"),
            ("eu_consent", "dev", "de-user", [], "TRAIT_KEY_MISMATCH") if False else
            ("dev", "eu_consent", "de-user", [], "TRAIT_KEY_MISMATCH"),
            ("prod", "billing_portal", "acme-admin", [], "ENVIRONMENT_MISMATCH"),
            ("dev", "billing_portal", "acme-admin", [], "ENV_DEFAULT"),
            ("dev", "semver_gate", "semver-alpha", [], "VALUE_MISMATCH"),
            ("dev", "semver_gate", "semver-ok", [], "SEGMENT_MATCHED"),
            ("dev", "env_banner", "dev-user-1", [], "SEGMENT_MATCHED"),
            ("prod", "env_banner", "acme-admin", [], "VALUE_MISMATCH"),
        ]
        for env_name, feature, ident, traits, expected_code in cases:
            with self.subTest(feature=feature, env=env_name, ident=ident, expected=expected_code):
                args = ["--env", env_name, "--feature", feature, "--identity", ident]
                for t in traits:
                    args.extend(["--trait", t])
                r = self._run_script("why.py", args)
                self.assertEqual(r.returncode, 0, msg=f"stderr={r.stderr}\nstdout={r.stdout}")
                data = json.loads(r.stdout)
                self.assertEqual(data["root_cause"], expected_code, msg=json.dumps(data, indent=2))
                self.assertTrue(data["cross_check"]["agrees"], msg=f"cross_check disagreed for {feature}: {data}")
                if data["cross_check"].get("decider_agrees") is not None:
                    self.assertTrue(data["cross_check"]["decider_agrees"], msg=f"decider_agrees False for {feature}: {data}")

    def test_compare_identity_and_env(self) -> None:
        r1 = self._run_script(
            "why.py",
            [
                "--env", "prod",
                "--feature", "sso_login",
                "--identity", "acme-admin",
                "--compare-identity", "acme-ent",
                "--compare-trait", "plan=Enterprise",
            ],
        )
        self.assertEqual(r1.returncode, 0, r1.stderr)
        d1 = json.loads(r1.stdout)
        self.assertEqual(d1["comparison"]["first_divergence"]["step"], "segment_override")
        self.assertEqual(d1["comparison"]["first_divergence"]["segment"], "enterprise-users")

        r2 = self._run_script(
            "why.py",
            ["--env", "prod", "--feature", "billing_portal", "--identity", "acme-admin", "--compare-env", "dev"],
        )
        self.assertEqual(r2.returncode, 0, r2.stderr)
        d2 = json.loads(r2.stdout)
        self.assertFalse(d2["comparison"]["left"]["result"]["enabled"])
        self.assertTrue(d2["comparison"]["right"]["result"]["enabled"])
        self.assertEqual(d2["comparison"]["right"]["root_cause"], "ENV_DEFAULT")

        # Reverse direction: dev -> prod (must never mislabel enabled dev side as DISABLED_IN_ENV)
        r3 = self._run_script(
            "why.py",
            ["--env", "dev", "--feature", "billing_portal", "--identity", "acme-admin", "--compare-env", "prod"],
        )
        self.assertEqual(r3.returncode, 0, r3.stderr)
        d3 = json.loads(r3.stdout)
        self.assertEqual(d3["comparison"]["left"]["root_cause"], "ENV_DEFAULT")
        self.assertEqual(d3["root_cause"], "ENVIRONMENT_MISMATCH")

    def test_full_fix_cycle_on_dev_and_refusals(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tdir = pathlib.Path(tmp)
            why_path = tdir / "why.json"
            plan_path = tdir / "plan.json"
            rb_path = tdir / "rollback.json"

            # 1. Explain dark_mode in dev
            rw = self._run_script(
                "why.py",
                ["--env", "dev", "--feature", "dark_mode", "--identity", "dev-user-1", "--out", str(why_path)],
            )
            self.assertEqual(rw.returncode, 0, rw.stderr)

            # 2. Plan F1 (enable_env on dev)
            rp = self._run_script(
                "plan_fix.py",
                ["--from", str(why_path), "--option", "F1", "--out", str(plan_path)],
            )
            self.assertEqual(rp.returncode, 0, rp.stderr)
            plan = json.loads(plan_path.read_text(encoding="utf-8"))
            code = plan["code"]

            # 3. Refusal: wrong code
            r_bad_code = self._run_script(
                "apply_fix.py",
                ["--plan", str(plan_path), "--confirm", "00000000"],
                extra_env={"FLAGSMITH_WHY_WRITABLE_ENVS": "dev"},
            )
            self.assertNotEqual(r_bad_code.returncode, 0)

            # 4. Refusal: empty allowlist
            r_empty = self._run_script(
                "apply_fix.py",
                ["--plan", str(plan_path), "--confirm", code],
                extra_env={"FLAGSMITH_WHY_WRITABLE_ENVS": ""},
            )
            self.assertNotEqual(r_empty.returncode, 0)

            # 5. Apply on dev with valid code
            r_ok = self._run_script(
                "apply_fix.py",
                ["--plan", str(plan_path), "--confirm", code, "--rollback-out", str(rb_path)],
                extra_env={"FLAGSMITH_WHY_WRITABLE_ENVS": "dev"},
            )
            self.assertEqual(r_ok.returncode, 0, r_ok.stderr)
            apply_out = json.loads(r_ok.stdout)
            self.assertEqual(apply_out["verification"], "PASS")
            self.assertTrue(apply_out["result"]["enabled"])

            # 6. Rollback restores prior disabled state
            rb = json.loads(rb_path.read_text(encoding="utf-8"))
            exe = fs.find_cli()
            for op in rb["rollback_operations"]:
                rr = subprocess.run([exe, *op["cli_args"]], env=self.env, cwd=str(ROOT), capture_output=True, text=True)
                self.assertEqual(rr.returncode, 0, rr.stderr)

            rw_after = self._run_script(
                "why.py",
                ["--env", "dev", "--feature", "dark_mode", "--identity", "dev-user-1"],
            )
            self.assertEqual(rw_after.returncode, 0)
            self.assertFalse(json.loads(rw_after.stdout)["result"]["enabled"])

    def test_prod_refused_without_allowlist_and_env_confirm(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tdir = pathlib.Path(tmp)
            why_path = tdir / "why.json"
            plan_path = tdir / "plan.json"
            self._run_script(
                "why.py",
                ["--env", "prod", "--feature", "sso_login", "--identity", "acme-admin", "--out", str(why_path)],
            )
            self._run_script(
                "plan_fix.py",
                ["--from", str(why_path), "--option", "F3", "--out", str(plan_path)],
            )
            plan = json.loads(plan_path.read_text(encoding="utf-8"))
            # Refused without allowlist
            r1 = self._run_script(
                "apply_fix.py",
                ["--plan", str(plan_path), "--confirm", plan["code"]],
                extra_env={"FLAGSMITH_WHY_WRITABLE_ENVS": "dev"},
            )
            self.assertNotEqual(r1.returncode, 0)
            # Refused even with allowlist if --env-confirm missing
            r2 = self._run_script(
                "apply_fix.py",
                ["--plan", str(plan_path), "--confirm", plan["code"]],
                extra_env={"FLAGSMITH_WHY_WRITABLE_ENVS": "dev,prod"},
            )
            self.assertNotEqual(r2.returncode, 0)

    def test_project_segment_refused_in_dev_when_used_in_prod(self) -> None:
        """Dev-only allowlist refuses a project-scoped segment fix affecting prod; state hashes stay unchanged."""
        import hashlib

        def _env_hashes() -> dict[str, str]:
            out = {}
            exe = fs.find_cli()
            for ename in ("dev", "prod"):
                raw = subprocess.check_output(
                    [exe, "environment", "document", ename, "--json", "--no-input"],
                    env=self.env,
                    cwd=str(ROOT),
                    text=True,
                )
                doc = json.loads(raw)
                # Strip volatile identity_uuid if present
                for ov in doc.get("identity_overrides") or []:
                    ov.pop("identity_uuid", None)
                out[ename] = hashlib.sha256(json.dumps(doc, sort_keys=True).encode("utf-8")).hexdigest()
            return out

        before_hashes = _env_hashes()
        with tempfile.TemporaryDirectory() as tmp:
            tdir = pathlib.Path(tmp)
            why_path = tdir / "why_shared.json"
            plan_path = tdir / "plan_shared.json"
            rw = self._run_script(
                "why.py",
                ["--env", "dev", "--feature", "shared_gate", "--identity", "canary-user", "--out", str(why_path)],
            )
            self.assertEqual(rw.returncode, 0, rw.stderr)
            rp = self._run_script(
                "plan_fix.py",
                ["--from", str(why_path), "--option", "F2", "--out", str(plan_path)],
            )
            self.assertEqual(rp.returncode, 0, rp.stderr)
            plan = json.loads(plan_path.read_text(encoding="utf-8"))
            self.assertEqual(plan["scope"], "project")
            self.assertIn("prod", plan["affected_environments"])
            r_refused = self._run_script(
                "apply_fix.py",
                ["--plan", str(plan_path), "--confirm", plan["code"]],
                extra_env={"FLAGSMITH_WHY_WRITABLE_ENVS": "dev"},
            )
            self.assertNotEqual(r_refused.returncode, 0)
            self.assertIn("prod", r_refused.stderr.lower())

        after_hashes = _env_hashes()
        self.assertEqual(before_hashes, after_hashes)


if __name__ == "__main__":
    unittest.main()
