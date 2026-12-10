"""Audit a claim about an exact percentage reduction in RMSE."""
import argparse
import csv
import json
import re
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen

DATA = Path(__file__).parent / "data" / "runs.csv"
NOTES = Path(__file__).parent / "data" / "notes.json"
FIELDS = ("dataset", "split", "trajectories", "metric", "unit", "aggregation")


def load_runs(path):
    with path.open(encoding="utf-8", newline="") as source:
        rows = {}
        for row in csv.DictReader(source):
            key = row["run_id"]
            if not key or key in rows:
                raise ValueError(f"Missing or duplicate run ID: {key!r}")
            rows[key] = row
        return rows


def find_runs(rows, model, split=None):
    model_key = model.strip().casefold()
    split_key = split.strip().casefold() if split is not None else None
    matches = [run_id for run_id, row in rows.items()
               if row.get("model", "").strip().casefold() == model_key
               and (split_key is None
                    or row.get("split", "").strip().casefold() == split_key)]
    return sorted(matches)


def load_notes(path=NOTES):
    with path.open(encoding="utf-8") as source:
        passages = json.load(source)
    if not isinstance(passages, list):
        raise ValueError("Notes must be a list of passages")
    for passage in passages:
        if not isinstance(passage, dict) or not all(
                isinstance(passage.get(field), str) and passage[field].strip()
                for field in ("passage_id", "title", "text")):
            raise ValueError("Each note must have a passage_id, title, and text")
    return passages


def _normalize_title(value):
    return " ".join(value.split()).casefold()


def find_note_passages(passages, reference):
    """Return passages whose full title exactly matches a normalized reference."""
    reference_key = _normalize_title(reference)
    return sorted((passage for passage in passages
                   if _normalize_title(passage["title"]) == reference_key),
                  key=lambda passage: passage["passage_id"])


def ground_review_reference(claim, passages):
    """Return one review title explicitly mentioned in the user's claim.

    Known note titles are matched as complete phrases. Unknown references are kept
    when the user names a phrase ending in "review" in a title-like context, such
    as "in the launch review". This deliberately ignores "review" used as a verb
    ("review Candidate's results") and prevents the model from inventing a title.
    """
    claim_key = " ".join(claim.split()).casefold()
    references = []

    for passage in passages:
        title = passage["title"].strip()
        title_key = _normalize_title(title)
        if re.search(r"(?<!\w)" + re.escape(title_key) + r"(?!\w)", claim_key):
            references.append(title)

    # Preserve explicit but unknown review names so they produce a useful
    # review_not_found result instead of silently falling back to run lookup.
    title_pattern = re.compile(
        r"\b(?:in|from|under|per|during|after|for|according to|based on)\s+"
        r"(?:the\s+)?(?P<title>(?:[\w][\w&'’/-]*\s+){1,5}?review)\b",
        re.IGNORECASE,
    )
    references.extend(" ".join(match.group("title").split())
                      for match in title_pattern.finditer(claim))
    quoted_pattern = re.compile(r"[\"“'](?P<title>[^\"”']*\breview\b[^\"”']*)[\"”']",
                                re.IGNORECASE)
    references.extend(" ".join(match.group("title").split())
                      for match in quoted_pattern.finditer(claim))

    unique = {}
    for reference in references:
        unique.setdefault(_normalize_title(reference), reference)
    return next(iter(unique.values())) if len(unique) == 1 else None


def compare(rows, baseline, candidate, percent):
    ids = [baseline, candidate]
    def report(verdict, detail):
        return {"verdict": verdict, "requested_runs": ids,
                "evidence": [key for key in ids if key in rows], "detail": detail}

    missing = [key for key in ids if key not in rows]
    if missing:
        return report("insufficient evidence", "Missing run: " + ", ".join(missing))
    a, b = (rows[key] for key in ids)
    differences = [f for f in FIELDS if not a.get(f) or a[f] != b.get(f)]
    if differences or a["metric"] != "RMSE":
        return report("insufficient evidence", "Check comparison fields: " +
                      ", ".join(differences or ["metric (expected RMSE)"]))
    try:
        old, new = (Decimal(row["value"]) for row in (a, b))
    except (InvalidOperation, TypeError):
        return report("insufficient evidence", "Non-numeric measurement")
    if not all(x.is_finite() for x in (old, new)) or old <= 0 or new < 0:
        return report("insufficient evidence", "Invalid RMSE or zero denominator")
    change = 100 * (old - new) / old
    matches = 100 * (old - new) == percent * old
    return report("supported" if matches else "contradicted",
                  f"100 × ({old} − {new}) / {old} = {change:.4f}% (claimed {percent}%)")


def choose_action(model, messages, actions):
    schema = {"type": "object", "properties": {"action": {"type": "string", "enum": actions}},
              "required": ["action"], "additionalProperties": False}
    body = {"model": model, "messages": messages, "stream": False,
            "format": schema, "options": {"temperature": 0}}
    request = Request("http://127.0.0.1:11434/api/chat", data=json.dumps(body).encode(),
                      headers={"Content-Type": "application/json"})
    with urlopen(request, timeout=180) as response:
        content = json.load(response)["message"]["content"]
    action = json.loads(content)["action"]
    if action not in actions:
        raise ValueError(f"Unexpected model action: {action!r}")
    return action


def choose_claim(model, claim):
    schema = {
        "type": "object",
        "properties": {
            "baseline_model": {"type": "string", "description": "Exact baseline model name"},
            "candidate_model": {"type": "string", "description": "Exact candidate model name"},
            "claimed_percentage": {"type": "string",
                                   "description": "Number before the percent sign, as written"},
            "split": {"type": ["string", "null"],
                      "description": "Exact split if named, otherwise null"},
            "note_reference": {"type": ["string", "null"],
                               "description": "Exact review title if named, otherwise null"},
        },
        "required": ["baseline_model", "candidate_model", "claimed_percentage", "split",
                     "note_reference"],
        "additionalProperties": False,
    }
    messages = [
        {"role": "system", "content":
         "Extract an exact percentage reduction in RMSE. Copy the number before the "
         "percent sign exactly: 20% must be claimed_percentage \"20\", never \"0.20\". "
         "Return baseline_model, candidate_model, and claimed_percentage as strings. "
         "Copy model names exactly and use actual names from the claim, never the JSON "
         "field names as values. Example: in 'Did Candidate reduce RMSE by exactly "
         "20% compared with Baseline?', candidate_model is 'Candidate' and baseline_model "
         "is 'Baseline'. If the claim says test RMSE, set split to \"test\"; "
         "if it says validation RMSE, set split to \"validation\". Include split only "
         "when a split is explicitly named; otherwise return split as null. Examples: "
         "'Did Candidate reduce test RMSE by exactly 20% compared with Baseline?' "
         "means baseline_model='Baseline', candidate_model='Candidate', "
         "claimed_percentage='20', split='test'. The same sentence without 'test' "
         "means split=null. If the claim cannot be mapped clearly to these fields, "
         "return empty model names. If a review title is named, copy it into "
         "note_reference without changing its words; otherwise use null. Example: "
         "'In the release review, did Candidate reduce RMSE by exactly 20% compared "
         "with Baseline?' has note_reference='release review' and split=null."},
        {"role": "user", "content": claim},
    ]
    body = {"model": model, "messages": messages, "stream": False,
            "format": schema, "options": {"temperature": 0}}
    request = Request("http://127.0.0.1:11434/api/chat", data=json.dumps(body).encode(),
                      headers={"Content-Type": "application/json"})
    with urlopen(request, timeout=180) as response:
        content = json.load(response)["message"]["content"]
    return json.loads(content)


def extract_claim(claim, model, choose=choose_claim, notes=None):
    fields = choose(model, claim)
    if not isinstance(fields, dict):
        raise ValueError("Could not understand claim: expected structured fields")
    allowed = {"baseline_model", "candidate_model", "claimed_percentage", "split",
               "note_reference"}
    if allowed - set(fields):
        raise ValueError("Could not understand claim: required extracted fields are missing")
    if set(fields) - allowed:
        raise ValueError("Could not understand claim: unexpected extracted fields")
    baseline_model = fields.get("baseline_model")
    candidate_model = fields.get("candidate_model")
    percentage = fields.get("claimed_percentage")
    split = fields.get("split")
    note_reference = fields.get("note_reference")
    if not isinstance(baseline_model, str) or not baseline_model.strip():
        raise ValueError("Could not understand claim: baseline model is missing or unclear")
    if not isinstance(candidate_model, str) or not candidate_model.strip():
        raise ValueError("Could not understand claim: candidate model is missing or unclear")
    placeholders = {"baseline_model", "baseline model", "candidate_model", "candidate model",
                    "unknown", "unclear", "unspecified"}
    if baseline_model.strip().casefold() in placeholders:
        raise ValueError("Could not understand claim: baseline model name is unclear")
    if candidate_model.strip().casefold() in placeholders:
        raise ValueError("Could not understand claim: candidate model name is unclear")
    if isinstance(percentage, bool) or not isinstance(percentage, (str, int, float)):
        raise ValueError("Could not understand claim: claimed percentage is missing or unclear")
    try:
        percentage = Decimal(str(percentage).strip())
    except InvalidOperation as exc:
        raise ValueError("Could not understand claim: claimed percentage is not numeric") from exc
    if not percentage.is_finite():
        raise ValueError("Could not understand claim: claimed percentage must be finite")
    if split is not None and (not isinstance(split, str) or not split.strip()):
        raise ValueError("Could not understand claim: split must be a non-empty string")
    if note_reference is not None and (
            not isinstance(note_reference, str) or not note_reference.strip()):
        raise ValueError("Could not understand claim: review reference must be a non-empty title")
    grounded_reference = ground_review_reference(claim, notes or [])
    return {
        "baseline_model": baseline_model.strip(),
        "candidate_model": candidate_model.strip(),
        "percent": percentage,
        "split": split.strip() if split is not None else None,
        "note_reference": grounded_reference,
    }


def evaluate_claim(rows, claim, model, notes=None, choose=choose_claim, run_agent=None):
    passages = notes if notes is not None else []
    fields = extract_claim(claim, model, choose, passages)
    note_matches = (find_note_passages(passages, fields["note_reference"])
                    if fields["note_reference"] is not None else [])
    result = {"fields": fields, "note_matches": note_matches}
    if fields["note_reference"] is not None and not note_matches:
        result["status"] = "review_not_found"
        return result
    if len(note_matches) > 1:
        result["status"] = "review_ambiguous"
        return result

    note_split = note_matches[0].get("split") if note_matches else None
    user_split = fields["split"]
    if user_split is not None and note_split is not None \
            and _normalize_title(user_split) != _normalize_title(note_split):
        result["status"] = "split_conflict"
        result["user_split"] = user_split
        result["note_split"] = note_split
        return result

    if user_split is not None:
        split = user_split
        split_source = "user"
        if note_split is not None:
            split_source = f"user and note {note_matches[0]['passage_id']}"
    elif note_split is not None:
        split = note_split
        split_source = f"note {note_matches[0]['passage_id']}"
    else:
        split = None
        split_source = "unspecified"
    result["effective_split"] = split
    result["split_source"] = split_source

    baseline_ids = find_runs(rows, fields["baseline_model"], split)
    candidate_ids = find_runs(rows, fields["candidate_model"], split)
    result["baseline_matches"] = [
        {"run_id": run_id, "split": rows[run_id]["split"]} for run_id in baseline_ids]
    result["candidate_matches"] = [
        {"run_id": run_id, "split": rows[run_id]["split"]} for run_id in candidate_ids]
    missing = [name for name, ids in (("baseline", baseline_ids),
                                      ("candidate", candidate_ids)) if not ids]
    ambiguous = [name for name, ids in (("baseline", baseline_ids),
                                        ("candidate", candidate_ids)) if len(ids) > 1]
    if missing or ambiguous:
        result["status"] = ("unresolved" if missing and ambiguous else
                             "not_found" if missing else "ambiguous")
        if ambiguous:
            result["ambiguous"] = ambiguous
        if missing:
            result["missing"] = missing
        return result
    result["status"] = "resolved"
    result["baseline_id"] = baseline_ids[0]
    result["candidate_id"] = candidate_ids[0]
    if run_agent is None:
        run_agent = agent
    result["audit"] = run_agent(rows, baseline_ids[0], candidate_ids[0],
                                fields["percent"], model)
    return result


def print_claim_result(result):
    fields = result["fields"]
    print("Extracted claim:")
    print(f"  Baseline model: {fields['baseline_model']}")
    print(f"  Candidate model: {fields['candidate_model']}")
    print(f"  Claimed percentage: {fields['percent']}%")
    print(f"  User supplied split: {fields['split'] or 'unspecified'}")
    print(f"  Review reference: {fields['note_reference'] or 'none'}")

    for passage in result["note_matches"]:
        print(f"Supporting passage: {passage['passage_id']} ({passage['title']})")
        print(f"  \"{passage['text']}\"")
        if passage.get("split"):
            print(f"  Split supplied by note: {passage['split']}")

    if result["status"] == "review_not_found":
        print(f"Could not resolve named review '{fields['note_reference']}'. No comparison was run.")
        return
    if result["status"] == "review_ambiguous":
        ids = ", ".join(passage["passage_id"] for passage in result["note_matches"])
        print(f"Review reference matched multiple passages ({ids}); clarify the review. "
              "No comparison was run.")
        return
    if result["status"] == "split_conflict":
        passage = result["note_matches"][0]
        print(f"Split conflict: user supplied '{result['user_split']}', but passage "
              f"{passage['passage_id']} supplies '{result['note_split']}'. "
              "No comparison was run.")
        return

    effective_split = result["effective_split"]
    source = result["split_source"]
    print(f"  Effective split: {effective_split or 'unspecified'} (source: {source})")

    for lookup in ("baseline", "candidate"):
        model_name = fields[f"{lookup}_model"]
        matches = result[f"{lookup}_matches"]
        if lookup in result.get("missing", []):
            print(f"No {lookup} runs matched model '{model_name}'.")
        elif lookup in result.get("ambiguous", []):
            options = ", ".join(f"{item['run_id']} (split={item['split']})"
                                 for item in matches)
            print(f"{lookup.capitalize()} model '{model_name}' has multiple matches: {options}")

    if result["status"] in ("ambiguous", "unresolved"):
        print("Please provide the missing split or other detail. No comparison was run.")
    elif result["status"] == "not_found":
        print("No comparison was run.")
    else:
        audit = result["audit"]
        print(f"Resolved baseline ID: {result['baseline_id']}")
        print(f"Resolved candidate ID: {result['candidate_id']}")
        print(f"Verdict: {audit['verdict']}")
        print(f"Agent trace: {audit['trace']}")
        if "detail" in audit:
            print(f"Detail: {audit['detail']}")


def build_explanation_record(rows, result):
    if result["status"] == "split_conflict":
        passage = result["note_matches"][0]
        return {
            "kind": "split_conflict",
            "user_split": result["user_split"],
            "passage": {
                "passage_id": passage["passage_id"],
                "title": passage["title"],
                "text": passage["text"],
                "split": result["note_split"],
            },
        }

    if result["status"] != "resolved" or "audit" not in result:
        return None

    baseline_id, candidate_id = result["audit"]["requested_runs"]
    baseline = rows[baseline_id]
    candidate = rows[candidate_id]
    try:
        old = Decimal(baseline["value"])
        new = Decimal(candidate["value"])
        calculated = 100 * (old - new) / old if old > 0 else None
    except (InvalidOperation, TypeError, KeyError):
        calculated = None
    split_source = result.get("split_source", "")
    note_supplied_split = split_source.startswith("note ") or " and note " in split_source
    used_passages = result.get("note_matches", []) if note_supplied_split else []
    passage = None
    if used_passages:
        item = used_passages[0]
        passage = {"passage_id": item["passage_id"], "title": item["title"],
                   "text": item["text"], "split": item.get("split")}
    return {
        "kind": "comparison",
        "verdict": result["audit"]["verdict"],
        "baseline": {"run_id": baseline_id, "measurement": baseline["value"],
                     "unit": baseline["unit"]},
        "candidate": {"run_id": candidate_id, "measurement": candidate["value"],
                       "unit": candidate["unit"]},
        "calculated_reduction": str(calculated) if calculated is not None else None,
        "claimed_reduction": str(result["fields"]["percent"]),
        "passage": passage,
        "detail": result["audit"].get("detail", ""),
    }


def choose_explanation(model, evidence):
    if evidence["kind"] == "comparison":
        properties = {
            "kind": {"type": "string", "enum": ["comparison"]},
            "baseline_run_id": {"type": "string"},
            "candidate_run_id": {"type": "string"},
            "passage_id": {"type": ["string", "null"]},
            "calculated_reduction": {"type": "string"},
            "claimed_reduction": {"type": "string"},
        }
        required = list(properties)
        instruction = ("Choose the comparison template. Copy the baseline and candidate "
                       "run IDs in their given roles, the passage ID if present, and the "
                       "calculated and claimed reductions exactly from the verified evidence. "
                       "Do not interchange the claimed and calculated reductions.")
    elif evidence["kind"] == "split_conflict":
        properties = {
            "kind": {"type": "string", "enum": ["split_conflict"]},
            "passage_id": {"type": "string"},
            "user_split": {"type": "string"},
            "note_split": {"type": "string"},
        }
        required = list(properties)
        instruction = ("Choose the split-conflict template. Copy the passage ID and both "
                       "split names from the supplied evidence. Explain only why the audit "
                       "stopped; do not make a performance or percentage claim.")
    else:
        raise ValueError(f"No explanation schema for outcome {evidence['kind']!r}")

    schema = {"type": "object", "properties": properties, "required": required,
              "additionalProperties": False}
    messages = [
        {"role": "system", "content": "Select a concise factual reviewer explanation. " + instruction},
        {"role": "user", "content": json.dumps(evidence)},
    ]
    body = {"model": model, "messages": messages, "stream": False,
            "format": schema, "options": {"temperature": 0}}
    request = Request("http://127.0.0.1:11434/api/chat", data=json.dumps(body).encode(),
                      headers={"Content-Type": "application/json"})
    with urlopen(request, timeout=180) as response:
        content = json.load(response)["message"]["content"]
    return json.loads(content)


def _decimal_matches(value, expected):
    if not isinstance(value, str):
        return False
    try:
        number = Decimal(value)
    except InvalidOperation:
        return False
    return number.is_finite() and number == Decimal(expected)


class ExplanationValidationError(ValueError):
    def __init__(self, field, expected, received):
        self.field = field
        self.expected = expected
        self.received = received
        super().__init__(f"rejected field {field!r}: expected {expected!r}, received {received!r}")


def validate_explanation(proposal, evidence):
    if evidence["kind"] == "comparison":
        required = {"kind", "baseline_run_id", "candidate_run_id", "passage_id",
                    "calculated_reduction", "claimed_reduction"}
    elif evidence["kind"] == "split_conflict":
        required = {"kind", "passage_id", "user_split", "note_split"}
    else:
        raise ExplanationValidationError("kind", "comparison or split_conflict", evidence["kind"])
    if not isinstance(proposal, dict) or set(proposal) != required:
        received = sorted(proposal) if isinstance(proposal, dict) else type(proposal).__name__
        raise ExplanationValidationError("structure", sorted(required), received)

    if evidence["kind"] == "comparison":
        passage = evidence["passage"]
        expected_passage_id = passage["passage_id"] if passage else None
        if proposal["kind"] != "comparison":
            raise ExplanationValidationError("kind", "comparison", proposal["kind"])
        if proposal["baseline_run_id"] != evidence["baseline"]["run_id"]:
            raise ExplanationValidationError("baseline_run_id", evidence["baseline"]["run_id"],
                                             proposal["baseline_run_id"])
        if proposal["candidate_run_id"] != evidence["candidate"]["run_id"]:
            raise ExplanationValidationError("candidate_run_id", evidence["candidate"]["run_id"],
                                             proposal["candidate_run_id"])
        if proposal["passage_id"] != expected_passage_id:
            raise ExplanationValidationError("passage_id", expected_passage_id,
                                             proposal["passage_id"])
        if not _decimal_matches(proposal["claimed_reduction"], evidence["claimed_reduction"]):
            raise ExplanationValidationError("claimed_reduction", evidence["claimed_reduction"],
                                             proposal["claimed_reduction"])
        expected_calculated = evidence["calculated_reduction"]
        if expected_calculated is None or not _decimal_matches(
                proposal["calculated_reduction"], expected_calculated):
            raise ExplanationValidationError("calculated_reduction", expected_calculated,
                                             proposal["calculated_reduction"])
        return

    if evidence["kind"] == "split_conflict":
        passage = evidence["passage"]
        if proposal["kind"] != "split_conflict":
            raise ExplanationValidationError("kind", "split_conflict", proposal["kind"])
        if proposal["passage_id"] != passage["passage_id"]:
            raise ExplanationValidationError("passage_id", passage["passage_id"],
                                             proposal["passage_id"])
        if proposal["user_split"] != evidence["user_split"]:
            raise ExplanationValidationError("user_split", evidence["user_split"],
                                             proposal["user_split"])
        if proposal["note_split"] != passage["split"]:
            raise ExplanationValidationError("note_split", passage["split"],
                                             proposal["note_split"])
        return

    raise ExplanationValidationError("kind", evidence["kind"], proposal["kind"])


def render_explanation(proposal, evidence):
    if evidence["kind"] == "split_conflict":
        passage = evidence["passage"]
        return (f"The audit stopped because the user specified the {proposal['user_split']} split, "
                f"while passage {passage['passage_id']} ({passage['title']}) identifies the "
                f"{proposal['note_split']} split.")

    baseline = evidence["baseline"]
    candidate = evidence["candidate"]
    if evidence["verdict"] in ("supported", "contradicted"):
        calculated = Decimal(proposal["calculated_reduction"])
        claimed = Decimal(proposal["claimed_reduction"])
        split_citation = ""
        if evidence["passage"] is not None:
            passage = evidence["passage"]
            split_citation = (f"The {passage['split']} split is identified by passage "
                              f"{passage['passage_id']} ({passage['title']}). ")
        return (f"{split_citation}Run {candidate['run_id']} records RMSE {candidate['measurement']} "
                f"{candidate['unit']}, compared with {baseline['run_id']} at "
                f"{baseline['measurement']} {baseline['unit']}; the calculated reduction "
                f"is {calculated:.4f}% against the claimed {claimed}% ({evidence['verdict']}).")
    return (f"The audit returned {evidence['verdict']} for runs {baseline['run_id']} and "
            f"{candidate['run_id']}: {evidence['detail']}")


def _fallback_explanation(evidence):
    if evidence["kind"] == "split_conflict":
        passage = evidence["passage"]
        text = (f"The audit stopped because the user specified the {evidence['user_split']} "
                f"split, while passage {passage['passage_id']} ({passage['title']}) "
                f"identifies the {passage['split']} split.")
    else:
        baseline = evidence["baseline"]
        candidate = evidence["candidate"]
        split_citation = ""
        if evidence["passage"] is not None:
            passage = evidence["passage"]
            split_citation = (f"The {passage['split']} split is identified by passage "
                              f"{passage['passage_id']} ({passage['title']}). ")
        if evidence["calculated_reduction"] is not None:
            reduction = f"calculated reduction {Decimal(evidence['calculated_reduction']):.4f}%"
        else:
            reduction = evidence["detail"]
        text = (f"{split_citation}Run {candidate['run_id']} has RMSE "
                f"{candidate['measurement']} {candidate['unit']} versus "
                f"{baseline['run_id']} at {baseline['measurement']} {baseline['unit']}; "
                f"{reduction}, claimed {evidence['claimed_reduction']}%. Verified verdict: "
                f"{evidence['verdict']}.")
    return text


def explain_result(rows, result, model, choose=choose_explanation):
    evidence = build_explanation_record(rows, result)
    if evidence is None:
        return None
    try:
        proposal = choose(model, evidence)
        validate_explanation(proposal, evidence)
        return {"source": "model", "text": render_explanation(proposal, evidence)}
    except ExplanationValidationError as exc:
        return {"source": "fallback", "text": _fallback_explanation(evidence),
                "reason": str(exc),
                "diagnostic": {"field": exc.field, "expected": exc.expected,
                               "received": exc.received}}
    except (URLError, OSError, ValueError, KeyError, TypeError) as exc:
        return {"source": "fallback", "text": _fallback_explanation(evidence),
                "reason": str(exc)}


def fixed_workflow(rows, baseline, candidate, percent, model):
    """Run one direct comparison after the shared claim resolution succeeds."""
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


def run_claim_workflow(rows, notes, claim, model, explain=True, choose=choose_claim,
                      run_agent=None, mode="agent"):
    """Run the shared natural-language claim path and return structured results."""
    if mode not in ("agent", "fixed"):
        raise ValueError("Workflow mode must be 'agent' or 'fixed'")
    if run_agent is None:
        run_agent = agent if mode == "agent" else fixed_workflow
    result = evaluate_claim(rows, claim, model, notes, choose=choose, run_agent=run_agent)
    audit = result.get("audit", {})
    comparison_ran = "compare" in audit.get("trace", [])
    explanation = None
    if explain and (result["status"] == "split_conflict" or comparison_ran):
        explanation = explain_result(rows, result, model)
    return {"claim_result": result, "explanation": explanation,
            "comparison_ran": comparison_ran}


def agent(rows, baseline, candidate, percent, model, choose=choose_action):
    messages = [{"role": "system", "content":
                 "Audit a claim. Inspect either run first. Use compare to verify the math. "
                 "Use stop if missing evidence prevents verification."},
                {"role": "user", "content": f"{candidate} reduced RMSE by exactly "
                 f"{percent}% versus {baseline}. Inspect records and compare."}]
    actions = ["inspect_baseline", "inspect_candidate", "compare", "stop"]
    trace = []
    tool_trace = []
    while actions:
        action = choose(model, messages, list(actions))
        trace.append(action)
        actions.remove(action)
        if action == "compare":
            comparison = compare(rows, baseline, candidate, percent)
            tool_trace.append({"action": "compare",
                               "input": {"baseline_run_id": baseline,
                                         "candidate_run_id": candidate,
                                         "claimed_percentage": str(percent)},
                               "output": comparison})
            return {**comparison, "trace": trace, "tool_trace": tool_trace}
        if action == "stop":
            tool_trace.append({"action": "stop", "input": {},
                               "output": {"verdict": "agent abstained",
                                          "detail": "Stopped before comparison"}})
            return {"verdict": "agent abstained", "detail": "Stopped before comparison",
                    "trace": trace, "tool_trace": tool_trace}
        key = baseline if action == "inspect_baseline" else candidate
        record = rows.get(key)
        tool_trace.append({"action": action, "input": {"run_id": key},
                           "output": {"run_id": key, "record": record,
                                      "next_actions": actions.copy()}})
        messages.extend([{"role": "assistant", "content": json.dumps({"action": action})},
                         {"role": "user", "content": json.dumps({"run_id": key,
                          "record": record, "next_actions": actions})}])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", default="B01")
    parser.add_argument("--candidate", default="C01")
    parser.add_argument("--percent", default="20", help="Exact claimed reduction")
    parser.add_argument("--data", type=Path, default=DATA)
    parser.add_argument("--agent", metavar="OLLAMA_MODEL")
    parser.add_argument("--claim", help="Natural-language exact RMSE reduction claim")
    parser.add_argument("--explain", action="store_true",
                        help="Add a validated reviewer-facing explanation to --claim")
    parser.add_argument("--debug-explain", action="store_true",
                        help="Show explanation validation outcome and fallback reason")
    args = parser.parse_args()
    if args.explain and args.claim is None:
        parser.error("--explain requires --claim")
    if args.debug_explain and not args.explain:
        parser.error("--debug-explain requires --explain")
    if args.claim is not None:
        if not args.agent:
            parser.error("--claim requires --agent MODEL")
        try:
            rows = load_runs(args.data)
            notes = load_notes()
            workflow = run_claim_workflow(rows, notes, args.claim, args.agent,
                                          explain=args.explain)
        except URLError as exc:
            parser.exit(2, f"Local Ollama request failed: {exc}. Check the server and model tag.\n")
        except (InvalidOperation, OSError, ValueError, KeyError) as exc:
            parser.exit(2, f"Could not process claim: {exc}\n")
        result = workflow["claim_result"]
        print_claim_result(result)
        explanation = workflow["explanation"]
        if explanation is not None:
            if args.debug_explain:
                print(f"Explanation debug: outcome={explanation['source']}")
                if explanation["source"] == "fallback":
                    diagnostic = explanation.get("diagnostic")
                    if diagnostic:
                        print(f"Explanation debug: rejected field {diagnostic['field']!r}; "
                              f"expected {diagnostic['expected']!r}; "
                              f"received {diagnostic['received']!r}")
                    else:
                        print(f"Explanation debug: fallback reason: {explanation['reason']}")
                else:
                    print("Explanation debug: structured proposal passed validation")
            print(f"Explanation ({explanation['source']}): {explanation['text']}")
        return
    try:
        percent = Decimal(args.percent)
        if not percent.is_finite():
            raise ValueError("Use a finite percentage")
        inputs = (load_runs(args.data), args.baseline, args.candidate, percent)
        result = agent(*inputs, args.agent) if args.agent else compare(*inputs)
    except URLError as exc:
        parser.exit(2, f"Local Ollama request failed: {exc}. Check the server and model tag.\n")
    except (InvalidOperation, OSError, ValueError, KeyError) as exc:
        parser.exit(2, f"Could not complete audit: {exc}\n")
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
