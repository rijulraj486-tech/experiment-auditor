"""Look up experiment run IDs by model name and optional split."""
import argparse

from auditor import DATA, find_runs, load_runs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True, help="Exact model name (case-insensitive)")
    parser.add_argument("--split", help="Optional exact split name (case-insensitive)")
    args = parser.parse_args()

    rows = load_runs(DATA)
    run_ids = find_runs(rows, args.model, args.split)
    if not run_ids:
        print("No matching runs.")
        return

    for run_id in run_ids:
        row = rows[run_id]
        print(f"{run_id}: model={row['model']}, dataset={row['dataset']}, split={row['split']}")


if __name__ == "__main__":
    main()
