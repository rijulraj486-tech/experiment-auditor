import json
import unittest
from decimal import Decimal

from auditor import load_runs
from benchmark import CASES_PATH, RUNS_PATH, direct_compare, summarize


class BenchmarkTests(unittest.TestCase):
    def test_frozen_set_has_thirty_labeled_claims_across_three_experiments(self):
        cases = json.loads(CASES_PATH.read_text(encoding="utf-8"))
        rows = load_runs(RUNS_PATH)
        self.assertEqual(len(cases), 30)
        self.assertEqual(len({case["case_id"] for case in cases}), 30)
        self.assertEqual({row["dataset"] for row in rows.values()},
                         {"HelioMini", "HelioOther", "RiverToy", "RiverOther",
                          "OrbitToy", "OrbitOther"})
        for case in cases:
            self.assertIn("question", case)
            self.assertIn("expected_outcome", case)
            self.assertIn("expected_evidence", case)

    def test_fixed_tool_calls_the_shared_compare_verifier_once(self):
        rows = load_runs(RUNS_PATH)
        result = direct_compare(rows, "H01", "H02", Decimal("25"), "mock")
        self.assertEqual(result["verdict"], "supported")
        self.assertEqual(result["trace"], ["compare"])
        self.assertEqual(len(result["tool_trace"]), 1)
        self.assertEqual(result["tool_trace"][0]["action"], "compare")

    def test_metrics_keep_correctness_and_unsupported_acceptance_denominators(self):
        cases = [
            {"case_id": "one", "expected_outcome": "supported",
             "expected_evidence": {"baseline_run_ids": ["B"],
                                    "candidate_run_ids": ["C"], "passage_ids": []}},
            {"case_id": "two", "expected_outcome": "contradicted",
             "expected_evidence": {"baseline_run_ids": ["B"],
                                    "candidate_run_ids": ["C"], "passage_ids": []}},
        ]
        evidence = cases[0]["expected_evidence"]
        def scored(outcome, correct):
            return {"completed": True, "actual_outcome": outcome,
                    "actual_evidence": evidence, "comparison_ran": True,
                    "outcome_correct": correct, "evidence_correct": True,
                    "elapsed_seconds": 1.0, "error": None}
        entries = {
            "one": {"agent": scored("supported", True), "fixed": scored("supported", True)},
            "two": {"agent": scored("supported", False), "fixed": scored("contradicted", True)},
        }
        report = summarize(cases, entries)
        self.assertEqual(report["agent"]["outcome_accuracy"], {"correct": 1, "denominator": 2})
        self.assertEqual(report["agent"]["unsupported_claims_accepted"],
                         {"accepted": 1, "denominator": 1})
        self.assertEqual(report["fixed"]["unsupported_claims_accepted"],
                         {"accepted": 0, "denominator": 1})
        self.assertEqual(report["fixed"]["median_latency_seconds"], 1.0)


if __name__ == "__main__":
    unittest.main()
