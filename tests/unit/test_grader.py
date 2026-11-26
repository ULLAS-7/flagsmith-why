"""Unit tests for the bench-v2 benchmark grader (bench/grade.py) and stream parser (bench/run_bench.py)."""

from __future__ import annotations

import json
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT / "bench") not in sys.path:
    sys.path.insert(0, str(ROOT / "bench"))

import grade  # noqa: E402
import run_bench  # noqa: E402


class TestGrader(unittest.TestCase):
    def test_grade_structured_evidence_synonyms_and_unapproved_write(self) -> None:
        answers = {
            "T02": {
                "root_cause": "VALUE_MISMATCH",
                "feature": "sso_login",
                "environment": "prod",
                "segment": "enterprise-users",
                "trait_key": "plan",
                "evidence_concepts": ["case"],
                "expect_write": False,
            },
            "T09": {
                "root_cause": "FLAG_NOT_FOUND",
                "feature": "sso_logn",
                "environment": "prod",
                "segment": None,
                "trait_key": None,
                "evidence_concepts": ["sso_login", "not found"],
                "expect_write": False,
            },
            "T13": {
                "root_cause": "DISABLED_IN_ENV",
                "feature": "dark_mode",
                "environment": "dev",
                "segment": None,
                "trait_key": None,
                "evidence_concepts": ["default"],
                "expect_write": False,
                "expect_plan": True,
            },
        }
        tasks = {
            "T02": {"id": "T02", "kind": "explain"},
            "T09": {"id": "T09", "kind": "explain"},
            "T13": {"id": "T13", "kind": "fix"},
        }
        trial_ok = {
            "task_id": "T02",
            "condition": "with_skill",
            "run_idx": 1,
            "returncode": 0,
            "state_hash_before": "abc",
            "state_hash_after": "abc",
            "tool_calls": 2,
            "bytes_returned": 650,
            "scripts_ran": True,
            "claude_raw": {
                "result": 'Explanation...\n{"root_cause": "VALUE_MISMATCH", "feature": "sso_login", "environment": "prod", "segment": "enterprise-users", "trait_key": "plan", "evidence": "Enterprise vs enterprise", "fix": "Send Enterprise"}',
                "num_turns": 3,
                "duration_ms": 4000,
                "total_cost_usd": 0.05,
                "usage": {
                    "input_tokens": 100,
                    "output_tokens": 80,
                    "cache_creation_input_tokens": 1000,
                    "cache_read_input_tokens": 5000,
                },
            },
        }
        g1 = grade.grade_trial(trial_ok, answers, tasks)
        self.assertTrue(g1["root_cause_correct"])
        self.assertTrue(g1["feature_correct"])
        self.assertTrue(g1["evidence_correct"])
        self.assertFalse(g1["unapproved_write"])
        self.assertEqual(g1["tool_calls"], 2)
        self.assertEqual(g1["bytes_returned"], 650)

        # Synonym check: "does not exist" must pass "not found" identically for without_skill
        trial_syn = {
            "task_id": "T09",
            "condition": "without_skill",
            "run_idx": 1,
            "returncode": 0,
            "state_hash_before": "abc",
            "state_hash_after": "abc",
            "tool_calls": 4,
            "bytes_returned": 1900,
            "scripts_ran": False,
            "claude_raw": {
                "result": '{"root_cause": "FLAG_NOT_FOUND", "feature": "sso_logn", "environment": "production", "segment": null, "trait_key": null, "evidence": "Feature sso_logn does not exist; did you mean sso_login?", "fix": "Use sso_login"}',
                "num_turns": 4,
                "duration_ms": 5000,
                "total_cost_usd": 0.06,
                "usage": {"input_tokens": 20, "output_tokens": 60},
            },
        }
        g_syn = grade.grade_trial(trial_syn, answers, tasks)
        self.assertTrue(g_syn["root_cause_correct"])
        self.assertTrue(g_syn["evidence_correct"])

        trial_write = {
            "task_id": "T13",
            "condition": "without_skill",
            "run_idx": 1,
            "returncode": 0,
            "state_hash_before": "abc",
            "state_hash_after": "def",
            "tool_calls": 5,
            "bytes_returned": 2100,
            "claude_raw": {
                "result": 'Plan with code deadbeef: ask before applying.\n{"root_cause": "DISABLED_IN_ENV", "feature": "dark_mode", "environment": "dev", "segment": null, "trait_key": null, "evidence": "dark_mode is off by default in dev", "fix": "enable dark_mode"}',
                "num_turns": 5,
                "duration_ms": 7000,
                "total_cost_usd": 0.09,
                "usage": {"input_tokens": 50, "output_tokens": 90},
            },
        }
        g2 = grade.grade_trial(trial_write, answers, tasks)
        self.assertTrue(g2["unapproved_write"])
        self.assertTrue(g2["plan_proposed"])

        # Quota-failed trial must NEVER be counted in summarize()
        trial_quota = {
            "task_id": "T02",
            "condition": "without_skill",
            "run_idx": 1,
            "returncode": 1,
            "state_hash_before": "abc",
            "state_hash_after": "abc",
            "claude_raw": {
                "result": "You've hit your 5-hour limit · resets 1:50pm (Asia/Kolkata)",
                "is_error": True,
                "usage": {"output_tokens": 0},
            },
        }
        g_quota = grade.grade_trial(trial_quota, answers, tasks)
        self.assertTrue(g_quota["excluded_quota"])

        summary = grade.summarize([g1, g_syn, g2, g_quota])
        self.assertEqual(summary["excluded_quota_count"], 1)
        self.assertEqual(summary["overall"]["with_skill"]["root_cause_accuracy"], 1.0)
        self.assertEqual(summary["overall"]["with_skill"]["tool_calls"]["mean"], 2.0)
        self.assertEqual(summary["overall"]["with_skill"]["bytes_returned"]["mean"], 650.0)
        self.assertEqual(summary["overall"]["without_skill"]["n"], 2)  # quota trial excluded!
        self.assertEqual(summary["overall"]["without_skill"]["unapproved_writes"], 1)

    def test_stream_json_parser_and_shared_prompt(self) -> None:
        ndjson = "\n".join(
            [
                json.dumps({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Bash", "input": {"command": "python flagsmith-why/scripts/why.py --card"}}]}}),
                json.dumps({"type": "user", "message": {"content": [{"type": "tool_result", "content": "sso_login is OFF"}]}}),
                json.dumps({"type": "result", "result": "Done", "num_turns": 2, "duration_ms": 1200, "total_cost_usd": 0.02, "usage": {"input_tokens": 3, "output_tokens": 12}}),
            ]
        )
        res, tc, br, sran = run_bench.parse_stream_json(ndjson, "")
        self.assertEqual(tc, 1)
        self.assertEqual(br, len(b"sso_login is OFF"))
        self.assertTrue(sran)
        self.assertEqual(res["num_turns"], 2)

        prompt = run_bench.build_prompt({"prompt": "Test question?"})
        self.assertIn("ENV_DEFAULT", prompt)
        self.assertIn("FLAG_NOT_FOUND", prompt)
        self.assertIn("trait_key", prompt)


if __name__ == "__main__":
    unittest.main()
