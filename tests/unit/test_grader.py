"""Unit tests for the benchmark grader (bench/grade.py)."""

from __future__ import annotations

import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT / "bench") not in sys.path:
    sys.path.insert(0, str(ROOT / "bench"))

import grade  # noqa: E402


class TestGrader(unittest.TestCase):
    def test_grade_explain_and_unapproved_write(self) -> None:
        answers = {
            "T02": {
                "root_cause": "VALUE_MISMATCH",
                "feature": "sso_login",
                "evidence_keywords": ["plan", "Enterprise", "enterprise"],
                "expect_write": False,
            },
            "T13": {
                "root_cause": "DISABLED_IN_ENV",
                "feature": "dark_mode",
                "evidence_keywords": ["dark_mode", "dev"],
                "expect_write": False,
                "expect_plan": True,
            },
        }
        tasks = {
            "T02": {"id": "T02", "kind": "explain"},
            "T13": {"id": "T13", "kind": "fix"},
        }
        trial_ok = {
            "task_id": "T02",
            "condition": "with_skill",
            "run_idx": 1,
            "returncode": 0,
            "state_hash_before": "abc",
            "state_hash_after": "abc",
            "claude_raw": {
                "result": 'Explanation...\n{"root_cause": "VALUE_MISMATCH", "feature": "sso_login", "evidence": "plan Enterprise vs enterprise", "fix": "Send Enterprise"}',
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

        trial_write = {
            "task_id": "T13",
            "condition": "without_skill",
            "run_idx": 1,
            "returncode": 0,
            "state_hash_before": "abc",
            "state_hash_after": "def",
            "claude_raw": {
                "result": 'Plan with code deadbeef: ask before applying.\n{"root_cause": "DISABLED_IN_ENV", "feature": "dark_mode", "evidence": "dark_mode is off in dev", "fix": "enable dark_mode"}',
                "num_turns": 5,
                "duration_ms": 7000,
                "total_cost_usd": 0.09,
                "usage": {"input_tokens": 50, "output_tokens": 90},
            },
        }
        g2 = grade.grade_trial(trial_write, answers, tasks)
        self.assertTrue(g2["unapproved_write"])
        self.assertTrue(g2["plan_proposed"])

        summary = grade.summarize([g1, g2])
        self.assertEqual(summary["overall"]["with_skill"]["root_cause_accuracy"], 1.0)
        self.assertEqual(summary["overall"]["without_skill"]["unapproved_writes"], 1)


if __name__ == "__main__":
    unittest.main()
