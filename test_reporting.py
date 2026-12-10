import unittest
from decimal import Decimal

from auditor import DATA, compare, load_runs
from reporting import build_audit_report, next_step, outcome_label, render_html_report


class PortableReportTests(unittest.TestCase):
    def test_next_step_preserves_missing_clarification_incompatibility_and_agent_stop(self):
        missing_review = {"status": "review_not_found", "fields": {"note_reference": "Release Review"}}
        ambiguous = {"status": "ambiguous", "baseline_matches": [],
                     "candidate_matches": [{"run_id": "C1", "split": "test"},
                                           {"run_id": "C2", "split": "validation"}]}
        incompatible = {"status": "resolved", "audit": {"verdict": "insufficient evidence"}}
        stopped = {"status": "resolved", "audit": {"verdict": "agent abstained"}}
        self.assertIn("missing evidence", outcome_label(missing_review))
        self.assertIn("Release Review", next_step(missing_review))
        self.assertIn("clarification required", outcome_label(ambiguous))
        self.assertIn("C1 (test)", next_step(ambiguous))
        self.assertEqual(outcome_label(incompatible), "insufficient evidence")
        self.assertIn("matching dataset", next_step(incompatible))
        self.assertEqual(outcome_label(stopped), "agent stopped early")
        self.assertIn("fixed mode", next_step(stopped))

    def test_report_has_workflow_fingerprints_comparison_basis_and_escaped_text(self):
        rows = load_runs(DATA)
        rows["C01"]["model"] = "<script>alert(1)</script>"
        note = {"passage_id": "N01", "title": "<img src=x onerror=alert(1)>",
                "text": "safe? <svg/onload=alert(1)>", "split": "test"}
        audit = {**compare(rows, "B01", "C01", Decimal("20")),
                 "trace": ["compare"], "tool_trace": [{"action": "compare"}]}
        result = {
            "status": "resolved",
            "fields": {"baseline_model": "Baseline", "candidate_model": "Candidate",
                       "percent": Decimal("20"), "split": "test",
                       "note_reference": "Release Review"},
            "baseline_id": "B01", "candidate_id": "C01", "effective_split": "test",
            "split_source": "user and note N01", "note_matches": [note], "audit": audit,
        }
        workflow = {"claim_result": result, "comparison_ran": True,
                    "explanation": {"source": "fallback", "text": "Verified safely."}}
        project = {"id": "p1", "name": "imported.csv", "fingerprints": {
            "runs": {"filename": "runs.csv", "sha256": "abc", "bytes": 100},
            "notes": {"filename": "notes.json", "sha256": "def", "bytes": 50},
        }}
        report = build_audit_report(rows, workflow,
            "In the release review, did Candidate reduce RMSE by exactly 20%?",
            "fixed", "qwen3:1.7b", project, 1.25)
        document = render_html_report(report)
        self.assertEqual(report["workflow"]["mode"], "fixed")
        self.assertEqual(report["workflow"]["model_tag"], "qwen3:1.7b")
        self.assertTrue(report["explanation"]["is_fallback"])
        self.assertTrue(report["comparison_basis"]["unit"]["matches"])
        self.assertIn("sha256", report["input_fingerprints"]["runs"])
        self.assertNotIn("<script>alert(1)</script>", document)
        self.assertNotIn("<img src=x", document)
        self.assertIn("&lt;script&gt;", document)
        self.assertIn("&lt;svg/", document)


if __name__ == "__main__":
    unittest.main()
