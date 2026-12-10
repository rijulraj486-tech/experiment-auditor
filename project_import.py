"""Validate isolated run and note files before making them an audit project."""
import csv
import hashlib
import io
import json
import re
from decimal import Decimal, InvalidOperation

RUN_FIELDS = ("run_id", "model", "dataset", "split", "trajectories", "metric",
              "unit", "aggregation", "value")
HEADER_ALIASES = {
    "run_id": ("run_id", "run id", "runid", "id"),
    "model": ("model", "model_name", "model name"),
    "dataset": ("dataset", "dataset_name", "dataset name"),
    "split": ("split", "data_split", "data split"),
    "trajectories": ("trajectories", "trajectory_ids", "trajectory ids", "groups"),
    "metric": ("metric", "metric_name", "metric name"),
    "unit": ("unit", "metric_unit", "metric unit"),
    "aggregation": ("aggregation", "aggregation_method", "aggregation method"),
    "value": ("value", "measurement", "score", "rmse"),
}


def sha256_bytes(value):
    return hashlib.sha256(value).hexdigest()


def _header_key(value):
    return re.sub(r"[\s-]+", "_", value.strip().lstrip("\ufeff").casefold())


def _issue(row, field, code, message):
    return {"row": row, "field": field, "code": code, "message": message}


def parse_runs_csv(content):
    """Parse CSV bytes/text and return normalized rows plus actionable diagnostics."""
    if isinstance(content, bytes):
        try:
            content = content.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            return {"rows": {}, "issues": [_issue(1, "file", "encoding",
                    f"Use UTF-8 CSV encoding: {exc}")], "warnings": [], "mapping": {}}
    if not isinstance(content, str) or not content.strip():
        return {"rows": {}, "issues": [_issue(1, "file", "empty",
                "The runs CSV is empty. Add a header row and at least one run.")],
                "warnings": [], "mapping": {}}

    issues = []
    warnings = []
    reader = csv.reader(io.StringIO(content, newline=""))
    try:
        headers = next(reader, None)
    except csv.Error as exc:
        return {"rows": {}, "issues": [_issue(1, "file", "csv_parse",
                f"Could not read the CSV header: {exc}")], "warnings": [], "mapping": {}}
    if not headers or not any(value.strip() for value in headers):
        return {"rows": {}, "issues": [_issue(1, "header", "missing_header",
                "Add a CSV header row with the required run fields.")],
                "warnings": [], "mapping": {}}

    normalized_headers = [_header_key(value) for value in headers]
    seen_headers = {}
    for index, key in enumerate(normalized_headers):
        if key in seen_headers:
            issues.append(_issue(1, headers[index] or "header", "duplicate_header",
                f"Header {headers[index]!r} duplicates column {headers[seen_headers[key]]!r}; "
                "rename or remove one column."))
        else:
            seen_headers[key] = index

    aliases = {field: {_header_key(alias) for alias in names}
               for field, names in HEADER_ALIASES.items()}
    mapping = {}
    for field in RUN_FIELDS:
        matches = [index for index, key in enumerate(normalized_headers)
                   if key in aliases[field]]
        if not matches:
            issues.append(_issue(1, field, "missing_column",
                f"Required column {field!r} is missing. Add it or use a documented alias."))
        elif len(matches) > 1:
            names = ", ".join(repr(headers[index]) for index in matches)
            issues.append(_issue(1, field, "ambiguous_mapping",
                f"Columns {names} both map to {field!r}. Keep only one source column."))
        else:
            mapping[field] = matches[0]

    recognized_indices = set(mapping.values())
    for index, header in enumerate(headers):
        if index not in recognized_indices:
            warnings.append(_issue(1, header or "header", "unused_column",
                f"Column {header!r} is not used by the auditor and will be ignored."))

    rows = {}
    run_id_locations = {}
    model_split_locations = {}
    for record in reader:
        line = reader.line_num
        if not any(value.strip() for value in record):
            continue
        if len(record) > len(headers):
            issues.append(_issue(line, "row", "too_many_cells",
                f"This row has {len(record) - len(headers)} extra cell(s). Check commas and quoting."))
        values = {}
        for field in RUN_FIELDS:
            index = mapping.get(field)
            raw = record[index] if index is not None and index < len(record) else ""
            value = raw.strip()
            values[field] = value
            if not value:
                issues.append(_issue(line, field, "missing_value",
                    f"{field!r} is blank. Supply a value for this run."))
        if values["value"]:
            try:
                measurement = Decimal(values["value"])
            except InvalidOperation:
                issues.append(_issue(line, "value", "invalid_measurement",
                    f"{values['value']!r} is not numeric. Enter a finite, non-negative RMSE."))
            else:
                if not measurement.is_finite() or measurement < 0:
                    issues.append(_issue(line, "value", "invalid_measurement",
                        "RMSE must be finite and non-negative."))
        run_id = values["run_id"]
        if run_id:
            run_id_locations.setdefault(run_id, []).append(line)
            rows.setdefault(run_id, values)
        if values["model"] and values["split"]:
            key = (values["model"].casefold(), values["split"].casefold())
            model_split_locations.setdefault(key, []).append((line, run_id))

    for run_id, locations in run_id_locations.items():
        if len(locations) > 1:
            for line in locations:
                issues.append(_issue(line, "run_id", "duplicate_run_id",
                    f"Run ID {run_id!r} also appears on row(s) "
                    f"{', '.join(str(other) for other in locations if other != line)}. "
                    "Give every run a unique ID."))
    for (model, split), locations in model_split_locations.items():
        if len(locations) > 1:
            ids = [run_id for _, run_id in locations]
            for line, _run_id in locations:
                warnings.append(_issue(line, "model/split", "ambiguous_run_mapping",
                    f"Model {model!r} has multiple rows on split {split!r} ({', '.join(ids)}). "
                    "Natural-language claims naming only this model and split will need more detail."))

    if not rows:
        issues.append(_issue(2, "runs", "no_rows",
            "The CSV has no run records. Add at least one populated row."))

    return {"rows": rows, "issues": issues, "warnings": warnings,
            "mapping": {field: headers[index] for field, index in mapping.items()},
            "columns": headers}


def parse_notes_json(content):
    if content is None:
        return {"notes": [], "issues": [], "warnings": []}
    if isinstance(content, bytes):
        try:
            content = content.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            return {"notes": [], "issues": [_issue(1, "file", "encoding",
                    f"Use UTF-8 JSON encoding: {exc}")], "warnings": []}
    try:
        notes = json.loads(content)
    except (json.JSONDecodeError, TypeError) as exc:
        return {"notes": [], "issues": [_issue(1, "file", "invalid_json",
                f"Review notes must be valid JSON: {exc}")], "warnings": []}
    if not isinstance(notes, list):
        return {"notes": [], "issues": [_issue(1, "notes", "invalid_shape",
                "Review notes must be a JSON list of passage objects.")], "warnings": []}
    issues = []
    ids = {}
    valid_notes = []
    for index, note in enumerate(notes, start=1):
        if not isinstance(note, dict):
            issues.append(_issue(index, "note", "invalid_shape",
                "Each review note must be an object with passage_id, title, and text."))
            continue
        valid = True
        for field in ("passage_id", "title", "text"):
            if not isinstance(note.get(field), str) or not note[field].strip():
                issues.append(_issue(index, field, "missing_value",
                    f"Review note {field!r} must be a non-empty string."))
                valid = False
        if "split" in note and note["split"] is not None and (
                not isinstance(note["split"], str) or not note["split"].strip()):
            issues.append(_issue(index, "split", "invalid_value",
                "If supplied, note split must be a non-empty string."))
            valid = False
        if isinstance(note.get("passage_id"), str) and note["passage_id"].strip():
            passage_id = note["passage_id"].strip()
            if passage_id in ids:
                issues.append(_issue(index, "passage_id", "duplicate_passage_id",
                    f"Passage ID {passage_id!r} also appears in note {ids[passage_id]}. "
                    "Give every note a unique passage ID."))
                valid = False
            ids[passage_id] = index
        if valid:
            normalized = dict(note)
            for field in ("passage_id", "title", "text"):
                normalized[field] = normalized[field].strip()
            if isinstance(normalized.get("split"), str):
                normalized["split"] = normalized["split"].strip()
            valid_notes.append(normalized)
    return {"notes": valid_notes, "issues": issues, "warnings": []}


def prepare_import(runs_bytes, notes_bytes=None, runs_filename="runs.csv",
                   notes_filename=None):
    run_result = parse_runs_csv(runs_bytes)
    note_result = parse_notes_json(notes_bytes)
    issues = run_result["issues"] + note_result["issues"]
    fingerprints = {
        "runs": {"filename": runs_filename, "sha256": sha256_bytes(runs_bytes),
                 "bytes": len(runs_bytes)},
        "notes": ({"filename": notes_filename, "sha256": sha256_bytes(notes_bytes),
                   "bytes": len(notes_bytes)} if notes_bytes is not None else None),
    }
    return {
        "valid": not issues and bool(run_result["rows"]),
        "rows": run_result["rows"],
        "notes": note_result["notes"],
        "issues": issues,
        "warnings": run_result["warnings"] + note_result["warnings"],
        "mapping": run_result["mapping"],
        "columns": run_result.get("columns", []),
        "row_count": len(run_result["rows"]),
        "note_count": len(note_result["notes"]),
        "fingerprints": fingerprints,
    }
