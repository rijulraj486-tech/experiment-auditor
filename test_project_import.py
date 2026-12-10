import json
import unittest

from project_import import parse_notes_json, parse_runs_csv, prepare_import


class ProjectImportValidationTests(unittest.TestCase):
    def test_alias_headers_are_mapped_and_same_model_split_is_warned(self):
        content = (
            "run id,model name,dataset name,data split,trajectory ids,metric name,"
            "metric unit,aggregation method,measurement,comment\n"
            "R1,Base,Study,test,A+B,RMSE,m,mean,10,first\n"
            "R2,Base,Study,test,A+B,RMSE,m,mean,9,second\n")
        result = parse_runs_csv(content)
        self.assertEqual(result["issues"], [])
        self.assertEqual(result["mapping"]["model"], "model name")
        self.assertEqual(result["rows"]["R1"]["value"], "10")
        self.assertEqual([item["code"] for item in result["warnings"]],
                         ["unused_column", "ambiguous_run_mapping", "ambiguous_run_mapping"])

    def test_duplicate_ids_blank_required_fields_and_bad_measurements_are_row_level(self):
        content = (
            "run_id,model,dataset,split,trajectories,metric,unit,aggregation,value\n"
            "R1,Base,Study,test,A,RMSE,m,mean,10\n"
            "R1,,Study,test,A,RMSE,m,mean,NaN\n")
        result = parse_runs_csv(content)
        self.assertTrue(result["issues"])
        issues = {(item["row"], item["field"], item["code"])
                  for item in result["issues"]}
        self.assertIn((2, "run_id", "duplicate_run_id"), issues)
        self.assertIn((3, "run_id", "duplicate_run_id"), issues)
        self.assertIn((3, "model", "missing_value"), issues)
        self.assertIn((3, "value", "invalid_measurement"), issues)

    def test_conflicting_aliases_are_an_ambiguous_header_mapping(self):
        content = ("run_id,model,model_name,dataset,split,trajectories,metric,unit,"
                   "aggregation,value\n")
        result = parse_runs_csv(content)
        issue = next(item for item in result["issues"] if item["code"] == "ambiguous_mapping")
        self.assertEqual(issue["row"], 1)
        self.assertEqual(issue["field"], "model")
        self.assertIn("Keep only one source column", issue["message"])

    def test_negative_measurement_and_missing_headers_are_rejected(self):
        result = parse_runs_csv("run_id,model,value\nR1,Base,-1\n")
        codes = {item["code"] for item in result["issues"]}
        self.assertIn("missing_column", codes)
        self.assertIn("invalid_measurement", codes)

    def test_notes_require_unique_ids_and_nonempty_passage_fields(self):
        notes = [
            {"passage_id": "N1", "title": "Review", "text": "Split is test."},
            {"passage_id": "N1", "title": "", "text": "Another passage."},
        ]
        result = parse_notes_json(json.dumps(notes))
        codes = {item["code"] for item in result["issues"]}
        self.assertIn("duplicate_passage_id", codes)
        self.assertIn("missing_value", codes)

    def test_supplied_empty_notes_file_is_not_treated_as_absent(self):
        result = parse_notes_json(b"")
        self.assertEqual(result["notes"], [])
        self.assertIn("invalid_json", {item["code"] for item in result["issues"]})

    def test_failed_import_keeps_fingerprints_and_has_no_activatable_data(self):
        preview = prepare_import(b"run_id,model,value\nR1,Base,nope\n", None,
                                "bad.csv", None)
        self.assertFalse(preview["valid"])
        self.assertEqual(preview["fingerprints"]["runs"]["filename"], "bad.csv")
        self.assertTrue(preview["issues"])


if __name__ == "__main__":
    unittest.main()
