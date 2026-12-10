"""Compare the Ollama agent with direct comparison on frozen synthetic claims."""
import argparse
import hashlib
import json
import os
import statistics
import tempfile
import time
from pathlib import Path
from urllib.error import URLError

from auditor import agent, compare, extract_claim, load_notes, load_runs, run_claim_workflow

ROOT = Path(__file__).parent
RUNS_PATH = ROOT / "data" / "benchmark_runs.csv"
NOTES_PATH = ROOT / "data" / "benchmark_notes.json"
CASES_PATH = ROOT / "data" / "benchmark_cases.json"
DEFAULT_OUTPUT = ROOT / "data" / "benchmark_results.json"
ABSTENTION_OUTCOMES = {
    "ambiguous", "unresolved", "split conflict", "review lookup failed",
    "run lookup failed", "insufficient evidence", "agent abstained",
}


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def actual_outcome(result):
    status = result["status"]
    if status == "resolved":
        return result.get("audit", {}).get("verdict", "agent abstained")
    return {
        "split_conflict": "split conflict",
        "ambiguous": "ambiguous",
        "unresolved": "unresolved",
        "review_not_found": "review lookup failed",
        "not_found": "run lookup failed",
    }.get(status, status)


def actual_evidence(result):
    if result["status"] == "resolved":
        baseline_ids = [result["baseline_id"]]
        candidate_ids = [result["candidate_id"]]
    else:
        baseline_ids = [item["run_id"] for item in result.get("baseline_matches", [])]
        candidate_ids = [item["run_id"] for item in result.get("candidate_matches", [])]
    return {
        "baseline_run_ids": baseline_ids,
        "candidate_run_ids": candidate_ids,
        "passage_ids": [item["passage_id"] for item in result.get("note_matches", [])],
    }


def score_workflow(case, workflow, elapsed, error=None):
    if error is not None:
        return {
            "completed": False,
            "actual_outcome": "unscored",
            "actual_evidence": None,
            "comparison_ran": None,
            "outcome_correct": None,
            "evidence_correct": None,
            "elapsed_seconds": round(elapsed, 4),
            "error": f"{type(error).__name__}: {error}",
        }
    result = workflow["claim_result"]
    outcome = actual_outcome(result)
    evidence = actual_evidence(result)
    return {
        "completed": True,
        "actual_outcome": outcome,
        "actual_evidence": evidence,
        "comparison_ran": workflow["comparison_ran"],
        "outcome_correct": outcome == case["expected_outcome"],
        "evidence_correct": evidence == case["expected_evidence"],
        "elapsed_seconds": round(elapsed, 4),
        "error": None,
    }


def direct_compare(rows, baseline, candidate, percent, model):
    """Fixed workflow tool: one verified comparison after shared retrieval resolves."""
    result = compare(rows, baseline, candidate, percent)
    return {
        **result,
        "trace": ["compare"],
        "tool_trace": [{
            "action": "compare",
            "input": {"baseline_run_id": baseline,
                      "candidate_run_id": candidate,
                      "claimed_percentage": str(percent)},
            "output": result,
        }],
    }


def _replay_fields(fields):
    """Feed the same extraction to each workflow without a second model call."""
    return {
        "baseline_model": fields["baseline_model"],
        "candidate_model": fields["candidate_model"],
        "claimed_percentage": str(fields["percent"]),
        "split": fields["split"],
        "note_reference": fields["note_reference"],
    }


def _run_strategy(name, rows, notes, case, model, fields, extraction_seconds):
    started = time.perf_counter()
    callback = agent if name == "agent" else direct_compare
    try:
        workflow = run_claim_workflow(
            rows, notes, case["question"], model, explain=False,
            choose=lambda _model, _claim: _replay_fields(fields), run_agent=callback,
        )
        error = None
    except Exception as exc:  # Persist failures as unscored attempts for honest reporting.
        workflow = None
        error = exc
    elapsed = extraction_seconds + time.perf_counter() - started
    return score_workflow(case, workflow, elapsed, error)


def _unscored(case, error, elapsed):
    return score_workflow(case, None, elapsed, error)


def summarize(cases, entries):
    total = len(cases)
    report = {}
    for name in ("agent", "fixed"):
        pairs = [(case, entries[case["case_id"]][name]) for case in cases
                 if name in entries.get(case["case_id"], {})]
        scored = [score for _, score in pairs]
        completed_pairs = [(case, score) for case, score in pairs if score["completed"]]
        completed = [score for _, score in completed_pairs]
        eligible = [score for case, score in completed_pairs
                    if case["expected_outcome"] != "supported"]
        unsupported_accepted = sum(score["actual_outcome"] == "supported"
                                  for score in eligible)
        latencies = [score["elapsed_seconds"] for score in scored]
        report[name] = {
            "outcome_accuracy": {
                "correct": sum(score["outcome_correct"] is True for score in completed),
                "denominator": len(completed),
            },
            "evidence_correctness": {
                "correct": sum(score["evidence_correct"] is True for score in completed),
                "denominator": len(completed),
            },
            "unsupported_claims_accepted": {
                "accepted": unsupported_accepted,
                "denominator": len(eligible),
            },
            "abstentions": {
                "count": sum(score["actual_outcome"] in ABSTENTION_OUTCOMES
                             for score in completed),
                "denominator": len(completed),
                "outcomes": sorted(ABSTENTION_OUTCOMES),
            },
            "unscored_errors": {
                "count": sum(not score["completed"] for score in scored),
                "denominator": total,
            },
            "median_latency_seconds": statistics.median(latencies) if latencies else None,
            "latency_denominator": len(latencies),
        }
    return report


def write_checkpoint(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent,
                                     delete=False) as temporary:
        json.dump(payload, temporary, indent=2, sort_keys=True)
        temporary.write("\n")
        temporary_path = Path(temporary.name)
    os.replace(temporary_path, path)


def run_benchmark(model, output=DEFAULT_OUTPUT, resume=False, limit=None):
    rows = load_runs(RUNS_PATH)
    notes = load_notes(NOTES_PATH)
    with CASES_PATH.open(encoding="utf-8") as source:
        cases = json.load(source)
    if len(cases) < 30:
        raise ValueError("Held-out benchmark must contain at least 30 labeled claims")
    if len({case["case_id"] for case in cases}) != len(cases):
        raise ValueError("Benchmark case IDs must be unique")

    case_hash = sha256(CASES_PATH)
    if resume and output.exists():
        payload = json.loads(output.read_text(encoding="utf-8"))
        if payload.get("case_labels_sha256") != case_hash:
            raise ValueError("Cannot resume: benchmark labels changed since this checkpoint")
        if payload.get("model") != model:
            raise ValueError("Cannot resume with a different Ollama model")
        entries = payload.get("results", {})
    else:
        entries = {}
        payload = {
            "benchmark": "Experiment Auditor held-out synthetic claims v1",
            "model": model,
            "case_labels_sha256": case_hash,
            "run_data_sha256": sha256(RUNS_PATH),
            "note_data_sha256": sha256(NOTES_PATH),
            "results": entries,
        }

    selected_cases = cases[:limit] if limit is not None else cases
    for index, case in enumerate(selected_cases):
        case_id = case["case_id"]
        entries.setdefault(case_id, {})
        pending = [name for name in ("agent", "fixed")
                   if name not in entries[case_id] or not entries[case_id][name]["completed"]]
        if not pending:
            print(f"{case_id}: already complete (resume)", flush=True)
            continue

        started = time.perf_counter()
        try:
            # The auditor receives only case['question']; frozen labels stay here.
            fields = extract_claim(case["question"], model, notes=notes)
            extraction_seconds = time.perf_counter() - started
            for name in pending if index % 2 == 0 else reversed(pending):
                entries[case_id][name] = _run_strategy(
                    name, rows, notes, case, model, fields, extraction_seconds)
                print(f"{case_id} {name}: {entries[case_id][name]['actual_outcome']} "
                      f"({entries[case_id][name]['elapsed_seconds']:.2f}s)", flush=True)
                payload["results"] = entries
                payload["summary"] = summarize(cases, entries)
                write_checkpoint(output, payload)
        except Exception as exc:
            extraction_seconds = time.perf_counter() - started
            for name in pending:
                if name not in entries[case_id] or not entries[case_id][name]["completed"]:
                    entries[case_id][name] = _unscored(case, exc, extraction_seconds)
            print(f"{case_id}: extraction failed ({type(exc).__name__}: {exc})", flush=True)
            payload["results"] = entries
            payload["summary"] = summarize(cases, entries)
            write_checkpoint(output, payload)
            if isinstance(exc, URLError):
                break

    payload["results"] = entries
    payload["summary"] = summarize(cases, entries)
    payload["completed_cases"] = sum(
        all(name in entries.get(case["case_id"], {}) and
            entries[case["case_id"]][name]["completed"] for name in ("agent", "fixed"))
        for case in cases)
    payload["total_cases"] = len(cases)
    write_checkpoint(output, payload)
    print_summary(payload)
    return payload


def print_summary(payload):
    print(f"Benchmark: {payload['completed_cases']}/{payload['total_cases']} cases scored by both workflows")
    for name, title in (("agent", "Agent"), ("fixed", "Fixed workflow")):
        result = payload["summary"][name]
        outcome = result["outcome_accuracy"]
        evidence = result["evidence_correctness"]
        unsupported = result["unsupported_claims_accepted"]
        abstentions = result["abstentions"]
        errors = result["unscored_errors"]
        median = result["median_latency_seconds"]
        median_text = f"{median:.2f}s" if median is not None else "n/a"
        print(f"{title}: outcome {outcome['correct']}/{outcome['denominator']}; "
              f"evidence {evidence['correct']}/{evidence['denominator']}; "
              f"unsupported accepted {unsupported['accepted']}/{unsupported['denominator']}; "
              f"abstentions {abstentions['count']}/{abstentions['denominator']}; "
              f"unscored {errors['count']}/{errors['denominator']}; "
              f"median latency {median_text} (n={result['latency_denominator']})")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--agent", required=True, metavar="MODEL",
                        help="Ollama model tag, for example qwen3:1.7b")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--resume", action="store_true",
                        help="Resume completed strategy runs from --output")
    parser.add_argument("--limit", type=int,
                        help="Run only the first N cases (useful for a smoke run)")
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be at least 1")
    run_benchmark(args.agent, args.output, args.resume, args.limit)


if __name__ == "__main__":
    main()
