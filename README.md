# Experiment Auditor v2

Experiment Auditor is a local ML release-review tool for checking exact percentage-reduction claims against experiment run records and review notes. It uses Python's standard library, Ollama, and `qwen3:1.7b`; no paid API or Python package is required. The bundled `DemoDrive` data and the held-out v1 benchmark remain synthetic. A separately attributed UCI Wine Quality example provides measured RMSE records.

## Setup on macOS

1. Install and open Ollama from [ollama.com/download](https://ollama.com/download).
2. In Terminal, download the local model once:

   ```sh
   ollama pull qwen3:1.7b
   ```

3. Open this folder in VS Code and run:

   ```sh
   python3 -m unittest discover -v
   python3 auditor.py --claim "Did Candidate reduce test RMSE by exactly 20% compared with Baseline?" --agent qwen3:1.7b --explain
   ```

The Python client talks to Ollama at `127.0.0.1:11434`. The reviewer app binds to `127.0.0.1` by default and is available only on your Mac.

## Five-minute reviewer walkthrough

Start the reviewer in Terminal:

```sh
python3 web_app.py --agent qwen3:1.7b
```

Open <http://127.0.0.1:8000>. The reviewer defaults to the fixed workflow. In the bundled demo project, select **Supported claim with explicit split**, click **Audit claim**, and expand the trace. The report labels the workflow and model, shows cited rows and any note passages, identifies model versus factual-fallback explanation, and offers downloadable HTML and JSON. The first local inference can take a little longer while Ollama loads the model.

To review your own results, click **Download run CSV template**, fill it with your records, optionally prepare review notes using `data/review_notes_template.json`, and choose the files under **Import evidence**. Read the preview and row-level messages, then activate the project. Imports create isolated projects and leave the demo intact. Select the imported project, enter a claim, and audit it. Download the reports before closing the app; they are standalone files. Press Ctrl+C in Terminal to stop the app.

Try these sample questions too:

```text
In the release review, did Candidate reduce RMSE by exactly 30% compared with Baseline?
Did Candidate reduce RMSE by exactly 20% compared with Baseline?
In the unknown review, did Candidate reduce RMSE by exactly 20% compared with Baseline?
```

They demonstrate a contradicted percentage, a clarification for an ambiguous split, and a named review that is absent from the notes.

## Commands

```sh
# Existing direct CLI audit
python3 auditor.py
python3 auditor.py --percent 30
python3 auditor.py --candidate V01

# Natural-language CLI, with a reviewer explanation
python3 auditor.py --claim "In the release review, did Candidate reduce RMSE by exactly 20% compared with Baseline?" --agent qwen3:1.7b --explain --debug-explain

# Local reviewer interface
python3 web_app.py --agent qwen3:1.7b

# Preview, confirm, audit, and export a user-supplied project from the CLI
python3 import_cli.py --runs ./my_runs.csv --notes ./my_notes.json \
  --claim "Did Candidate reduce test RMSE by exactly 20% compared with Baseline?" \
  --workflow fixed --agent qwen3:1.7b \
  --export-json ./audit.json --export-html ./audit.html

# Six unchanged development claims
python3 evaluate.py --claims --agent qwen3:1.7b

# Frozen held-out benchmark; checkpoints after every strategy/case
python3 benchmark.py --agent qwen3:1.7b --resume

# Offline test suite
python3 -m unittest discover -v
```

If the benchmark is interrupted, rerun the same `benchmark.py` command. It resumes from `data/benchmark_results.json`, checks the frozen label hash and model name, and retries unscored entries.

## Bring your own experiment

The downloadable CSV template is also saved as `data/run_template.csv`. It contains two example rows; replace them with your own records. The exact fields below are required. Header aliases are accepted as listed, but including two aliases for the same field is an ambiguous mapping error.

| Field | Meaning and accepted headers |
| --- | --- |
| `run_id` | Unique identifier; aliases `run id`, `runid`, `id` |
| `model` | Model or method label; alias `model name`, `model_name` |
| `dataset` | Dataset/experiment label; alias `dataset name`, `dataset_name` |
| `split` | Evaluation split, such as `test`; aliases `data split`, `data_split` |
| `trajectories` | Same cohort/group IDs for the comparison; aliases `trajectory ids`, `trajectory_ids`, `groups` |
| `metric` | Metric name; alias `metric name`, `metric_name`. Comparisons currently verify RMSE. |
| `unit` | Metric units; alias `metric unit`, `metric_unit` |
| `aggregation` | How rows were aggregated; aliases `aggregation method`, `aggregation_method` |
| `value` | Finite, non-negative numeric RMSE; aliases `measurement`, `score`, `rmse` |

Headers are case-insensitive. Duplicate run IDs, blank required cells, missing required columns, non-numeric/negative/infinite RMSE, and ambiguous header aliases block activation and report row/field-specific fixes. Extra columns are ignored with a warning. If one model has multiple runs on the same split, the preview warns that a natural-language claim may need more detail.

Optional review notes are a UTF-8 JSON list, as in `data/review_notes_template.json`. Each note requires non-empty `passage_id`, `title`, and `text`; `split` is optional. Passage IDs must be unique. A passage can supply the split or expose a conflict with the claim.

The web import API stores a preview separately and activates it only after validation succeeds and the reviewer clicks **Activate this project**. A bad preview never replaces the current project. Every imported project has its own run map and note list, so identical run IDs in two projects do not share records. Projects live in server memory for that app session; export reports before stopping the server.

The CLI follows the same preview-first rule. Without `--yes`, it displays the column mapping, row counts, warnings/errors, file fingerprints, and sample rows, then asks before proceeding. `--yes` skips only the prompt; it still prints the full preview before activation. A failed preview exits before auditing and does not modify the bundled demo fixtures.

## Portable audit reports

After each web audit, download `experiment-audit-report.html` and/or `experiment-audit-report.json`. The HTML report is self-contained and remains readable after the app closes. The JSON report includes the original claim, outcome and resolution status, next step, calculation/detail, cited run rows and note passages, workflow mode, model tag and model roles, actual tool trace, comparability fields, elapsed time, and SHA-256 fingerprints of the imported input files. The report marks whether its explanation came from the model or the factual fallback. Imported strings are escaped in HTML output.

CLI import reports are written to `audit-report.json` and `audit-report.html` by default, or to the paths selected with `--export-json` and `--export-html`. Reports use schema version 2.

## Reproducible measured-data example

The bundled example uses the **red wine** subset (1,599 records) of UCI's Wine Quality dataset. UCI documents the regression task, source paper and dataset fields, and licenses it CC BY 4.0; attribution and the original `winequality.names` accompany the CSV in `data/uci_wine_quality/` ([UCI dataset record](https://archive.ics.uci.edu/dataset/186/wine%2Bquality), [CC BY 4.0 terms](https://creativecommons.org/licenses/by/4.0/)). The raw CSV SHA-256 is `4a402cf041b025d4566d954c3b9ba8635a3a8a01e039005d97d6a710278cf05e`.

Reproduce the run records using Python's standard library only:

```sh
python3 scripts/reproduce_wine_example.py
```

The script verifies the dataset checksum, uses seed **2026**, ranks row indices by SHA-256 of `seed:index`, assigns the first 20% (320 rows) to test, and trains on the remaining 1,279 rows. `TrainingMean` predicts the training target mean. `AlcoholOLS` fits a one-feature ordinary least-squares line on training alcohol values. Both produce test predictions; RMSE is calculated from those predictions. The script writes `data/measured_wine_runs.csv`, `data/measured_wine_claim.txt`, and `data/measured_wine_manifest.json`.

Measured RMSE values are **0.794796808904** for `TrainingMean` and **0.679301092456** for `AlcoholOLS`; the reduction from those stored values is **14.53147712146265273148626174%**. The generated question rounds that reduction half up to two decimals and calls the rounded value an exact claim:

```text
Did AlcoholOLS reduce test RMSE by exactly 14.53% compared with TrainingMean?
```

The exact `Decimal` verifier correctly returns **contradicted**: 14.53% is not exactly 14.531477…%. RMSE records are written to 12 decimal places; `compare()` cross-multiplies those stored decimals and does not silently accept a rounded display. The report shows the stored values and calculated percentage. Treat a displayed rounded percentage as rounded in prose; do not restate it as an exact percentage.

Reproduce the full import → live audit → export path (the measured-data claim is expected to be contradicted):

```sh
python3 import_cli.py --runs data/measured_wine_runs.csv \
  --claim "Did AlcoholOLS reduce test RMSE by exactly 14.53% compared with TrainingMean?" \
  --workflow fixed --agent qwen3:1.7b --yes \
  --export-json data/measured_wine_audit.json \
  --export-html data/measured_wine_audit.html
```

The report outputs are generated artifacts. They may be regenerated with the command above.

## Version 2 verification

`python3 -m unittest discover -v` passes **46 tests**. The API journey tests cover a successful preview/activation, a malformed duplicate-ID import that cannot activate and leaves the prior project usable, two projects reusing the same run IDs, a valid comparison, an incompatible dataset comparison, report fingerprinting, and HTML escaping. The local Ollama CLI and local web API both completed the measured-data import → audit → report path with the expected `contradicted` result and WINE-B01/WINE-C01 citations. The CLI reports remain in `data/measured_wine_audit.json` and `data/measured_wine_audit.html` after the process exits.

The HTML/API behavior was exercised over localhost, including a live Ollama audit. No browser automation package or browser executable was available in the environment, so a graphical click-through was not performed; the browser-side button flow is covered by the API handlers and the app's rendered page is checked by HTTP tests.

## Measured results

### Development regression set

The six questions in `data/claim_cases.json` were not changed. With `qwen3:1.7b`, the recorded run improved as follows:

| Check | Before retrieval fix | After retrieval fix |
| --- | ---: | ---: |
| Outcome checks | 4/6 | 6/6 |
| Evidence checks | 3/6 | 6/6 |
| Comparison behavior | 6/6 | 6/6 |
| All checks | 3/6 | 6/6 |
| Unscored cases | 0/6 | 0/6 |

The before run took 152.4 seconds total; the after run took 144.9 seconds total. Individual timing varies with local inference. Regression details are in the `evaluate.py --claims` output.

### v1 historical held-out benchmark

The separate held-out set has 30 labeled questions over three clearly synthetic experiments: HelioMini, RiverToy, and OrbitToy. Labels were saved before the model run in `data/benchmark_cases.json`; the frozen file's SHA-256 is `96e14c9ee25a3a459cda182f08d8d30e40755d8d260e1603923d2b067ae24233`. The run data and review passages live in separate benchmark files. Only each question is sent into claim extraction; the evaluator keeps expected outcomes and evidence outside the workflow.

The completed live evaluation used `qwen3:1.7b`. All 30 questions were scored by both workflows, with no unscored errors:

| Workflow | Outcome accuracy | Evidence correctness | Unsupported claims accepted | Abstentions | Unscored errors | Median latency |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Agent | 18/30 | 30/30 | 0/21 | 27/30 | 0/30 | 17.60 s (n=30) |
| Fixed workflow | 30/30 | 30/30 | 0/21 | 18/30 | 0/30 | 8.23 s (n=30) |

“Unsupported claims accepted” counts gold outcomes other than `supported` that the system returned as `supported`; its denominator is the 21 non-supported labels. Abstentions include ambiguous, split-conflict, missing run/review, insufficient-evidence, and agent-stopped outcomes. Evidence correctness requires an exact match of the expected baseline IDs, candidate IDs, and note passage IDs.

The fixed workflow won on this set. It matched the label for every case and was faster at the median. The agent retrieved the expected evidence in all 30 cases and accepted no unsupported claims, but it chose `stop` before `compare` on 12 claims. That caused 12 outcome errors, including supported/contradicted claims and claims where comparison would have returned insufficient evidence. The fixed workflow avoids that action-choice failure by calling the same verifier directly after the shared resolution step. This result describes this small synthetic set and model, not a general agent-versus-workflow ranking.

These are historical **v1** measurements from before the v2 import/reporting work. The frozen per-case results and checkpoint metadata remain unchanged in `data/benchmark_results.json`.

For a fair comparison, the benchmark extracts each question once and passes the same structured claim fields through the same run and note retrieval. If retrieval resolves the evidence, the agent asks the model to choose among inspect, compare, and stop actions; the fixed workflow calls `compare()` directly once. Both paths use the same Python `compare()` verifier. Explanation generation is excluded from benchmark timing.

Metrics use these denominators:

- **Outcome accuracy:** correct labeled outcomes / completed claims.
- **Evidence correctness:** exact expected run and passage IDs / completed claims.
- **Unsupported claims accepted:** gold outcomes other than supported that produced a supported result / completed non-supported claims.
- **Abstentions:** ambiguous, split-conflict, missing run/review, insufficient-evidence, or agent-stopped outcomes / completed claims.
- **Unscored errors:** failed or unscored attempts / 30 claims.
- **Median latency:** median elapsed time per attempted question for each workflow. Both include the shared extraction time; explanation generation is excluded.

## Project map

- `auditor.py` contains exact arithmetic, structured claim extraction, review grounding, run retrieval, fixed/agent modes, explanation validation, and the shared `run_claim_workflow()` entry point.
- `web_app.py` provides the local reviewer interface, isolated project store, import preview, and exports.
- `project_import.py` validates user run CSVs and optional review-note JSON.
- `import_cli.py` previews an import, asks before activation, audits, and writes both reports.
- `reporting.py` builds JSON and self-contained HTML reports.
- `scripts/reproduce_wine_example.py` regenerates measured run rows from the bundled licensed dataset.
- `evaluate.py` scores the six development cases in `data/claim_cases.json`.
- `benchmark.py` runs and checkpoints the 30-case agent/fixed comparison.
- `data/runs.csv` and `data/notes.json` are the small demo fixture.
- `data/benchmark_runs.csv`, `data/benchmark_notes.json`, and `data/benchmark_cases.json` are the frozen held-out fixture and labels.
- `STUDY_GUIDE.md` walks through a user-imported claim from file to report.

## Your first exercise with Codex

Predict the verdict if two runs have identical values and trajectories but different units. Add a failing test first, then inspect the comparison guard. In VS Code, ask Codex:

> Read `auditor.py` and `test_auditor.py`. Coach me through writing a unit-mismatch test. Ask me to predict the result before showing code. Then help me trace a local agent call and explain which decisions Python and the LLM each make.

## Limitations

The bundled DemoDrive fixtures and v1 benchmark are synthetic. The UCI wine example is empirical data used only to demonstrate the import/audit/report path; the two simple models are not a research result or a useful wine-quality predictor. Imports and projects remain in memory only for the local server session, so keep source files and download reports before stopping it. Only RMSE comparisons are verified, and matching requires exact dataset, split, trajectories, metric, unit, and aggregation values. The project treats claim percentages as exact Decimal values; it has no tolerance or rounded-claim mode. Review-title grounding handles exact known titles and simple explicit phrases; arbitrary references may need clarification. Qwen extraction/action choices can vary and local inference can be slow. The 30-case benchmark measures v1 on three related synthetic table shapes, not v2 or broad real-world performance.
