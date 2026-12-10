"""Build portable JSON and self-contained HTML audit reports."""
import html
from datetime import datetime, timezone

APPLICATION_VERSION = "2.0.0"


def outcome_label(result):
    status = result["status"]
    if status == "resolved":
        verdict = result.get("audit", {}).get("verdict", "agent abstained")
        return "agent stopped early" if verdict == "agent abstained" else verdict
    return {
        "split_conflict": "clarification required: conflicting splits",
        "ambiguous": "clarification required: multiple run matches",
        "unresolved": "clarification required: run lookup unresolved",
        "review_ambiguous": "clarification required: review title is ambiguous",
        "review_not_found": "missing evidence: review not found",
        "not_found": "missing evidence: run not found",
    }.get(status, status.replace("_", " "))


def next_step(result):
    status = result["status"]
    if status == "resolved":
        verdict = result.get("audit", {}).get("verdict")
        if verdict == "agent abstained":
            return ("The run rows were found, but agent mode stopped before comparison. "
                    "Switch to fixed mode to run compare(), or retry agent mode.")
        if verdict == "insufficient evidence":
            return ("Supply two runs with matching dataset, split, trajectories, metric, unit, "
                    "and aggregation. The current rows cannot be compared as one experiment.")
        return "No additional evidence is needed for this audit."
    if status == "split_conflict":
        return (f"Choose the intended split. Update the claim to use {result['note_split']!r}, "
                "or correct the review note if its split is wrong.")
    if status in ("ambiguous", "unresolved"):
        candidates = result.get("baseline_matches", []) + result.get("candidate_matches", [])
        options = ", ".join(f"{item['run_id']} ({item['split']})" for item in candidates)
        return (f"Add a split or a review title to select one run. Current matches: {options or 'none' }.")
    if status == "review_not_found":
        return (f"Add a review note titled {result['fields']['note_reference']!r}, "
                "or remove that review reference from the claim.")
    if status == "review_ambiguous":
        return "Make the review title unique or clarify which passage should supply the split."
    if status == "not_found":
        missing = ", ".join(result.get("missing", [])) or "model"
        return (f"Supply a run row or correct the model name for the missing {missing} lookup.")
    return "Check the claim fields and import any missing run rows or review notes."


def _comparison_basis(rows, result):
    if result["status"] != "resolved":
        return None
    audit = result.get("audit", {})
    ids = audit.get("requested_runs", [result.get("baseline_id"), result.get("candidate_id")])
    if len(ids) != 2 or any(run_id not in rows for run_id in ids):
        return None
    baseline, candidate = (rows[run_id] for run_id in ids)
    fields = ("dataset", "split", "trajectories", "metric", "unit", "aggregation")
    return {
        field: {"baseline": baseline.get(field), "candidate": candidate.get(field),
                "matches": bool(baseline.get(field)) and baseline.get(field) == candidate.get(field)}
        for field in fields
    }


def build_audit_report(rows, workflow_result, claim, mode, model_tag, project,
                       elapsed_seconds=None):
    result = workflow_result["claim_result"]
    fields = result["fields"]
    if result["status"] == "resolved":
        audit = result.get("audit", {})
        run_ids = audit.get("requested_runs", [result["baseline_id"], result["candidate_id"]])
    else:
        audit = {}
        run_ids = ([item["run_id"] for item in result.get("baseline_matches", [])] +
                   [item["run_id"] for item in result.get("candidate_matches", [])])
    cited_rows = [dict(rows[run_id]) for run_id in dict.fromkeys(run_ids) if run_id in rows]
    explanation = workflow_result.get("explanation")
    model_roles = ["claim extraction"]
    if explanation is not None:
        model_roles.append("explanation")
    if mode == "agent" and result["status"] == "resolved":
        model_roles.append("tool action selection")
    calculation = None
    if audit:
        performed = audit.get("verdict") in ("supported", "contradicted")
        calculation = {"performed": performed,
                       "expression": audit.get("detail") if performed else None,
                       "detail": audit.get("detail")}
    return {
        "report_schema_version": 2,
        "application_version": APPLICATION_VERSION,
        "created_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "project": {"id": project.get("id"), "name": project.get("name")},
        "original_claim": claim,
        "outcome": outcome_label(result),
        "resolution_status": result["status"],
        "next_step": next_step(result),
        "claim_fields": {
            "baseline_model": fields["baseline_model"],
            "candidate_model": fields["candidate_model"],
            "claimed_percentage": str(fields["percent"]),
            "split_named_by_user": fields["split"],
            "review_title": fields["note_reference"],
            "effective_split": result.get("effective_split"),
            "split_source": result.get("split_source"),
        },
        "calculation": calculation,
        "comparison_ran": workflow_result["comparison_ran"],
        "comparison_basis": _comparison_basis(rows, result),
        "cited_run_rows": cited_rows,
        "cited_note_passages": result.get("note_matches", []),
        "workflow": {"mode": mode, "model_tag": model_tag,
                     "model_roles": model_roles},
        "tool_trace": audit.get("tool_trace", []),
        "agent_action_trace": audit.get("trace", []),
        "explanation": ({"source": explanation["source"],
                         "is_fallback": explanation["source"] == "fallback",
                         "text": explanation["text"],
                         "reason": explanation.get("reason")}
                        if explanation is not None else None),
        "input_fingerprints": project.get("fingerprints", {}),
        "elapsed_seconds": elapsed_seconds,
    }


def _e(value):
    return html.escape("" if value is None else str(value), quote=True)


def render_html_report(report):
    """Return a standalone HTML document; every data value is HTML-escaped."""
    rows = report["cited_run_rows"]
    columns = ("run_id", "model", "dataset", "split", "metric", "value", "unit",
               "trajectories", "aggregation")
    table_rows = "".join("<tr>" + "".join(
        f"<td>{_e(row.get(column))}</td>" for column in columns) + "</tr>" for row in rows)
    if not table_rows:
        table_rows = f'<tr><td colspan="{len(columns)}">No run rows were resolved.</td></tr>'
    note_items = "".join(
        "<article class=passage><h3>" + _e(note.get("passage_id")) + " · " +
        _e(note.get("title")) + "</h3><p>" + _e(note.get("text")) +
        "</p><p>Split: " + _e(note.get("split") or "not supplied") + "</p></article>"
        for note in report["cited_note_passages"])
    if not note_items:
        note_items = "<p>No note passages were used.</p>"
    basis = report.get("comparison_basis") or {}
    basis_rows = "".join(
        f"<tr><th>{_e(field)}</th><td>{_e(values['baseline'])}</td>"
        f"<td>{_e(values['candidate'])}</td>"
        f"<td>{'match' if values['matches'] else 'mismatch'}</td></tr>"
        for field, values in basis.items())
    if not basis_rows:
        basis_rows = '<tr><td colspan="4">No pair of runs was compared.</td></tr>'
    fingerprints = report.get("input_fingerprints") or {}
    fingerprint_rows = "".join(
        f"<tr><th>{_e(label)}</th><td>{_e(item.get('filename'))}</td>"
        f"<td><code>{_e(item.get('sha256'))}</code></td><td>{_e(item.get('bytes'))}</td></tr>"
        for label, item in (("Runs", fingerprints.get("runs")),
                            ("Review notes", fingerprints.get("notes"))) if item)
    if not fingerprint_rows:
        fingerprint_rows = '<tr><td colspan="4">No input fingerprint recorded.</td></tr>'
    explanation = report.get("explanation")
    explanation_html = (f"<p><strong>Explanation source: "
                        f"{'factual fallback' if explanation['is_fallback'] else 'model'}"
                        f"</strong></p><p>{_e(explanation['text'])}</p>"
                        if explanation else "<p>No explanation was generated.</p>")
    calculation = report.get("calculation")
    if calculation and calculation.get("performed"):
        calculation_html = _e(calculation.get("expression"))
    elif calculation:
        calculation_html = "Not calculated. " + _e(calculation.get("detail"))
    else:
        calculation_html = "Not calculated; the evidence did not resolve to a comparison."
    workflow = report["workflow"]
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Experiment Auditor report · {_e(report['project'].get('name'))}</title>
<style>body{{font:16px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;max-width:1100px;margin:35px auto;padding:0 20px;color:#18283a;background:#f5f8fb}}main{{background:#fff;padding:26px;border:1px solid #d8e1e9;border-radius:12px}}h1{{margin-top:0}}h2{{margin-top:28px;font-size:20px}}.outcome{{padding:12px;background:#eef5ff;border-left:4px solid #1457a6}}table{{border-collapse:collapse;width:100%;font-size:13px;overflow-wrap:anywhere}}td,th{{border-bottom:1px solid #dbe3eb;padding:8px;text-align:left;vertical-align:top}}.passage{{border:1px solid #dbe3eb;border-radius:8px;padding:12px;margin:8px 0}}code{{overflow-wrap:anywhere}}.muted{{color:#536579}}</style></head>
<body><main><h1>Experiment Auditor report</h1>
<p class=muted>Version {_e(report['application_version'])} · Project {_e(report['project'].get('name'))} · Workflow {_e(workflow['mode'])} · Model {_e(workflow['model_tag'])}</p>
<h2>Claim</h2><blockquote>{_e(report['original_claim'])}</blockquote>
<p class=outcome><strong>Outcome: {_e(report['outcome'])}</strong><br>{_e(report['next_step'])}</p>
<p><strong>Calculation:</strong> {calculation_html}</p>
<p><strong>Comparison ran:</strong> {_e(report['comparison_ran'])}</p>
<h2>Comparison basis</h2><table><thead><tr><th>Field</th><th>Baseline</th><th>Candidate</th><th>Check</th></tr></thead><tbody>{basis_rows}</tbody></table>
<h2>Cited run rows</h2><table><thead><tr>{''.join(f'<th>{_e(column)}</th>' for column in columns)}</tr></thead><tbody>{table_rows}</tbody></table>
<h2>Cited note passages</h2>{note_items}
<h2>Explanation</h2>{explanation_html}
<h2>Workflow and input fingerprints</h2><p>Mode: {_e(workflow['mode'])}; model tag: {_e(workflow['model_tag'])}; elapsed seconds: {_e(report.get('elapsed_seconds'))}</p>
<table><thead><tr><th>Input</th><th>Filename</th><th>SHA-256</th><th>Bytes</th></tr></thead><tbody>{fingerprint_rows}</tbody></table>
</main></body></html>"""
