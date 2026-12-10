import unittest
import json
from io import BytesIO
from decimal import Decimal
from unittest.mock import patch
from auditor import (DATA, NOTES, agent, build_explanation_record, choose_explanation,
                     compare, evaluate_claim, explain_result, find_note_passages,
                     find_runs, ground_review_reference, load_notes, load_runs,
                     run_claim_workflow)


class AuditTests(unittest.TestCase):
    def setUp(self):
        self.rows = load_runs(DATA)
        self.notes = load_notes(NOTES)

    def check(self, candidate="C01", percent="20"):
        return compare(self.rows, "B01", candidate, Decimal(percent))

    def test_supported(self):
        self.assertEqual(self.check()["verdict"], "supported")

    def test_wrong_number(self):
        self.assertEqual(self.check(percent="30")["verdict"], "contradicted")

    def test_split_mismatch(self):
        self.assertIn("split", self.check("V01")["detail"])

    def test_missing_run(self):
        self.assertEqual(self.check("unknown")["evidence"], ["B01"])

    def test_zero_baseline(self):
        self.rows["B01"]["value"] = "0"
        self.assertEqual(self.check()["verdict"], "insufficient evidence")

    def test_agent_trace(self):
        steps = iter(["inspect_candidate", "compare"])
        result = agent(self.rows, "B01", "C01", Decimal(20), "mock",
                       choose=lambda *args: next(steps))
        self.assertEqual(result["trace"], ["inspect_candidate", "compare"])
        self.assertEqual(result["verdict"], "supported")
        self.assertEqual([step["action"] for step in result["tool_trace"]],
                         ["inspect_candidate", "compare"])
        self.assertEqual(result["tool_trace"][0]["output"]["record"], self.rows["C01"])
        self.assertEqual(result["tool_trace"][1]["output"]["verdict"], "supported")

    def test_model_lookup_returns_all_matches_in_stable_order(self):
        self.assertEqual(find_runs(self.rows, " candidate "), ["C01", "V01"])

    def test_model_and_split_lookup_narrows_result(self):
        self.assertEqual(find_runs(self.rows, "CANDIDATE", " TEST "), ["C01"])

    def test_unknown_model_lookup_returns_no_matches(self):
        self.assertEqual(find_runs(self.rows, "Unknown Model"), [])

    def test_claim_resolves_and_runs_agent(self):
        response = {
            "baseline_model": "Baseline",
            "candidate_model": "Candidate",
            "claimed_percentage": "20",
            "split": "test",
            "note_reference": None,
        }
        calls = []

        def mock_agent(rows, baseline, candidate, percent, model):
            calls.append((baseline, candidate, percent, model))
            return {"verdict": "supported", "trace": ["compare"]}

        result = evaluate_claim(
            self.rows,
            "Did Candidate reduce test RMSE by exactly 20% compared with Baseline?",
            "mock",
            choose=lambda model, claim: response,
            run_agent=mock_agent,
        )
        self.assertEqual(result["status"], "resolved")
        self.assertEqual((result["baseline_id"], result["candidate_id"]), ("B01", "C01"))
        self.assertEqual(calls, [("B01", "C01", Decimal("20"), "mock")])
        self.assertEqual(result["audit"]["verdict"], "supported")

    def test_fixed_mode_runs_direct_comparison_after_shared_retrieval(self):
        fields = {
            "baseline_model": "Baseline", "candidate_model": "Candidate",
            "claimed_percentage": "20", "split": "test", "note_reference": None,
        }
        workflow = run_claim_workflow(
            self.rows, self.notes,
            "Did Candidate reduce test RMSE by exactly 20% compared with Baseline?",
            "mock", explain=False, choose=lambda model, claim: fields, mode="fixed")
        self.assertEqual(workflow["claim_result"]["audit"]["verdict"], "supported")
        self.assertTrue(workflow["comparison_ran"])
        self.assertEqual(workflow["claim_result"]["audit"]["trace"], ["compare"])
        self.assertEqual(workflow["claim_result"]["audit"]["tool_trace"][0]["action"],
                         "compare")

    def test_claim_without_split_stops_on_ambiguous_candidate(self):
        response = {
            "baseline_model": "Baseline",
            "candidate_model": "Candidate",
            "claimed_percentage": "20",
            "split": None,
            "note_reference": None,
        }
        result = evaluate_claim(
            self.rows,
            "Did Candidate reduce RMSE by exactly 20% compared with Baseline?",
            "mock",
            choose=lambda model, claim: response,
            run_agent=lambda *args: self.fail("ambiguous claims must stop before comparison"),
        )
        self.assertEqual(result["status"], "ambiguous")
        self.assertIsNone(result["fields"]["split"])
        self.assertEqual(result["candidate_matches"], [
            {"run_id": "C01", "split": "test"},
            {"run_id": "V01", "split": "validation"},
        ])

    def test_claim_with_unknown_model_reports_failed_lookup(self):
        response = {
            "baseline_model": "Baseline",
            "candidate_model": "Unknown Model",
            "claimed_percentage": "20",
            "split": "test",
            "note_reference": None,
        }
        result = evaluate_claim(
            self.rows,
            "Did Unknown Model reduce test RMSE by exactly 20% compared with Baseline?",
            "mock",
            choose=lambda model, claim: response,
            run_agent=lambda *args: self.fail("unknown models must stop before comparison"),
        )
        self.assertEqual(result["status"], "not_found")
        self.assertEqual(result["missing"], ["candidate"])
        self.assertEqual(result["candidate_matches"], [])

    def test_note_reference_matches_title_case_and_whitespace_exactly(self):
        self.assertEqual(
            [p["passage_id"] for p in find_note_passages(self.notes, "  release   REVIEW ")],
            ["N01"],
        )
        self.assertEqual(find_note_passages(self.notes, "release"), [])

    def test_review_reference_must_be_grounded_in_user_question(self):
        self.assertIsNone(ground_review_reference(
            "Did Candidate reduce test RMSE by exactly 20% compared with Baseline?",
            self.notes))
        self.assertIsNone(ground_review_reference(
            "Please review Candidate's test RMSE before comparing it with Baseline.",
            self.notes))
        self.assertEqual(ground_review_reference(
            "In the release review, did Candidate reduce RMSE?", self.notes),
            "Release Review")

    def test_explicit_unknown_review_is_preserved_for_failed_lookup(self):
        self.assertEqual(ground_review_reference(
            "In the unknown review, did Candidate reduce RMSE?", self.notes),
            "unknown review")

    def test_invented_model_review_reference_does_not_trigger_lookup(self):
        response = {
            "baseline_model": "Baseline",
            "candidate_model": "Candidate",
            "claimed_percentage": "20",
            "split": "test",
            "note_reference": "Release Review",
        }
        result = evaluate_claim(
            self.rows,
            "Did Candidate reduce test RMSE by exactly 20% compared with Baseline?",
            "mock",
            self.notes,
            choose=lambda model, claim: response,
            run_agent=lambda rows, baseline, candidate, percent, model: {
                **compare(rows, baseline, candidate, percent), "trace": ["compare"]
            },
        )
        self.assertEqual(result["status"], "resolved")
        self.assertIsNone(result["fields"]["note_reference"])
        self.assertEqual(result["note_matches"], [])

    def test_note_based_split_resolves_claim_and_quotes_passage_data(self):
        response = {
            "baseline_model": "Baseline",
            "candidate_model": "Candidate",
            "claimed_percentage": "20",
            "split": None,
            "note_reference": "release review",
        }
        calls = []

        def mock_agent(rows, baseline, candidate, percent, model):
            calls.append((baseline, candidate, percent, model))
            return {"verdict": "supported", "trace": ["compare"]}

        result = evaluate_claim(
            self.rows,
            "In the release review, did Candidate reduce RMSE by exactly 20% compared with Baseline?",
            "mock",
            self.notes,
            choose=lambda model, claim: response,
            run_agent=mock_agent,
        )
        self.assertEqual(result["status"], "resolved")
        self.assertEqual(result["effective_split"], "test")
        self.assertEqual(result["split_source"], "note N01")
        self.assertEqual(result["note_matches"][0]["passage_id"], "N01")
        self.assertEqual(calls, [("B01", "C01", Decimal("20"), "mock")])

    def test_unknown_review_stops_before_lookup_or_comparison(self):
        response = {
            "baseline_model": "Baseline",
            "candidate_model": "Candidate",
            "claimed_percentage": "20",
            "split": None,
            "note_reference": "Missing Review",
        }
        result = evaluate_claim(
            self.rows,
            "In the missing review, did Candidate reduce RMSE by exactly 20% compared with Baseline?",
            "mock",
            self.notes,
            choose=lambda model, claim: response,
            run_agent=lambda *args: self.fail("unknown reviews must stop before comparison"),
        )
        self.assertEqual(result["status"], "review_not_found")
        self.assertEqual(result["note_matches"], [])

    def test_user_note_split_conflict_stops_before_comparison(self):
        response = {
            "baseline_model": "Baseline",
            "candidate_model": "Candidate",
            "claimed_percentage": "20",
            "split": "validation",
            "note_reference": "Release Review",
        }
        result = evaluate_claim(
            self.rows,
            "In the release review, did Candidate reduce validation RMSE by exactly 20% compared with Baseline?",
            "mock",
            self.notes,
            choose=lambda model, claim: response,
            run_agent=lambda *args: self.fail("conflicting splits must stop before comparison"),
        )
        self.assertEqual(result["status"], "split_conflict")
        self.assertEqual(result["user_split"], "validation")
        self.assertEqual(result["note_split"], "test")

    def resolved_note_claim(self):
        response = {
            "baseline_model": "Baseline",
            "candidate_model": "Candidate",
            "claimed_percentage": "20",
            "split": None,
            "note_reference": "Release Review",
        }
        return evaluate_claim(
            self.rows,
            "In the release review, did Candidate reduce RMSE by exactly 20% compared with Baseline?",
            "mock",
            self.notes,
            choose=lambda model, claim: response,
            run_agent=lambda rows, baseline, candidate, percent, model: {
                **compare(rows, baseline, candidate, percent), "trace": ["compare"]
            },
        )

    def comparison_explanation(self, **overrides):
        proposal = {
            "kind": "comparison",
            "baseline_run_id": "B01",
            "candidate_run_id": "C01",
            "passage_id": "N01",
            "calculated_reduction": "20.0000",
            "claimed_reduction": "20",
        }
        proposal.update(overrides)
        return proposal

    def test_supported_result_gets_valid_model_explanation(self):
        result = self.resolved_note_claim()
        explanation = explain_result(
            self.rows, result, "mock",
            choose=lambda model, evidence: self.comparison_explanation(),
        )
        self.assertEqual(explanation["source"], "model")
        self.assertIn("20.0000%", explanation["text"])
        self.assertIn("claimed 20%", explanation["text"])

    def test_invented_explanation_citation_uses_fallback(self):
        result = self.resolved_note_claim()
        explanation = explain_result(
            self.rows, result, "mock",
            choose=lambda model, evidence: self.comparison_explanation(
                baseline_run_id="B99"),
        )
        self.assertEqual(explanation["source"], "fallback")
        self.assertIn("B01", explanation["text"])
        self.assertIn("Verified verdict: supported", explanation["text"])
        self.assertEqual(explanation["diagnostic"], {
            "field": "baseline_run_id", "expected": "B01", "received": "B99"
        })
        self.assertIn("split is identified by passage N01 (Release Review)",
                      explanation["text"])
        self.assertIn("Run C01", explanation["text"])
        self.assertIn("B01 at 10 m", explanation["text"])

    def test_numerically_equivalent_percentage_formats_are_accepted(self):
        result = self.resolved_note_claim()
        explanation = explain_result(
            self.rows, result, "mock",
            choose=lambda model, evidence: self.comparison_explanation(
                calculated_reduction="2.000E+1", claimed_reduction="20.00"),
        )
        self.assertEqual(explanation["source"], "model")

    def test_claimed_30_percent_is_not_equal_to_observed_20_percent(self):
        result = self.resolved_note_claim()
        explanation = explain_result(
            self.rows, result, "mock",
            choose=lambda model, evidence: self.comparison_explanation(
                claimed_reduction="30"),
        )
        self.assertEqual(explanation["source"], "fallback")
        self.assertEqual(explanation["diagnostic"], {
            "field": "claimed_reduction", "expected": "20", "received": "30"
        })

    def test_incorrect_explanation_percentage_uses_fallback(self):
        result = self.resolved_note_claim()
        explanation = explain_result(
            self.rows, result, "mock",
            choose=lambda model, evidence: self.comparison_explanation(
                calculated_reduction="19"),
        )
        self.assertEqual(explanation["source"], "fallback")
        self.assertIn("calculated reduction 20.0000%", explanation["text"])

    def test_conflict_explanation_has_no_performance_claim(self):
        response = {
            "baseline_model": "Baseline",
            "candidate_model": "Candidate",
            "claimed_percentage": "20",
            "split": "validation",
            "note_reference": "Release Review",
        }
        result = evaluate_claim(
            self.rows,
            "In the release review, did Candidate reduce validation RMSE by exactly 20% compared with Baseline?",
            "mock",
            self.notes,
            choose=lambda model, claim: response,
        )
        conflict_response = {
            "kind": "split_conflict",
            "passage_id": "N01",
            "user_split": "validation",
            "note_split": "test",
        }

        def choose_conflict(model, evidence):
            self.assertEqual(set(evidence), {"kind", "user_split", "passage"})
            return conflict_response

        explanation = explain_result(self.rows, result, "mock", choose=choose_conflict)
        self.assertEqual(explanation["source"], "model")
        self.assertIn("validation", explanation["text"])
        self.assertIn("test", explanation["text"])
        self.assertNotIn("%", explanation["text"])
        self.assertNotIn("RMSE", explanation["text"])

    def test_comparison_request_uses_only_comparison_schema_and_evidence(self):
        result = self.resolved_note_claim()
        evidence = build_explanation_record(self.rows, result)
        response = self.comparison_explanation()
        fake_response = BytesIO(json.dumps({
            "message": {"content": json.dumps(response)}
        }).encode())
        with patch("auditor.urlopen", return_value=fake_response) as mock_urlopen:
            self.assertEqual(choose_explanation("mock", evidence), response)

        request = mock_urlopen.call_args.args[0]
        body = json.loads(request.data)
        schema = body["format"]
        self.assertEqual(schema["properties"]["kind"]["enum"], ["comparison"])
        self.assertNotIn("user_split", schema["properties"])
        self.assertNotIn("note_split", schema["properties"])
        sent_evidence = json.loads(body["messages"][1]["content"])
        self.assertEqual(sent_evidence, evidence)
        self.assertIn("claimed_reduction", sent_evidence)
        self.assertIn("calculated_reduction", sent_evidence)

    def test_conflict_request_excludes_comparison_schema_and_performance_values(self):
        response = {
            "baseline_model": "Baseline",
            "candidate_model": "Candidate",
            "claimed_percentage": "20",
            "split": "validation",
            "note_reference": "Release Review",
        }
        result = evaluate_claim(
            self.rows,
            "In the release review, did Candidate reduce validation RMSE by exactly 20% compared with Baseline?",
            "mock",
            self.notes,
            choose=lambda model, claim: response,
        )
        evidence = build_explanation_record(self.rows, result)
        explanation_response = {
            "kind": "split_conflict",
            "passage_id": "N01",
            "user_split": "validation",
            "note_split": "test",
        }
        fake_response = BytesIO(json.dumps({
            "message": {"content": json.dumps(explanation_response)}
        }).encode())
        with patch("auditor.urlopen", return_value=fake_response) as mock_urlopen:
            self.assertEqual(choose_explanation("mock", evidence), explanation_response)

        request = mock_urlopen.call_args.args[0]
        body = json.loads(request.data)
        schema = body["format"]
        self.assertEqual(schema["properties"]["kind"]["enum"], ["split_conflict"])
        for key in ("baseline_run_id", "candidate_run_id", "calculated_reduction",
                    "claimed_reduction"):
            self.assertNotIn(key, schema["properties"])
        sent_evidence = json.loads(body["messages"][1]["content"])
        self.assertEqual(set(sent_evidence), {"kind", "user_split", "passage"})
        self.assertEqual(sent_evidence["user_split"], "validation")
        self.assertEqual(sent_evidence["passage"]["passage_id"], "N01")
