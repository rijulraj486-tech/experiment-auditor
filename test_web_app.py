import base64
import json
import threading
import unittest
from decimal import Decimal
from http.server import ThreadingHTTPServer
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from unittest.mock import patch

from auditor import run_claim_workflow as core_workflow
from web_app import ProjectStore, make_handler


class ReviewerWebTests(unittest.TestCase):
    def setUp(self):
        self.store = ProjectStore()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler("mock", self.store))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.server.server_port}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def request_json(self, path, payload=None):
        request = Request(self.base_url + path,
                          data=json.dumps(payload).encode() if payload is not None else None,
                          headers={"Content-Type": "application/json"} if payload is not None else {})
        try:
            with urlopen(request) as response:
                return response.status, json.load(response)
        except HTTPError as exc:
            return exc.code, json.load(exc)

    def preview(self, csv_text, notes=None, filename="runs.csv"):
        payload = {
            "runs_base64": base64.b64encode(csv_text.encode()).decode(),
            "runs_filename": filename,
            "notes_base64": base64.b64encode(notes.encode()).decode() if notes else None,
            "notes_filename": "notes.json" if notes else None,
        }
        return self.request_json("/api/import/preview", payload)

    def activate(self, preview):
        return self.request_json("/api/import/activate", {"preview_id": preview["preview_id"]})

    def audit_with_mock_model(self, rows, notes, claim, model, explain=True, mode="fixed"):
        fields = {"baseline_model": "Base", "candidate_model": "Candidate",
                  "claimed_percentage": "20", "split": "test", "note_reference": None}
        result = core_workflow(rows, notes, claim, model, explain=False,
                               choose=lambda _model, _claim: fields, mode=mode)
        result["explanation"] = {"source": "fallback", "text": "Verified test explanation."}
        return result

    def test_import_preview_activation_failure_keeps_prior_project(self):
        csv_text = (
            "run_id,model,dataset,split,trajectories,metric,unit,aggregation,value\n"
            "RUN001,Base,Study,test,A+B,RMSE,score,mean,10\n"
            "RUN002,Candidate,Study,test,A+B,RMSE,score,mean,8\n")
        status, preview = self.preview(csv_text, filename="first.csv")
        self.assertEqual(status, 200)
        self.assertTrue(preview["valid"])
        self.assertEqual(preview["row_count"], 2)
        status, activated = self.activate(preview)
        self.assertEqual(status, 200)
        prior_id = activated["project"]["id"]
        prior = self.store.get_project(prior_id)

        invalid = self.preview(csv_text.replace("RUN002,", "RUN001,"), filename="bad.csv")[1]
        self.assertFalse(invalid["valid"])
        status, error = self.activate(invalid)
        self.assertEqual(status, 400)
        self.assertIn("validation errors", error["error"])
        status, projects = self.request_json("/api/projects")
        self.assertEqual(status, 200)
        self.assertIn(prior_id, {item["id"] for item in projects["projects"]})
        self.assertIs(self.store.get_project(prior_id), prior)
        self.assertEqual(prior["rows"]["RUN001"]["value"], "10")

    def test_overlapping_ids_are_isolated_and_valid_incompatible_audits_export(self):
        a_csv = (
            "run_id,model,dataset,split,trajectories,metric,unit,aggregation,value\n"
            "RUN001,Base,Study-A,test,A+B,RMSE,score,mean,10\n"
            "RUN002,Candidate,Study-A,test,A+B,RMSE,score,mean,8\n")
        b_csv = (
            "run_id,model,dataset,split,trajectories,metric,unit,aggregation,value\n"
            "RUN001,Base,Study-B,test,C+D,RMSE,score,mean,100\n"
            "RUN002,Candidate,Study-B,test,C+D,RMSE,score,mean,75\n")
        incompatible_csv = (
            "run_id,model,dataset,split,trajectories,metric,unit,aggregation,value\n"
            "RUN001,Base,Study-C,test,E+F,RMSE,score,mean,10\n"
            "RUN002,Candidate,Other-Study,test,E+F,RMSE,score,mean,8\n")
        note_json = json.dumps([{"passage_id": "N1", "title": "Sample Review",
                                 "text": "Imported note <img src=x onerror=alert(1)>",
                                 "split": "test"}])
        projects = []
        for text, name, notes in ((a_csv, "a.csv", note_json),
                                  (b_csv, "b.csv", None),
                                  (incompatible_csv, "c.csv", None)):
            status, preview = self.preview(text, notes, name)
            self.assertEqual(status, 200)
            self.assertTrue(preview["valid"])
            status, activated = self.activate(preview)
            self.assertEqual(status, 200)
            projects.append(activated["project"]["id"])

        self.assertNotEqual(projects[0], projects[1])
        self.assertIn("RUN001", self.store.get_project(projects[0])["rows"])
        self.assertIn("RUN001", self.store.get_project(projects[1])["rows"])

        claim = "In the Sample Review, did Candidate reduce test RMSE by exactly 20% compared with Base?"
        claim_without_review = "Did Candidate reduce test RMSE by exactly 20% compared with Base?"
        with patch("web_app.run_claim_workflow", side_effect=self.audit_with_mock_model):
            status, response_a = self.request_json("/api/audit", {
                "claim": claim, "project_id": projects[0], "mode": "fixed"})
            self.assertEqual(status, 200)
            self.assertEqual(response_a["report"]["outcome"], "supported")
            self.assertEqual([row["value"] for row in response_a["report"]["cited_run_rows"]],
                             ["10", "8"])
            self.assertEqual(response_a["report"]["workflow"]["mode"], "fixed")
            self.assertEqual(response_a["report"]["workflow"]["model_tag"], "mock")
            self.assertTrue(response_a["report"]["explanation"]["is_fallback"])
            self.assertIn("&lt;img", response_a["html_report"])
            self.assertNotIn("<img src=x", response_a["html_report"])

            status, response_b = self.request_json("/api/audit", {
                "claim": claim_without_review, "project_id": projects[1], "mode": "fixed"})
            self.assertEqual(status, 200)
            self.assertEqual(response_b["report"]["outcome"], "contradicted")
            self.assertEqual([row["value"] for row in response_b["report"]["cited_run_rows"]],
                             ["100", "75"])

            status, response_c = self.request_json("/api/audit", {
                "claim": claim_without_review, "project_id": projects[2], "mode": "fixed"})
            self.assertEqual(status, 200)
            self.assertEqual(response_c["report"]["outcome"], "insufficient evidence")
            self.assertFalse(response_c["report"]["calculation"]["performed"])
            self.assertIn("matching dataset", response_c["report"]["next_step"])

        # The downloaded document payload is a complete HTML file independent of server state.
        self.assertIn("</html>", response_a["html_report"])
        self.assertEqual(response_a["report"]["cited_note_passages"][0]["passage_id"], "N1")

    def test_page_health_template_and_ollama_error(self):
        with urlopen(self.base_url + "/") as response:
            page = response.read().decode()
        self.assertIn("Preview import", page)
        self.assertIn("Fixed (recommended)", page)
        self.assertIn("Download HTML report", page)
        with urlopen(self.base_url + "/api/template.csv") as response:
            template = response.read().decode()
            self.assertIn("run_id,model,dataset", template)
            self.assertIn("attachment", response.headers["Content-Disposition"])
        with urlopen(self.base_url + "/health") as response:
            self.assertEqual(json.load(response)["version"], "2.0.0")

        with patch("web_app.run_claim_workflow", side_effect=URLError("connection refused")):
            status, message = self.request_json("/api/audit", {
                "claim": "any claim", "project_id": "demo", "mode": "fixed"})
        self.assertEqual(status, 503)
        self.assertIn("Ollama is unavailable", message["error"])
        self.assertIn("ollama pull mock", message["error"])


if __name__ == "__main__":
    unittest.main()
