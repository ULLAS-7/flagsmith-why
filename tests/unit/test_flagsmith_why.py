"""Offline unit tests for flagsmith-why (no network or live Flagsmith required)."""

from __future__ import annotations

import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[2]
SKILL_DIR = ROOT / "flagsmith-why"
SCRIPTS_DIR = SKILL_DIR / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import apply_fix  # noqa: E402
import fs  # noqa: E402
import plan_fix  # noqa: E402
import trace  # noqa: E402
import why  # noqa: E402


def _make_doc(
    *,
    env_name: str = "dev",
    features: list[dict] | None = None,
    segments: list[dict] | None = None,
    identity_overrides: list[dict] | None = None,
) -> dict:
    return {
        "id": 1,
        "name": env_name,
        "api_key": "testEnvKey123",
        "feature_states": features or [],
        "identity_overrides": identity_overrides or [],
        "project": {
            "id": 1,
            "name": "skill-bench",
            "segments": segments or [],
        },
    }


def _fs_entry(name: str, *, enabled: bool = False, value: object = None, ftype: str = "STANDARD", mv: list | None = None, priority: int | None = None) -> dict:
    d: dict = {
        "django_id": 1,
        "enabled": enabled,
        "feature": {"id": 1, "name": name, "type": ftype},
        "feature_segment": {"priority": priority} if priority is not None else None,
        "feature_state_value": value,
        "multivariate_feature_state_values": mv or [],
    }
    return d


class TestFrontmatterAndSpec(unittest.TestCase):
    def test_skill_md_frontmatter_and_length(self) -> None:
        text = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
        lines = text.splitlines()
        self.assertLessEqual(len(lines), 200)
        self.assertTrue(text.startswith("---\n"))
        _, fm, _body = text.split("---", 2)
        self.assertRegex(fm, r"(?m)^name:\s*flagsmith-why\s*$")
        m_desc = re.search(r"(?m)^description:\s*(.+)$", fm)
        self.assertIsNotNone(m_desc)
        assert m_desc is not None
        self.assertLessEqual(len(m_desc.group(1).strip()), 1024)
        m_comp = re.search(r"(?m)^compatibility:\s*(.+)$", fm)
        self.assertIsNotNone(m_comp)
        assert m_comp is not None
        self.assertLessEqual(len(m_comp.group(1).strip()), 500)
        self.assertTrue((SKILL_DIR / "LICENSE").is_file())


class TestFsWrapper(unittest.TestCase):
    def test_redact_masks_secrets(self) -> None:
        fake_ser = "ser." + "abcdef123456"
        with mock.patch.dict(os.environ, {"FLAGSMITH_API_KEY_localhost_8000": "super_secret_token_999"}):
            raw = f"Failed calling with {fake_ser} and super_secret_token_999 Authorization: Api-Key xyz123456"
            cleaned = fs.redact(raw)
            self.assertNotIn("super_secret_token_999", cleaned)
            self.assertNotIn(fake_ser, cleaned)
            self.assertNotIn("xyz123456", cleaned)
            self.assertIn("<REDACTED>", cleaned)

    def test_scoped_env_name_and_build_env(self) -> None:
        self.assertEqual(
            fs.scoped_env_name("FLAGSMITH_API_KEY", "http://localhost:8000"),
            "FLAGSMITH_API_KEY_localhost_8000",
        )
        with mock.patch.dict(os.environ, {"FLAGSMITH_API_KEY": "my_local_key"}, clear=False):
            env = fs.build_env("http://localhost:8000")
            self.assertEqual(env.get("FLAGSMITH_API_KEY_localhost_8000"), "my_local_key")
            self.assertEqual(env.get("FLAGSMITH_NO_INPUT"), "1")

    def test_run_cli_constructs_json_jq_and_handles_errors(self) -> None:
        fake_ok = subprocess.CompletedProcess(args=[], returncode=0, stdout='{"ok": true}', stderr="")
        with mock.patch.object(fs, "find_cli", return_value="flagsmith"), mock.patch(
            "subprocess.run", return_value=fake_ok
        ) as m_run:
            out = fs.run_cli(["feature", "list"], jq="[.[] | {name}]")
            self.assertEqual(out, {"ok": True})
            called_cmd = m_run.call_args.args[0]
            self.assertIn("--jq", called_cmd)
            self.assertIn("--no-input", called_cmd)
            self.assertEqual(m_run.call_args.kwargs["timeout"], 20)

        with mock.patch.object(fs, "find_cli", return_value="flagsmith"), mock.patch(
            "subprocess.run", side_effect=subprocess.TimeoutExpired(cmd="flagsmith", timeout=20)
        ):
            with self.assertRaises(fs.ApiUnreachableError) as ctx:
                fs.run_cli(["flag", "list"], api_url="http://localhost:8000")
            self.assertEqual(ctx.exception.exit_code, 3)

        fake_auth = subprocess.CompletedProcess(args=[], returncode=1, stdout="", stderr="Error: not logged in")
        with mock.patch.object(fs, "find_cli", return_value="flagsmith"), mock.patch(
            "subprocess.run", return_value=fake_auth
        ):
            with self.assertRaises(fs.AuthError) as ctx:
                fs.run_cli(["flag", "list"])
            self.assertEqual(ctx.exception.exit_code, 2)


class TestTraceAll13Codes(unittest.TestCase):
    def test_flag_not_found(self) -> None:
        doc = _make_doc(features=[_fs_entry("sso_login", enabled=False)])
        res = trace.trace_flag(doc, "sso_logn", "u1", {})
        self.assertEqual(res["root_cause"], "FLAG_NOT_FOUND")
        self.assertIn("sso_login", " ".join(res["evidence"]))

    def test_environment_mismatch_via_sibling(self) -> None:
        doc = _make_doc(env_name="prod", features=[_fs_entry("new_checkout", enabled=False, value="off")])
        res = trace.trace_flag(
            doc,
            "new_checkout",
            "u1",
            {},
            other_env_active=[{"environment": "dev", "enabled": True, "value": "on"}],
        )
        self.assertEqual(res["root_cause"], "ENVIRONMENT_MISMATCH")

    def test_disabled_in_env(self) -> None:
        doc = _make_doc(features=[_fs_entry("dark_mode", enabled=False, value="off")])
        res = trace.trace_flag(doc, "dark_mode", "u1", {})
        self.assertEqual(res["root_cause"], "DISABLED_IN_ENV")
        self.assertEqual(res["result"]["decided_by"], "environment_default")

    def test_identity_override(self) -> None:
        doc = _make_doc(
            features=[_fs_entry("vip_banner", enabled=False, value="off")],
            identity_overrides=[
                {"identifier": "alice", "feature_states": [_fs_entry("vip_banner", enabled=True, value="vip")]}
            ],
        )
        res = trace.trace_flag(doc, "vip_banner", "alice", {})
        self.assertEqual(res["root_cause"], "IDENTITY_OVERRIDE")
        self.assertTrue(res["result"]["enabled"])
        self.assertEqual(res["result"]["decided_by"], "identity_override")

    def test_segment_matched(self) -> None:
        doc = _make_doc(
            features=[_fs_entry("pro_ui", enabled=False, value="basic")],
            segments=[
                {
                    "id": 1,
                    "name": "pro-plan",
                    "rules": [{"type": "ALL", "conditions": [{"property_": "plan", "operator": "EQUAL", "value": "pro"}], "rules": []}],
                    "feature_states": [_fs_entry("pro_ui", enabled=True, value="pro", priority=0)],
                }
            ],
        )
        res = trace.trace_flag(doc, "pro_ui", "u1", {"plan": "pro"})
        self.assertEqual(res["root_cause"], "SEGMENT_MATCHED")
        self.assertTrue(res["result"]["enabled"])

    def test_trait_missing(self) -> None:
        doc = _make_doc(
            features=[_fs_entry("beta", enabled=False)],
            segments=[
                {
                    "id": 1,
                    "name": "beta-seg",
                    "rules": [{"type": "ALL", "conditions": [{"property_": "role", "operator": "EQUAL", "value": "beta"}], "rules": []}],
                    "feature_states": [_fs_entry("beta", enabled=True, priority=0)],
                }
            ],
        )
        res = trace.trace_flag(doc, "beta", "u1", {"tier": "free"})
        self.assertEqual(res["root_cause"], "TRAIT_MISSING")

    def test_trait_key_mismatch(self) -> None:
        doc = _make_doc(
            features=[_fs_entry("eu_banner", enabled=False)],
            segments=[
                {
                    "id": 1,
                    "name": "eu-users",
                    "rules": [{"type": "ALL", "conditions": [{"property_": "country_code", "operator": "EQUAL", "value": "DE"}], "rules": []}],
                    "feature_states": [_fs_entry("eu_banner", enabled=True, priority=0)],
                }
            ],
        )
        res = trace.trace_flag(doc, "eu_banner", "u1", {"country": "DE"})
        self.assertEqual(res["root_cause"], "TRAIT_KEY_MISMATCH")

    def test_value_mismatch_case(self) -> None:
        doc = _make_doc(
            features=[_fs_entry("sso_login", enabled=False, value="disabled")],
            segments=[
                {
                    "id": 1,
                    "name": "enterprise-users",
                    "rules": [{"type": "ALL", "conditions": [{"property_": "plan", "operator": "EQUAL", "value": "Enterprise"}], "rules": []}],
                    "feature_states": [_fs_entry("sso_login", enabled=True, value="enabled", priority=0)],
                }
            ],
        )
        res = trace.trace_flag(doc, "sso_login", "acme-admin", {"plan": "enterprise"})
        self.assertEqual(res["root_cause"], "VALUE_MISMATCH")
        self.assertIn("Case mismatch", " ".join(res["evidence"]))

    def test_type_mismatch(self) -> None:
        doc = _make_doc(
            features=[_fs_entry("high_limit", enabled=False)],
            segments=[
                {
                    "id": 1,
                    "name": "power-seats",
                    "rules": [{"type": "ALL", "conditions": [{"property_": "seats", "operator": "GREATER_THAN", "value": "20"}], "rules": []}],
                    "feature_states": [_fs_entry("high_limit", enabled=True, priority=0)],
                }
            ],
        )
        res = trace.trace_flag(doc, "high_limit", "u1", {"seats": "100+"})
        self.assertEqual(res["root_cause"], "TYPE_MISMATCH")

    def test_rule_logic_none(self) -> None:
        doc = _make_doc(
            features=[_fs_entry("promo", enabled=False)],
            segments=[
                {
                    "id": 1,
                    "name": "not-blocked",
                    "rules": [{"type": "NONE", "conditions": [{"property_": "blocked", "operator": "EQUAL", "value": "true"}], "rules": []}],
                    "feature_states": [_fs_entry("promo", enabled=True, priority=0)],
                }
            ],
        )
        res = trace.trace_flag(doc, "promo", "u1", {"blocked": True})
        self.assertEqual(res["root_cause"], "RULE_LOGIC")

    def test_priority_shadowed(self) -> None:
        doc = _make_doc(
            features=[_fs_entry("checkout_ui", enabled=False, value="old")],
            segments=[
                {
                    "id": 1,
                    "name": "legacy-freeze",
                    "rules": [{"type": "ALL", "conditions": [{"property_": "region", "operator": "EQUAL", "value": "us"}], "rules": []}],
                    "feature_states": [_fs_entry("checkout_ui", enabled=False, value="old", priority=0)],
                },
                {
                    "id": 2,
                    "name": "beta-optin",
                    "rules": [{"type": "ALL", "conditions": [{"property_": "beta", "operator": "EQUAL", "value": "true"}], "rules": []}],
                    "feature_states": [_fs_entry("checkout_ui", enabled=True, value="new", priority=1)],
                },
            ],
        )
        res = trace.trace_flag(doc, "checkout_ui", "u1", {"region": "us", "beta": True})
        self.assertEqual(res["root_cause"], "PRIORITY_SHADOWED")
        self.assertFalse(res["result"]["enabled"])

    def test_split_bucket(self) -> None:
        doc = _make_doc(
            features=[_fs_entry("gradual_rollout", enabled=False, value="off")],
            segments=[
                {
                    "id": 1,
                    "name": "half-rollout",
                    "rules": [{"type": "ALL", "conditions": [{"property_": "", "operator": "PERCENTAGE_SPLIT", "value": "50"}], "rules": []}],
                    "feature_states": [_fs_entry("gradual_rollout", enabled=True, value="on", priority=0)],
                }
            ],
        )
        res = trace.trace_flag(
            doc,
            "gradual_rollout",
            "u1",
            {},
            cli_eval={"name": "gradual_rollout", "enabled": False, "value": "off", "reason": "DEFAULT"},
        )
        self.assertEqual(res["root_cause"], "SPLIT_BUCKET")
        self.assertEqual(res["result"]["decided_by"], "split")

    def test_variant_allocation_and_crosscheck_mismatch(self) -> None:
        doc = _make_doc(
            features=[
                _fs_entry(
                    "hero_cta",
                    enabled=True,
                    value="control_text",
                    ftype="MULTIVARIATE",
                    mv=[{"id": 1, "percentage_allocation": 50.0, "multivariate_feature_option": {"id": 1, "value": "green"}}],
                )
            ]
        )
        res = trace.trace_flag(
            doc,
            "hero_cta",
            "u1",
            {},
            cli_eval={"name": "hero_cta", "enabled": True, "value": "green", "variant": "green", "reason": "SPLIT; weight=50"},
        )
        self.assertEqual(res["root_cause"], "VARIANT_ALLOCATION")
        self.assertEqual(res["result"]["variant"], "green")

        # Non-variant Mode B disagreement lowers confidence to low
        doc2 = _make_doc(features=[_fs_entry("dark_mode", enabled=False, value="off")])
        res2 = trace.trace_flag(
            doc2,
            "dark_mode",
            "u1",
            {},
            cli_eval={"name": "dark_mode", "enabled": True, "value": "on", "reason": "DEFAULT"},
        )
        self.assertEqual(res2["confidence"], "low")
        self.assertFalse(res2["cross_check"]["agrees"])

    def test_operators_semver_regex_in_modulo(self) -> None:
        doc = _make_doc(
            features=[_fs_entry("op_flag", enabled=False)],
            segments=[
                {
                    "id": 1,
                    "name": "op-seg",
                    "rules": [
                        {
                            "type": "ALL",
                            "conditions": [
                                {"property_": "app_ver", "operator": "GREATER_THAN_INCLUSIVE", "value": "2.1.0:semver"},
                                {"property_": "email", "operator": "REGEX", "value": r"admin@.*"},
                                {"property_": "tier", "operator": "IN", "value": '["gold","platinum"]'},
                                {"property_": "bucket", "operator": "MODULO", "value": "2|0"},
                            ],
                            "rules": [],
                        }
                    ],
                    "feature_states": [_fs_entry("op_flag", enabled=True, priority=0)],
                }
            ],
        )
        res = trace.trace_flag(
            doc,
            "op_flag",
            "u1",
            {"app_ver": "2.2.0", "email": "admin@acme.com", "tier": "gold", "bucket": 4},
        )
        self.assertEqual(res["root_cause"], "SEGMENT_MATCHED")


class TestCardAndCompare(unittest.TestCase):
    def test_card_max_15_lines_and_compare_divergence(self) -> None:
        doc = _make_doc(
            features=[_fs_entry("sso_login", enabled=False, value="disabled")],
            segments=[
                {
                    "id": 1,
                    "name": "enterprise-users",
                    "rules": [{"type": "ALL", "conditions": [{"property_": "plan", "operator": "EQUAL", "value": "Enterprise"}], "rules": []}],
                    "feature_states": [_fs_entry("sso_login", enabled=True, value="enabled", priority=0)],
                }
            ],
        )
        left = trace.trace_flag(doc, "sso_login", "u1", {"plan": "enterprise"})
        right = trace.trace_flag(doc, "sso_login", "u2", {"plan": "Enterprise"})
        card = why.format_card(left)
        self.assertLessEqual(len(card.splitlines()), 15)
        self.assertIn("not matched", card)
        self.assertIn("writes", card)
        div = why._first_divergence(left, right)
        self.assertEqual(div["step"], "segment_override")
        self.assertEqual(div["segment"], "enterprise-users")
        self.assertFalse(div["left_matched"])
        self.assertTrue(div["right_matched"])


class TestPlanAndApplySafety(unittest.TestCase):
    def _sample_why(self, env: str = "dev") -> dict:
        return {
            "feature": "sso_login",
            "environment": env,
            "identity": "acme-admin",
            "traits": {"plan": "enterprise"},
            "result": {"enabled": False, "value": "disabled", "variant": None, "decided_by": "environment_default"},
            "fix_options": [
                {
                    "id": "F1",
                    "pattern": "app_trait",
                    "summary": "Send Enterprise in app",
                    "writes": False,
                    "risk": "low",
                    "params": {"action": "send_trait", "trait": "plan", "value": "Enterprise"},
                },
                {
                    "id": "F2",
                    "pattern": "segment_condition",
                    "summary": "Update enterprise-users condition",
                    "writes": True,
                    "risk": "medium",
                    "params": {
                        "segment": "enterprise-users",
                        "trait": "plan",
                        "operator": "EQUAL",
                        "new_value": "enterprise",
                    },
                },
                {
                    "id": "F3",
                    "pattern": "identity_override",
                    "summary": "Add identity override",
                    "writes": True,
                    "risk": "low",
                    "params": {"action": "add", "enabled": True},
                },
            ],
        }

    def test_plan_code_determinism(self) -> None:
        w = self._sample_why("dev")
        live = {
            "segment": {
                "name": "enterprise-users",
                "rules": {"type": "ALL", "conditions": [{"property": "plan", "operator": "EQUAL", "value": "Enterprise"}]},
            }
        }
        p1 = plan_fix.build_plan(w, "F2", env_key="devKey", live_state=live)
        p2 = plan_fix.build_plan(w, "F2", env_key="devKey", live_state=live)
        self.assertEqual(len(p1["code"]), 8)
        self.assertEqual(p1["code"], p2["code"])

    def test_apply_refusal_paths_and_success(self) -> None:
        w_dev = self._sample_why("dev")
        plan_dev = plan_fix.build_plan(w_dev, "F3", env_key="devKey", live_state={"identity_override": None})

        # 1. Wrong confirmation code
        with mock.patch.dict(os.environ, {"FLAGSMITH_WHY_WRITABLE_ENVS": "dev"}):
            with self.assertRaises(ValueError):
                apply_fix.apply_plan(plan_dev, confirm_code="00000000")

        # 2. Empty allowlist (default)
        with mock.patch.dict(os.environ, {"FLAGSMITH_WHY_WRITABLE_ENVS": ""}):
            with self.assertRaises(ValueError):
                apply_fix.apply_plan(plan_dev, confirm_code=plan_dev["code"])

        # 3. Prod without --env-confirm
        w_prod = self._sample_why("prod")
        plan_prod = plan_fix.build_plan(w_prod, "F3", env_key="prodKey", live_state={"identity_override": None})
        with mock.patch.dict(os.environ, {"FLAGSMITH_WHY_WRITABLE_ENVS": "dev,prod"}):
            with self.assertRaises(ValueError):
                apply_fix.apply_plan(plan_prod, confirm_code=plan_prod["code"])

        # 4. Precondition mismatch
        with mock.patch.dict(os.environ, {"FLAGSMITH_WHY_WRITABLE_ENVS": "dev"}):
            with self.assertRaises(ValueError):
                apply_fix.apply_plan(
                    plan_dev,
                    confirm_code=plan_dev["code"],
                    check_precondition_fn=lambda p, api_url=None: (False, "changed"),
                )

        # 5. Successful apply + rollback.json written
        with tempfile.TemporaryDirectory() as tmp:
            rb_path = pathlib.Path(tmp) / "rollback.json"
            with mock.patch.dict(os.environ, {"FLAGSMITH_WHY_WRITABLE_ENVS": "dev"}):
                out = apply_fix.apply_plan(
                    plan_dev,
                    confirm_code=plan_dev["code"],
                    rollback_out=rb_path,
                    check_precondition_fn=lambda p, api_url=None: (True, ""),
                    run_write_fn=lambda args, api_url=None: {"ok": True},
                    verify_fn=lambda p, api_url=None: (True, {"result": {"enabled": True}}),
                )
            self.assertEqual(out["verification"], "PASS")
            self.assertTrue(rb_path.is_file())
            self.assertTrue(out["rollback_commands"][0].startswith("flagsmith flag delete"))

    def test_saved_cli_v2_fixtures(self) -> None:
        fix_dir = ROOT / "tests" / "unit" / "fixtures"
        dev_doc = json.loads((fix_dir / "env_dev_cli_v2.0.0.json").read_text(encoding="utf-8"))
        prod_doc = json.loads((fix_dir / "env_prod_cli_v2.0.0.json").read_text(encoding="utf-8"))
        self.assertEqual(trace.trace_flag(prod_doc, "vip_support", "vip-alice", {})["root_cause"], "IDENTITY_OVERRIDE")
        self.assertEqual(trace.trace_flag(prod_doc, "sso_login", "acme-admin", {"plan": "enterprise"})["root_cause"], "VALUE_MISMATCH")
        self.assertEqual(trace.trace_flag(dev_doc, "beta_dashboard", "dev-user-1", {"tier": "free"})["root_cause"], "TRAIT_MISSING")
        self.assertEqual(trace.trace_flag(dev_doc, "checkout_v2", "us-beta-user", {"region": "us", "beta": True})["root_cause"], "PRIORITY_SHADOWED")


if __name__ == "__main__":
    unittest.main()
