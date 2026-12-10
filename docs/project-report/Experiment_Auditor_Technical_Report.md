# Experiment Auditor — Technical Project Report

**Prepared for:** Rijul Raj V  
**Project version:** 2.0.0 (from `reporting.py`; no Git metadata or commit is available in this checkout)  
**Report date:** 8 December 2026  
**Verified local model tag:** `qwen3:1.7b`  
**Product scope:** local review of exact percentage-reduction claims against recorded experiment runs

## One-minute overview

Experiment Auditor helps an ML reviewer check a narrow but consequential release-review question: *do these two recorded RMSE runs show exactly the percentage reduction stated in this claim?* The reviewer brings a run CSV and, if needed, JSON passages from a review note. The app previews and validates the files, resolves the model names and split, checks that the two rows describe comparable measurements, calculates the percentage in Python, and exports a cited HTML or JSON report.

It is for engineers and reviewers who need a quick evidence check before accepting a performance statement. A verdict establishes what the supplied, recorded values imply when the comparison metadata match. It does not establish that the experiment was designed well, that the records are truthful, or that the observed difference is statistically or practically significant.

**Measured example:** on the bundled UCI Wine Quality red subset, the stored test RMSEs are 0.794796808904 for `TrainingMean` and 0.679301092456 for `AlcoholOLS`. Their reduction is 14.531477…%. The claim “exactly 14.53%” is therefore **contradicted** by the exact Decimal verifier.

**What it can do:** preview and validate run CSVs, use optional review notes to resolve the split, check exact RMSE claims in fixed or agent mode, and export reports with cited rows.

![Experiment Auditor starts in a local reviewer with the fixed workflow selected, an isolated demo project, CSV import, and a claim field.](images/report-crops/01-reviewer-start.png)

*Figure 1. Reviewer starting screen from the running v2 web app. The controls show the fixed workflow default, the preview-first CSV import, and the natural-language claim entry point.*

### Actual capabilities

- Import a CSV of RMSE run records and optional review-note JSON after row-level validation and a preview.
- Resolve a natural-language claim to baseline, candidate, exact percentage, optional split, and a grounded review title.
- Stop for missing or ambiguous evidence, conflicting split instructions, or incompatible run metadata.
- Use a fixed workflow by default or explicitly select the iterative agent workflow.
- Export a standalone HTML report or JSON record with citations, comparison fields, workflow details, and input fingerprints.

## 1. Problem, user, and what a verdict means

An experiment owner may say, “Candidate reduced test RMSE by exactly 20% compared with Baseline.” A reviewer needs to locate the right rows, make sure they refer to the same dataset, split, trajectory cohort, metric, unit, and aggregation, and verify the arithmetic. The evidence can be a run CSV plus review notes that identify which split a named review used. The decision is whether the percentage statement is supported by those recorded measurements, contradicted by them, or not verifiable from the available or comparable rows.

The implemented comparison is deliberately narrow. `compare()` in `auditor.py` accepts a pair of run IDs and a percentage, checks six comparison fields, parses RMSE values as `Decimal`, then evaluates the percentage-reduction relation. If `a` is the baseline and `b` the candidate, the displayed formula is:

```text
100 × (a − b) / a
```

The code checks exact equality by cross-multiplication: `100 × (a − b) == claimed_percentage × a`. It does not round to the number of decimal places shown in a report. The verdict can establish whether *these stored numbers, with these matching metadata, satisfy this exact arithmetic claim*. It cannot validate the data-generation process, training procedure, evaluation leakage, uncertainty, statistical significance, or generalization beyond the supplied experiment.

Current comparisons are for RMSE only. Missing runs, invalid values, a zero baseline, or mismatched metadata produce insufficient evidence or a pre-comparison resolution outcome. Multiple candidate rows produce an ambiguity that asks for more detail instead of silently selecting a run.

## 2. Architecture and implementation path

The interface is a local Python HTTP server. The user can start from the bundled synthetic demo or prepare an isolated project from CSV and optional notes. Claim extraction is model-assisted; title grounding, retrieval, ambiguity handling, comparison, explanation validation, report assembly, and HTML escaping are Python responsibilities.

```mermaid
flowchart LR
    A[Run CSV + optional review-note JSON] --> B[prepare_import / parse and validate]
    B --> C[Preview; activate isolated project]
    C --> D[ProjectStore rows and passages]
    Q[Reviewer question] --> E[Ollama structured claim extraction]
    E --> F[Python schema checks; Decimal; ground review title]
    D --> G[Retrieve note passages and run rows]
    F --> G
    G -->|missing, ambiguous, or split conflict| H[Clarification or stop; no comparison]
    G -->|one baseline and one candidate| I{Workflow choice}
    I -->|default fixed| J[fixed_workflow calls compare]
    I -->|agent mode| K[LLM selects inspect, compare, or stop]
    K -->|inspect rows| K
    K -->|compare| L[Python compare verifier]
    J --> L
    L --> M[Verified verdict and calculation]
    M --> N[Build evidence record; request explanation fields]
    N --> O{Python validates explanation}
    O -->|valid| P[Render explanation]
    O -->|invalid or unavailable| R[Factual Python fallback]
    P --> S[JSON and standalone HTML report]
    R --> S
```

| Stage | Source implementation | Responsibility |
|---|---|---|
| Web reviewer | `web_app.py`: `PAGE`, `ProjectStore`, `make_handler()`, `format_result()` | Local form, preview/activation and audit endpoints, per-project isolation, UI results. The server binds to `127.0.0.1` by default. |
| Import | `project_import.py`: `parse_runs_csv()`, `parse_notes_json()`, `prepare_import()` | Header aliases, field and value checks, unique IDs, warnings, row messages, and SHA-256 fingerprints. A preview must be valid before activation. |
| Claim extraction | `auditor.py`: `choose_claim()`, `extract_claim()` | Ask Ollama for structured model names, percentage, split and optional note reference; validate keys and values and parse the percentage as `Decimal`. |
| Grounding and retrieval | `ground_review_reference()`, `find_note_passages()`, `find_runs()`, `evaluate_claim()` in `auditor.py` | Ground a named review in the user’s words, select exact-title note passages and model/split run rows, then detect missing, ambiguous, or conflicting evidence. |
| Workflow | `fixed_workflow()`, `agent()`, `run_claim_workflow()` in `auditor.py` | Fixed mode calls the verifier once. Agent mode asks the model to choose among inspection, comparison, or stopping actions. Both share claim resolution. |
| Numerical verifier | `compare()` in `auditor.py` | Confirm comparable fields and calculate/compare exact percentage values with `Decimal`. The LLM does not determine the verdict. |
| Explanation and fallback | `build_explanation_record()`, `choose_explanation()`, `validate_explanation()`, `render_explanation()`, `_fallback_explanation()` | Build from verified rows; accept a model proposal only when IDs, passage and numbers match; otherwise format a factual fallback. |
| Export | `reporting.py`: `build_audit_report()`, `render_html_report()`; `import_cli.py` | Create schema-versioned JSON and self-contained HTML with citations, trace, workflow/model tag, comparison basis, explanation source, and input fingerprints. Imported text is HTML-escaped. |

The shortest application entry points are `python3 web_app.py --agent qwen3:1.7b` for the local reviewer, `python3 auditor.py --claim ... --agent qwen3:1.7b` for the bundled CLI, and `python3 import_cli.py ...` for preview-first import, audit, and export. `scripts/reproduce_wine_example.py` recreates the measured-data example; `evaluate.py` scores the six development cases; `benchmark.py` runs the frozen held-out v1 set.

## 3. Model, tools, and data

### Local model behavior

The project’s configured and verified Ollama model tag is **`qwen3:1.7b`**. The Python client sends requests to Ollama’s local chat endpoint at `http://127.0.0.1:11434/api/chat`. The model is already pretrained and runs locally through Ollama; this repository does not train or fine-tune it.

For claim extraction, the model receives a system instruction, the reviewer’s question, and a JSON schema. Requests use non-streaming responses and `temperature: 0`; Ollama returns `message.content`, which Python JSON-decodes. The model proposes the baseline model name, candidate model name, percentage as written, an explicitly named split or null, and a review reference or null. Python checks the returned object’s allowed and required keys, types, model names, and finite numeric percentage. It parses the number with `Decimal`; Python separately grounds the review title against the claim text so a model-invented note cannot hijack retrieval.

In agent mode, after Python resolves a unique pair of rows, the model receives the claim context, allowed next actions, and each inspected row that Python returns. It chooses one action from `inspect_baseline`, `inspect_candidate`, `compare`, or `stop`. Python checks that action against the offered list and executes the corresponding operation. If the selected action is `compare`, Python runs the same deterministic `compare()` function used by fixed mode. If it is `stop`, the result is an abstention before comparison.

For a reviewer explanation, the model receives a compact record derived from the resolved rows and any note used. It returns structured citation and number fields, not unrestricted authority over the evidence. `validate_explanation()` checks those fields against the record. A bad or unavailable explanation proposal falls back to a factual Python template. Claim extraction itself still requires the local model.

### Languages, libraries, runtimes, test tools, and sources

| Item | Use in this project or report |
|---|---|
| Python 3 (stdlib) | Claim workflow, local HTTP server, CSV/JSON import validation, exact `Decimal` arithmetic, report generation, CLI and benchmark. The report-preparation machine had Python 3.13.9. The application uses no third-party Python package. |
| HTML, CSS, JavaScript | The single-page local reviewer in `web_app.py`; JavaScript submits import/audit requests and renders returned evidence without recomputing the verdict. |
| Ollama 0.40.21 + `qwen3:1.7b` | Local inference for claim extraction, optional action selection, and structured explanation. The tag was present in `ollama list` during verification. |
| Python `unittest` | Offline tests for arithmetic, resolution, import validation, explanation fallback, reporting, benchmark scoring and web API behavior. |
| CSV and JSON fixtures | Bundled demo, run template, review notes, development cases, benchmark data/labels, measured run manifest, and exported report records. |
| UCI Wine Quality red subset | Attributed measured-data demonstration source; 1,599 rows, CC BY 4.0. The original CSV checksum and attribution are recorded alongside it. |
| Synthetic DemoDrive and held-out v1 records | Small development fixture and 30-claim workflow benchmark. These are synthetic, not measurements of real systems. |
| Chrome 158, Node 24, ReportLab, Pillow | Report-preparation tools only: local headless Chrome and CDP for real interface captures, ReportLab for the searchable PDF, and Pillow for figure crops. They are not runtime dependencies of Experiment Auditor. |

### Input and output data

Run CSVs require nine fields: run ID, model, dataset, split, trajectory/cohort identifier, metric, unit, aggregation, and numeric value. Header aliases are supported; duplicate IDs, missing values, invalid measurements, and ambiguous aliases are reported before activation. Extra columns are ignored with a warning. Optional notes are a JSON list with unique passage IDs, titles, text and optional split.

The bundled `data/runs.csv` and `data/notes.json` are the small synthetic DemoDrive example. `data/benchmark_runs.csv`, `data/benchmark_notes.json`, and the frozen `data/benchmark_cases.json` make up the historical synthetic benchmark. `data/measured_wine_runs.csv` and its manifest hold the reproducible measured-data records. The Wine CSV attribution is in `data/uci_wine_quality/ATTRIBUTION.md`.

## 4. GenAI and agentic behavior

### A real agent trace

I ran the local reviewer CLI against the bundled DemoDrive evidence with this question:

> In the release review, did Candidate reduce RMSE by exactly 20% compared with Baseline?

The live trace on `qwen3:1.7b` extracted `Baseline`, `Candidate`, `20`, and `Release Review`. Python matched that title to note `N01`, which supplies the `test` split, then retrieved baseline `B01` and candidate `C01`. The model selected the actions `inspect_candidate`, `inspect_baseline`, and `compare`, in that order. Python returned the requested records for the first two actions. For the final action, Python called `compare()` on baseline RMSE 10 and candidate RMSE 8. Its formula yielded 20%, and the Python verifier returned **supported**. The model proposed an explanation; Python validated its IDs and values against the evidence before rendering it.

That division of work matters: the LLM interpreted a sentence and selected allowed actions. Python selected the actual records, determined whether the evidence was sufficient, executed the exact comparison, and determined the verdict.

### Why fixed mode is the default

Fixed mode uses the same extraction, review grounding, run retrieval and ambiguity checks, then calls `compare()` directly. It removes the model’s additional choice about whether to continue after retrieving evidence. The web UI starts with **Fixed (recommended)** selected. Agent mode is available for inspecting and studying multi-step action selection; it changes the sequence, not the comparison rules. The benchmark below shows why this implementation defaults to fixed mode: on the historical v1 set, the agent sometimes retrieved correct records and then stopped before invoking the verifier.

## 5. Reproducible imported-data walkthrough: UCI Wine Quality

This walkthrough follows a real import, live Ollama audit, and export. `scripts/reproduce_wine_example.py` checks the bundled red-wine CSV checksum, fixes a seed-2026 80/20 split by ranking row indices with SHA-256, and calculates two test RMSE values from 320 held-out rows. The remaining 1,279 rows are used for fitting. `TrainingMean` predicts the training target mean; `AlcoholOLS` fits one-feature ordinary least squares on training alcohol values. This is a simple path demonstration, not a research claim about wine prediction.

The reviewer asks:

> Did AlcoholOLS reduce test RMSE by exactly 14.53% compared with TrainingMean?

The imported rows are `WINE-B01` (`TrainingMean`) at **0.794796808904** and `WINE-C01` (`AlcoholOLS`) at **0.679301092456**. Both identify the same UCI red-wine snapshot, test split, seed-2026 row partition, RMSE metric, `quality_point` unit and `row_mean` aggregation. The live preview validated two rows and no review notes. The live fixed audit cited both row IDs and exported JSON and self-contained HTML reports.

The raw reduction from the stored values is:

```text
100 × (0.794796808904 − 0.679301092456) / 0.794796808904
= 14.531477121462652731486261744947…%
```

The report formats this as **14.5315%** for display. The reproduction script rounds the quotient half up to two decimal places to create the illustrative claim **14.53%**. The verifier does not use that display rounding when it decides the result. It checks exact Decimal equality by cross-multiplication:

```text
100 × (old − new) = 11.549571644800
14.53 × old      = 11.54839763337512
```

Those values differ, so “exactly 14.53%” is **contradicted**. A two-decimal displayed estimate can read 14.53%; that does not make 14.53% the exact reduction. The audit has no tolerance or rounded-claim mode. The precise stored-value calculation and expected exact result are documented in `data/measured_wine_manifest.json`.

![The CSV import preview maps the measured run columns and shows that two rows are ready to activate.](images/report-crops/02-csv-import-preview.png)

*Figure 2. Import preview before activation. It shows the accepted column map, row count, validation state, and isolated-project activation control.*

![The scrollable import preview shows both measured run records and their values before activation.](images/report-crops/02a-csv-preview-sample-rows.png)

*Figure 3. The same preview scrolled to its sample records, so the reviewer can check both run IDs, model labels, metadata and values before activation.*

![The completed UCI Wine Quality audit shows the contradicted verdict, exact displayed calculation, and cited run rows.](images/report-crops/03-completed-audit.png)

*Figure 4. Completed fixed-workflow audit. The result card, extracted fields, and the two cited source rows are visible in the running interface.*

![The expanded tool trace shows Python's compare input, returned verdict, and calculation.](images/report-crops/04-expanded-trace.png)

*Figure 5. Expanded report trace from the measured-data audit. The selected operation is `compare`; its output cites both run IDs and the contradicted result.*

## 6. Evaluation: separate evidence sets

The repository contains three different kinds of evaluation evidence. The six development claims are a small regression set. The 30-claim benchmark is a frozen **historical v1** measurement over synthetic fixtures. The 46 unit and API tests exercise code behavior; they are not 46 model-evaluation questions. The live smoke tests during this report preparation are two representative end-to-end paths and are not benchmark scores.

### Offline tests run for this report

`python3 -m unittest discover -v` completed on 8 December 2026: **46 tests passed, 0 failed**. They cover exact comparisons and invalid values; claim, run and note resolution; import aliases and row-level errors; failed-preview behavior and project isolation; explanation validation/fallback; report fingerprints and HTML escaping; and web preview, activation and audit API paths. These are offline tests; they do not require Ollama for the whole suite.

### Live smoke tests run for this report

| Workflow | Data and operation exercised | Observed result |
|---|---|---|
| Fixed | `import_cli.py` previewed `data/measured_wine_runs.csv`, activated an isolated two-row project, used local Ollama for extraction and explanation, compared the rows and wrote JSON/HTML exports to `/tmp`. | `contradicted`; calculation displayed 14.5315% against the exact 14.53% claim; evidence `WINE-B01` and `WINE-C01`. |
| Agent | `auditor.py` claim path on bundled DemoDrive; local extraction, note grounding, run lookup, two row inspections, comparison and explanation validation. | `supported`; trace `inspect_candidate → inspect_baseline → compare`; Python's `compare()` returned 20.0000% from 10 and 8. |
| Reviewer interface | Local `web_app.py`, running Chrome capture session, actual import-preview controls and fixed audit interaction using the bundled measured CSV. | Preview reported 2 rows and 0 notes ready to activate; completed UI showed `contradicted`, values, citations and trace. Captures are in `docs/project-report/images/`. |

The live exports were written outside the repository so the saved project artifacts were not overwritten. No PDF-paper ingestion or audit workflow is present in the repository sources; the implemented user import is run CSV plus optional review-note JSON. No PDF paper audit is claimed or described as working.

### Recorded six-case development regression set

The saved report figures in `README.md` and `STUDY_GUIDE.md` describe earlier `qwen3:1.7b` runs of the same six questions in `data/claim_cases.json`. They were reviewed but not rerun for this report.

| Check | Before review-grounding fix | After fix |
|---|---:|---:|
| Outcome checks | 4/6 | 6/6 |
| Evidence ID checks | 3/6 | 6/6 |
| Comparison behavior | 6/6 | 6/6 |
| All checks | 3/6 | 6/6 |
| Unscored cases | 0/6 | 0/6 |
| Recorded total elapsed time | 152.4 s | 144.9 s |

The set tests supported, contradicted, ambiguous, split-conflict, unknown-review and missing-run cases. The recorded before/after times are historical totals and vary with local inference; they are not latency guarantees.

### Frozen held-out v1 benchmark (historical)

`data/benchmark_results.json` records 30 labeled claims across synthetic HelioMini, RiverToy and OrbitToy tables using `qwen3:1.7b`. The expected labels are stored separately in `data/benchmark_cases.json`; the saved label-file SHA-256 is `96e14c9ee25a3a459cda182f08d8d30e40755d8d260e1603923d2b067ae24233`. All 30 claims completed for both workflows, and the artifact records zero unscored errors. Both workflows receive the same extracted fields and the same retrieval; fixed calls the verifier directly, while agent asks the model whether to inspect, compare or stop.

| Workflow | Outcome accuracy | Evidence IDs correct | Unsupported claims accepted | Abstentions | Unscored errors | Median latency |
|---|---:|---:|---:|---:|---:|---:|
| Agent | 18/30 | 30/30 | 0/21 | 27/30 | 0/30 | 17.6049 s (n=30) |
| Fixed | 30/30 | 30/30 | 0/21 | 18/30 | 0/30 | 8.23015 s (n=30) |

“Unsupported claims accepted” means a case labeled anything other than supported was returned as supported; the denominator is the 21 non-supported labels. “Abstentions” includes ambiguity, split conflict, missing run/review, insufficient evidence and agent-stopped results. Evidence correctness means exact matching of baseline IDs, candidate IDs and cited note passage IDs. Median latency includes shared claim extraction and excludes explanation generation.

On this set, the fixed path matched all labels and had the lower median latency. The agent found the expected evidence in all 30 cases and accepted no unsupported claim, but it stopped before comparison on 12 claims. That produced 12 outcome errors even though retrieval was correct. The agent’s action policy, not arithmetic, was the observed failure. These figures describe this frozen v1 benchmark only; they do not predict performance on other organizations’ experiments or on v2 imports.

## 7. Engineering lesson, limitations, and next work

### Observed failure and fix: unexpected review lookups

The earlier six-case run exposed three review-resolution failures. In one case the user explicitly wrote `test` but named no review, yet the model’s invented review reference caused note `N01` to be cited. In another, a question with no split was supposed to remain ambiguous between `C01` and `V01` but instead failed a review lookup. In a third, an unknown candidate on the test split should have produced a missing-run result with `B01` as available evidence, but again review lookup short-circuited the expected result.

The diagnosis recorded in `STUDY_GUIDE.md` is that the model’s `note_reference` was trusted without verifying that a title appeared in the reviewer’s words. The code now uses `ground_review_reference()` to match known titles as complete phrases and preserves unknown titles only when the claim explicitly phrases them as review names. This lets normal run lookup continue when a title is not actually present and still reports an explicitly named unknown review clearly. The same six cases then scored 6/6 outcome, 6/6 evidence, 6/6 comparison-behavior and 6/6 overall, with no unscored case. Tests cover invented references, explicit unknown reviews, title matching and split conflicts.

### Limitations

- The auditor currently checks exact percentage reductions in RMSE only. It requires exact agreement on dataset, split, trajectories, metric, unit and aggregation; it has no tolerance or rounded-claim policy.
- A verdict relies on the imported run records. It does not inspect a training paper or verify the provenance or correctness of those records.
- The local model interprets natural-language claims; extraction can be wrong or variable, and local inference can be slow. Claim extraction requires Ollama. The factual fallback protects explanation fields after a result is resolved, not claim extraction.
- Review lookup is based on exact known-title grounding and simple explicit-title patterns. Vague references to narrative documents can still require clarification.
- Imported project data is held in server memory for that session. Save the source files and export reports before stopping the local server.
- DemoDrive and the frozen v1 benchmark are synthetic. The Wine example is measured data, but its two simple regression baselines demonstrate the path rather than a representative scientific workload. Performance on other people’s experiments remains uncertain.

### Proposed future work

Evaluate with a broader, independently labeled set of real experiment reports and more varied schemas; add explicit rounded-percentage/tolerance policies; support additional metrics and aggregation semantics with metric-specific validation; preserve imported projects between sessions; and add a controlled audit path for papers only if paper ingestion, extraction and citation behavior can be validated end to end.

## 8. Reproduction and attribution

### Shortest setup and launch

The application uses Python’s standard library plus a local Ollama service. On a machine without the model, install Ollama and run:

```sh
ollama pull qwen3:1.7b
python3 -m unittest discover -v
python3 web_app.py --agent qwen3:1.7b
```

Open `http://127.0.0.1:8000`. In another terminal, the bundled direct audit is:

```sh
python3 auditor.py --claim "Did Candidate reduce test RMSE by exactly 20% compared with Baseline?" \
  --agent qwen3:1.7b --explain
```

### Reproduce the measured-data demo

```sh
python3 scripts/reproduce_wine_example.py
python3 import_cli.py --runs data/measured_wine_runs.csv \
  --claim "Did AlcoholOLS reduce test RMSE by exactly 14.53% compared with TrainingMean?" \
  --workflow fixed --agent qwen3:1.7b --yes \
  --export-json /tmp/wine-audit.json --export-html /tmp/wine-audit.html
```

The first command verifies the source checksum and rewrites the measured CSV, claim text and manifest. The second previews and validates the CSV, activates an isolated project, performs a live fixed audit, and exports reports. Omit `--yes` to require an interactive activation confirmation. Use relative repository paths instead of `/tmp` if you intentionally want persistent exports.

For the six saved development questions, use `python3 evaluate.py --claims --agent qwen3:1.7b`. For the historical held-out benchmark, use `python3 benchmark.py --agent qwen3:1.7b --resume`; it verifies the frozen label hash and resumes checkpoints. These commands rerun local inference and can take minutes. They were not run during this report preparation; their reported figures above are the saved results. The offline suite and representative live fixed and agent audits were run during report preparation. The web reviewer was launched and exercised to produce the five UI captures.

### Data and tool credits

The measured example uses the red subset from **P. Cortez, A. Cerdeira, F. Almeida, T. Matos and J. Reis (2009), “Wine Quality,” UCI Machine Learning Repository, DOI 10.24432/C56S3T**. UCI lists the dataset under CC BY 4.0. The raw CSV and original dataset notes are included in `data/uci_wine_quality/`, with attribution and checksum in `data/uci_wine_quality/ATTRIBUTION.md`. Dataset record: <https://archive.ics.uci.edu/dataset/186/wine%2Bquality>. License: <https://creativecommons.org/licenses/by/4.0/>.

The LLM runtime is [Ollama](https://ollama.com/) and the configured model tag is `qwen3:1.7b`, listed in the [Ollama Qwen3 library](https://ollama.com/library/qwen3); the upstream model family is maintained by the [Qwen team](https://github.com/QwenLM/Qwen3). The app’s Python and browser implementation has no non-standard-library runtime dependency. The source of the synthetic development and benchmark fixtures is the repository’s own `data/` fixtures; they are labeled synthetic in the project documentation.

## Evidence inspected and report-preparation notes

The report was grounded in `README.md`, `STUDY_GUIDE.md`, source modules (`auditor.py`, `project_import.py`, `web_app.py`, `import_cli.py`, `reporting.py`, `evaluate.py`, `benchmark.py`), all test modules, data templates, benchmark fixtures/results and the measured Wine manifest and saved audit. Version **2.0.0** is verified in the application and report code. This checkout has no `.git` repository, so no commit or tag could be stated.

The local Ollama model tag was present; the reviewer returned health version 2.0.0. During preparation I ran all 46 offline tests, the measured CSV import → fixed audit → JSON/HTML export path, a DemoDrive agent audit, and the local reviewer interface. I did not rerun the saved six-case regression batch or the 30-case v1 benchmark. The repository contains no paper-PDF audit implementation to exercise.
