import argparse
import json
import time
from decimal import Decimal
from urllib.error import URLError
from pathlib import Path

from auditor import (DATA, NOTES, agent, compare, load_notes, load_runs,
                     run_claim_workflow)

CLAIM_CASES = DATA.parent / "claim_cases.json"

cases = [
    {
        "label": "C01 at 20%",
        "baseline": "B01",
        "candidate": "C01",
        "percent": Decimal("20"),
        "expected": "supported",
    },
    {
        "label": "C01 at 30%",
        "baseline": "B01",
        "candidate": "C01",
        "percent": Decimal("30"),
        "expected": "contradicted",
    },
    {
        "label": "V01 at 30%",
        "baseline": "B01",
        "candidate": "V01",
        "percent": Decimal("30"),
        "expected": "insufficient evidence",
    },
]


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
    baseline_ids = []
    candidate_ids = []
    passage_ids = [item["passage_id"] for item in result.get("note_matches", [])]
    if result["status"] == "resolved":
        baseline_ids = [result["baseline_id"]]
        candidate_ids = [result["candidate_id"]]
    else:
        baseline_ids = [item["run_id"] for item in result.get("baseline_matches", [])]
        candidate_ids = [item["run_id"] for item in result.get("candidate_matches", [])]
    return {
        "baseline_run_ids": baseline_ids,
        "candidate_run_ids": candidate_ids,
        "passage_ids": passage_ids,
    }


def score_claim_case(case, workflow=None, connection_error=None):
    if connection_error is not None:
        return {
            "completed": False,
            "actual_outcome": "connection error (unscored)",
            "actual_evidence": None,
            "actual_compare_ran": None,
            "outcome_pass": None,
            "evidence_pass": None,
            "compare_pass": None,
            "handled_pass": None,
            "explanation_source": "not applicable",
            "elapsed": case.get("elapsed", 0),
            "error": str(connection_error),
        }

    result = workflow["claim_result"]
    observed_outcome = actual_outcome(result)
    observed_evidence = actual_evidence(result)
    observed_compare = workflow["comparison_ran"]
    outcome_pass = observed_outcome == case["expected_outcome"]
    evidence_pass = observed_evidence == case["expected_evidence"]
    compare_pass = observed_compare == case["expected_compare_ran"]
    explanation = workflow.get("explanation")
    source = explanation["source"] if explanation is not None else "not applicable"
    return {
        "completed": True,
        "actual_outcome": observed_outcome,
        "actual_evidence": observed_evidence,
        "actual_compare_ran": observed_compare,
        "outcome_pass": outcome_pass,
        "evidence_pass": evidence_pass,
        "compare_pass": compare_pass,
        "handled_pass": outcome_pass and evidence_pass and compare_pass,
        "explanation_source": source,
        "elapsed": case.get("elapsed", 0),
        "error": None,
    }


def _evidence_label(evidence, outcome):
    if evidence is None:
        return "unscored"
    candidate_label = "candidate options" if outcome == "ambiguous" else "candidate"
    return (f"baseline={evidence['baseline_run_ids']}; "
            f"{candidate_label}={evidence['candidate_run_ids']}; "
            f"passages={evidence['passage_ids']}")


def run_claim_evaluation(model):
    rows = load_runs(DATA)
    notes = load_notes(NOTES)
    with CLAIM_CASES.open(encoding="utf-8") as source:
        claim_cases = json.load(source)

    scored = []
    for case in claim_cases:
        started = time.perf_counter()
        try:
            # Only the question enters the workflow; expectations stay in the evaluator.
            workflow = run_claim_workflow(rows, notes, case["question"], model, explain=True)
            error = None
        except URLError as exc:
            workflow = None
            error = exc
        elapsed = time.perf_counter() - started
        case_with_time = {**case, "elapsed": elapsed}
        scored.append(score_claim_case(case_with_time, workflow, error))

    print("Case | Expected → actual outcome | Expected → actual evidence | Compare expected → actual | Explanation | Time")
    print("--- | --- | --- | --- | --- | ---:")
    for case, score in zip(claim_cases, scored):
        if score["completed"]:
            expected_evidence = _evidence_label(case["expected_evidence"],
                                                case["expected_outcome"])
            actual_evidence_label = _evidence_label(score["actual_evidence"],
                                                     score["actual_outcome"])
            outcome_status = "PASS" if score["outcome_pass"] else "FAIL"
            evidence_status = "PASS" if score["evidence_pass"] else "FAIL"
            compare_status = "PASS" if score["compare_pass"] else "FAIL"
            outcome = f"{case['expected_outcome']} → {score['actual_outcome']} ({outcome_status})"
            evidence = f"{expected_evidence} → {actual_evidence_label} ({evidence_status})"
            comparison = (f"{case['expected_compare_ran']} → "
                          f"{score['actual_compare_ran']} ({compare_status})")
        else:
            outcome = f"{case['expected_outcome']} → {score['actual_outcome']}"
            evidence = f"expected {_evidence_label(case['expected_evidence'], case['expected_outcome'])} → unscored"
            comparison = f"{case['expected_compare_ran']} → unscored"
        if score["error"]:
            outcome += f"; {score['error']}"
        print(f"{case['label']} | {outcome} | {evidence} | {comparison} | "
              f"{score['explanation_source']} | {score['elapsed']:.2f}s")

    completed = [item for item in scored if item["completed"]]
    denominator = len(completed)
    for label, key in (("Audit outcome checks", "outcome_pass"),
                       ("Evidence checks", "evidence_pass"),
                       ("Comparison behavior checks", "compare_pass"),
                       ("All audit checks", "handled_pass")):
        passed = sum(item[key] is True for item in completed)
        print(f"{label}: {passed}/{denominator} completed cases")
    source_counts = {source: sum(item["explanation_source"] == source for item in scored)
                     for source in ("model", "fallback", "not applicable")}
    print("Explanation sources: " + ", ".join(f"{key}={value}"
                                               for key, value in source_counts.items()))
    print(f"Completed: {denominator}/{len(claim_cases)}; unscored: {len(claim_cases) - denominator}.")


def main():
    parser = argparse.ArgumentParser(description="Evaluate the Experiment Auditor cases.")
    parser.add_argument("--agent", metavar="MODEL", help="Ollama model tag to evaluate")
    parser.add_argument("--claims", action="store_true",
                        help="Evaluate the plain-English development claim cases")
    args = parser.parse_args()

    if args.claims:
        if not args.agent:
            parser.error("--claims requires --agent MODEL")
        run_claim_evaluation(args.agent)
        return

    rows = load_runs(DATA)
    baseline_results = []
    if args.agent:
        agent_results = []
        agent_abstentions = 0
        agent_insufficient = 0
        agent_unscored = 0
        ollama_error = None

        for case in cases:
            baseline_result = compare(rows, case["baseline"], case["candidate"], case["percent"])
            baseline_actual = baseline_result["verdict"]
            baseline_passed = baseline_actual == case["expected"]
            baseline_results.append(baseline_passed)

            if ollama_error is None:
                try:
                    agent_result = agent(rows, case["baseline"], case["candidate"],
                                         case["percent"], args.agent)
                except URLError as exc:
                    ollama_error = exc
                    agent_result = None
            else:
                agent_result = None

            if agent_result is None:
                agent_unscored += 1
                agent_actual = "unscored"
                trace = "unavailable"
                agent_status = "UNSCORED"
            else:
                agent_actual = agent_result["verdict"]
                trace = agent_result["trace"]
                agent_passed = agent_actual == case["expected"]
                agent_results.append(agent_passed)
                agent_abstentions += agent_actual == "agent abstained"
                agent_insufficient += agent_actual == "insufficient evidence"
                agent_status = "PASS" if agent_passed else "FAIL"

            baseline_status = "PASS" if baseline_passed else "FAIL"
            print(f'{case["label"]}: expected {case["expected"]}')
            print(f"  Baseline actual: {baseline_actual} — {baseline_status}")
            print(f"  Agent actual: {agent_actual} — {agent_status}")
            print(f"  Agent trace: {trace}")

        if ollama_error is not None:
            print(f"Ollama connection error: {ollama_error}")
        print(f"Baseline passed: {sum(baseline_results)} out of {len(cases)} cases.")
        print(f"Agent passed: {sum(agent_results)} out of {len(agent_results)} scored cases.")
        print(f"Agent abstentions: {agent_abstentions}.")
        print(f"Agent insufficient evidence verdicts: {agent_insufficient}.")
        print(f"Agent unscored: {agent_unscored}.")
    else:
        for case in cases:
            result = compare(rows, case["baseline"], case["candidate"], case["percent"])
            actual = result["verdict"]
            passed = actual == case["expected"]
            baseline_results.append(passed)
            status = "PASS" if passed else "FAIL"
            print(f'{case["label"]}: expected {case["expected"]}, actual {actual} — {status}')

        print(f"Passed {sum(baseline_results)} out of {len(cases)} cases.")


if __name__ == "__main__":
    main()
