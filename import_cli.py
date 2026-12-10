"""Preview, activate, audit, and export a user-supplied experiment."""
import argparse
import json
import os
import tempfile
import time
from pathlib import Path
from urllib.error import URLError

from auditor import run_claim_workflow
from project_import import prepare_import
from reporting import build_audit_report, render_html_report


def print_preview(preview):
    print("Import preview (no project has been activated yet):")
    print(f"  Runs: {preview['row_count']}; review notes: {preview['note_count']}")
    print("  Column mapping: " + ", ".join(
        f"{field} ← {column}" for field, column in preview["mapping"].items()))
    for issue in preview["issues"]:
        print(f"  ERROR row {issue['row']} [{issue['field']}]: {issue['message']}")
    for warning in preview["warnings"]:
        print(f"  WARNING row {warning['row']} [{warning['field']}]: {warning['message']}")
    if preview["valid"]:
        for item in (preview["fingerprints"]["runs"], preview["fingerprints"]["notes"]):
            if item:
                print(f"  {item['filename']}: SHA-256 {item['sha256']}")
        print("  Sample rows:")
        for row in list(preview["rows"].values())[:3]:
            print("   - " + ", ".join(f"{key}={value}" for key, value in row.items()))


def _atomic_write(path, content):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("wb", dir=path.parent, delete=False) as temporary:
        temporary.write(content)
        temp_path = Path(temporary.name)
    os.replace(temp_path, path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", required=True, type=Path,
                        help="CSV file containing this experiment's run rows")
    parser.add_argument("--notes", type=Path,
                        help="Optional JSON list of review passages")
    parser.add_argument("--claim", required=True,
                        help="Natural-language exact percentage-reduction claim")
    parser.add_argument("--workflow", choices=("fixed", "agent"), default="fixed")
    parser.add_argument("--agent", default="qwen3:1.7b", metavar="MODEL")
    parser.add_argument("--export-json", type=Path, default=Path("audit-report.json"))
    parser.add_argument("--export-html", type=Path, default=Path("audit-report.html"))
    parser.add_argument("--yes", action="store_true",
                        help="Activate after displaying a successful preview without prompting")
    args = parser.parse_args()

    try:
        runs_bytes = args.runs.read_bytes()
        notes_bytes = args.notes.read_bytes() if args.notes else None
    except OSError as exc:
        parser.exit(2, f"Could not read import file: {exc}\n")
    preview = prepare_import(runs_bytes, notes_bytes, args.runs.name,
                             args.notes.name if args.notes else None)
    print_preview(preview)
    if not preview["valid"]:
        parser.exit(2, "Import preview failed. No project was activated. Fix the listed rows and retry.\n")
    if not args.yes:
        try:
            answer = input("Activate this isolated experiment and continue? [y/N] ").strip().casefold()
        except EOFError:
            parser.exit(2, "No confirmation received. Import was not activated.\n")
        if answer not in ("y", "yes"):
            parser.exit(1, "Import cancelled. No project was activated.\n")

    project = {
        "id": "cli-import",
        "name": args.runs.stem,
        "fingerprints": preview["fingerprints"],
    }
    print(f"Activated isolated project {project['name']!r}; bundled demo data was not modified.")
    started = time.perf_counter()
    try:
        workflow = run_claim_workflow(preview["rows"], preview["notes"], args.claim,
                                      args.agent, explain=True, mode=args.workflow)
    except URLError as exc:
        parser.exit(2, f"Local Ollama request failed: {exc}. Check Ollama and {args.agent}.\n")
    except (OSError, ValueError, KeyError) as exc:
        parser.exit(2, f"Could not audit this claim: {exc}\n")
    elapsed = time.perf_counter() - started
    report = build_audit_report(preview["rows"], workflow, args.claim, args.workflow,
                                args.agent, project, elapsed)
    _atomic_write(args.export_json, (json.dumps(report, indent=2, ensure_ascii=False) + "\n").encode())
    _atomic_write(args.export_html, render_html_report(report).encode("utf-8"))
    print(f"Outcome: {report['outcome']}")
    calculation = report["calculation"]
    if calculation and calculation["performed"]:
        print(f"Calculation: {calculation['expression']}")
    elif calculation:
        print(f"Comparison detail: {calculation['detail']}")
    else:
        print("Comparison: not performed")
    print(f"Next step: {report['next_step']}")
    if report["explanation"]:
        label = "factual fallback" if report["explanation"]["is_fallback"] else "model"
        print(f"Explanation ({label}): {report['explanation']['text']}")
    print(f"Saved JSON report: {args.export_json}")
    print(f"Saved self-contained HTML report: {args.export_html}")


if __name__ == "__main__":
    main()
