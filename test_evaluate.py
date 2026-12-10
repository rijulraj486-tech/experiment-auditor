import unittest

from evaluate import score_claim_case


class ClaimEvaluationScoringTests(unittest.TestCase):
    def test_correct_conflict_with_fallback_passes_audit_checks(self):
        case = {
            "expected_outcome": "split conflict",
            "expected_evidence": {
                "baseline_run_ids": [],
                "candidate_run_ids": [],
                "passage_ids": ["N01"],
            },
            "expected_compare_ran": False,
            "elapsed": 1.2,
        }
        workflow = {
            "claim_result": {
                "status": "split_conflict",
                "note_matches": [{"passage_id": "N01"}],
            },
            "comparison_ran": False,
            "explanation": {"source": "fallback", "text": "factual explanation"},
        }

        score = score_claim_case(case, workflow)

        self.assertTrue(score["outcome_pass"])
        self.assertTrue(score["evidence_pass"])
        self.assertTrue(score["compare_pass"])
        self.assertTrue(score["handled_pass"])
        self.assertEqual(score["explanation_source"], "fallback")

    def test_right_verdict_with_wrong_evidence_fails_only_evidence_check(self):
        case = {
            "expected_outcome": "supported",
            "expected_evidence": {
                "baseline_run_ids": ["B01"],
                "candidate_run_ids": ["C01"],
                "passage_ids": [],
            },
            "expected_compare_ran": True,
            "elapsed": 0.8,
        }
        workflow = {
            "claim_result": {
                "status": "resolved",
                "baseline_id": "B01",
                "candidate_id": "V01",
                "note_matches": [],
                "audit": {"verdict": "supported", "trace": ["compare"]},
            },
            "comparison_ran": True,
            "explanation": {"source": "model", "text": "explanation"},
        }

        score = score_claim_case(case, workflow)

        self.assertTrue(score["outcome_pass"])
        self.assertFalse(score["evidence_pass"])
        self.assertTrue(score["compare_pass"])
        self.assertFalse(score["handled_pass"])

    def test_connection_error_is_unscored(self):
        case = {
            "expected_outcome": "supported",
            "expected_evidence": {},
            "expected_compare_ran": True,
            "elapsed": 0.2,
        }
        score = score_claim_case(case, connection_error=ConnectionError("refused"))

        self.assertFalse(score["completed"])
        self.assertIsNone(score["outcome_pass"])
        self.assertEqual(score["explanation_source"], "not applicable")


if __name__ == "__main__":
    unittest.main()
