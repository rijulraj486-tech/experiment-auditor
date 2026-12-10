# Study Guide: tracing one claim through Experiment Auditor

This guide first traces the imported measured-data example, then the bundled synthetic demo. The original development fixtures and historical v1 benchmark remain synthetic.

## Trace an imported measured-data claim

The reproducible example trains on the bundled UCI Wine Quality red subset and writes `data/measured_wine_runs.csv`. Its derived claim is:

> Did AlcoholOLS reduce test RMSE by exactly 14.53% compared with TrainingMean?

The end-to-end CLI command is:

```sh
python3 scripts/reproduce_wine_example.py
python3 import_cli.py --runs data/measured_wine_runs.csv \
  --claim "Did AlcoholOLS reduce test RMSE by exactly 14.53% compared with TrainingMean?" \
  --workflow fixed --agent qwen3:1.7b --yes \
  --export-json data/measured_wine_audit.json \
  --export-html data/measured_wine_audit.html
```

Follow the input and output through these functions and files:

1. `scripts/reproduce_wine_example.py` verifies the SHA-256 of `data/uci_wine_quality/winequality-red.csv`, makes a seed-2026 fixed 80/20 split, trains a train-mean predictor and a one-feature OLS model using training rows, and calculates test RMSE from their predictions. It writes `WINE-B01` at **0.794796808904** and `WINE-C01` at **0.679301092456** in `data/measured_wine_runs.csv`.
2. `import_cli.main()` reads the supplied CSV bytes and calls `prepare_import()` in `project_import.py`. `parse_runs_csv()` maps the required headers, validates each row and measurement, and computes the run-file fingerprint. The CLI prints the preview before activation; `--yes` skips only the confirmation prompt. It builds an isolated project object and does not alter `data/runs.csv` or `data/notes.json`.
3. `run_claim_workflow(..., mode="fixed")` in `auditor.py` calls `evaluate_claim()`. `extract_claim()` asks Ollama to extract `TrainingMean`, `AlcoholOLS`, `14.53`, and the explicit `test` split. `ground_review_reference()` finds no review title, and `find_runs()` retrieves only the two rows from the imported project.
4. `fixed_workflow()` calls `compare()` directly. The dataset, test split, row-partition ID, RMSE metric, `quality_point` unit, and `row_mean` aggregation match, so the rows are comparable. `compare()` calculates **14.5315%** from the stored 12-decimal RMSE records. The exact claim is **14.53%**, so the result is **contradicted**. The full raw reduction is recorded in `data/measured_wine_manifest.json`.
5. `build_audit_report()` in `reporting.py` records the original question, calculation, comparable fields, cited rows, workflow/model tag, and the SHA-256 fingerprint for `measured_wine_runs.csv`. `render_html_report()` escapes imported text and produces a standalone HTML document. `import_cli.py` writes `data/measured_wine_audit.json` and `data/measured_wine_audit.html`; both remain readable after the command exits.

The measured percentage is **14.53147712146265273148626174%** before display rounding. Rounding it half up to 14.53 and then calling it an *exact* reduction changes the truth of the claim. The current verifier has no rounding tolerance: it compares exact decimals. See `data/measured_wine_manifest.json` for the seed, split procedure, checksums, algorithms, predictions-to-RMSE measurements, and expected verdict.

The reviewer UI follows the same workflow. Its `ProjectStore` in `web_app.py` holds imported rows and notes separately by project ID; `format_result()` attaches the JSON and self-contained HTML report to the response. Select **Fixed** to use `fixed_workflow()` or **Agent** to use `agent()`; the report labels that mode and model tag.

## Trace the bundled synthetic claim

Start with this question in the reviewer or CLI:

> In the release review, did Candidate reduce RMSE by exactly 20% compared with Baseline?

The CLI form is:

```sh
python3 auditor.py --claim "In the release review, did Candidate reduce RMSE by exactly 20% compared with Baseline?" --agent qwen3:1.7b --explain --debug-explain
```

The reviewer in `web_app.py` calls the same `run_claim_workflow()` function as this CLI path. The workflow in `auditor.py` follows these steps.

1. **Extract the claim.** `evaluate_claim()` calls `extract_claim()`, which sends the question to Ollama using the schema in `choose_claim()`. The LLM proposes the baseline and candidate model names, claimed percentage, and any explicitly named split. Python parses the percentage as `Decimal` and rejects missing or malformed fields.
2. **Ground the review phrase.** `ground_review_reference()` checks the user's words against full titles in `data/notes.json`. Here, “release review” matches title **Release Review**, passage **N01**. The note supplies the `test` split. Python does this grounding from the claim text, so a model generated title alone cannot trigger a lookup.
3. **Retrieve the run rows.** `find_runs()` searches `data/runs.csv` for `Baseline` and `Candidate` on `test`. It returns **B01** and **C01**. `evaluate_claim()` checks whether either side is missing or has multiple matches before comparison.
4. **Let the agent choose its tools.** `agent()` sends the resolved IDs and percentage to the LLM and offers `inspect_baseline`, `inspect_candidate`, `compare`, and `stop`. When it chooses an inspection, Python returns the requested row. Its decisions and returned values are kept in `audit.tool_trace`; the list of chosen actions remains in `audit.trace`.
5. **Verify the verdict in Python.** The LLM does not calculate the final answer. `compare()` checks that dataset, split, trajectory set, metric, unit, and aggregation match. It parses the two RMSE values as `Decimal`, calculates `100 × (10 − 8) / 10`, and compares the exact result, 20%, to the claim. The verdict is `supported`.
6. **Prepare a reviewer explanation.** `build_explanation_record()` collects only the verified run values and the passage used for the split. The LLM proposes structured explanation fields. `validate_explanation()` checks IDs and percentages against that record before `render_explanation()` creates the sentence. If the LLM is unavailable or returns a bad citation/value, `_fallback_explanation()` formats a factual explanation from the same verified evidence.

In the web page, `format_result()` in `web_app.py` selects the actual run rows, note passages, verdict, explanation source, and tool trace for display. The browser does not recompute the audit.

## What the LLM decides and what Python verifies

| LLM proposes | Python controls |
| --- | --- |
| Claim fields such as model names, percentage, and explicit split | Field validation, numeric parsing, and review-title grounding against the user's question |
| Whether to inspect a run, compare, or stop | Exact run lookup and ambiguity/missing-evidence handling |
| Structured explanation fields | Run and passage citation checks, exact percentage validation, and final explanation wording |

This split is useful for studying agentic behavior: the model chooses a sequence of allowed actions, while Python owns retrieval and arithmetic rules that must stay consistent. The direct comparison baseline uses the same claim extraction and retrieval, then calls `compare()` once without asking the LLM to choose actions.

## Debugging case study: unexpected review lookup

The original six-case development run scored **4/6 outcomes, 3/6 evidence checks, 6/6 comparison-behavior checks, and 3/6 complete cases**. Three failures involved review retrieval:

- **Case 1:** The question explicitly said `test` but did not name a review. The result incorrectly cited note **N01**.
- **Case 4:** “Did Candidate reduce RMSE…?” named no split or review, so the correct result was ambiguity between **C01** and **V01**. It instead failed a review lookup.
- **Case 6:** The question named an unknown candidate model and `test`; the correct result was run lookup failure with **B01** as the available baseline. It instead failed a review lookup.

The model's `note_reference` output had been trusted without checking whether the title occurred in the question. That let an invented reference short-circuit normal run retrieval. The fix added `ground_review_reference()` in `auditor.py`: known titles must occur as complete phrases in the question, and an unknown name such as “unknown review” is retained only when phrased as an explicit review title. “Please review Candidate's result” is treated as a verb and produces no title reference.

Rerunning the **same six questions** produced **6/6 outcome checks, 6/6 evidence checks, 6/6 comparison checks, and 6/6 overall**, with no unscored cases. Case 1 now uses only the explicit test run rows; case 4 asks for clarification; case 6 correctly reports the missing run. See the measured times and held-out evaluation in `README.md` and the detailed run output from `evaluate.py`.

## Experiments to try

1. Change the 20% claim to 30% and trace the exact percentage check.
2. Remove `test` from the question and see `find_runs()` return multiple candidate rows.
3. Ask for a `validation` result “in the release review” and observe the split conflict before `compare()` runs.
4. In a test fixture, change one candidate unit and verify that `compare()` returns insufficient evidence.
5. Make the explanation chooser return a wrong run ID in a unit test; `validate_explanation()` should reject it and the factual fallback should cite the actual run.

Run the offline suite with `python3 -m unittest discover -v`. For the six development claims use `python3 evaluate.py --claims --agent qwen3:1.7b`. For the frozen held-out run use `python3 benchmark.py --agent qwen3:1.7b --resume`; it writes checkpoints after each strategy result so it can continue after interruption.
