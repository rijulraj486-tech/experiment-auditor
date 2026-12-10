#!/usr/bin/env python3
"""Train two no-dependency regression baselines and write importable RMSE runs."""
import csv
import hashlib
import json
import math
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA_PATH = ROOT / "data" / "uci_wine_quality" / "winequality-red.csv"
EXPECTED_SHA256 = "4a402cf041b025d4566d954c3b9ba8635a3a8a01e039005d97d6a710278cf05e"
SEED = 2026
TEST_FRACTION = 0.20
RUNS_OUT = ROOT / "data" / "measured_wine_runs.csv"
CLAIM_OUT = ROOT / "data" / "measured_wine_claim.txt"
MANIFEST_OUT = ROOT / "data" / "measured_wine_manifest.json"
RUN_FIELDS = ("run_id", "model", "dataset", "split", "trajectories", "metric", "unit",
              "aggregation", "value")


def fixed_split_indices(row_count):
    """Stable seeded split using SHA-256, independent of runtime PRNG versions."""
    ranked = sorted(range(row_count), key=lambda index: hashlib.sha256(
        f"{SEED}:{index}".encode("ascii")).digest())
    test_count = round(row_count * TEST_FRACTION)
    test = set(ranked[:test_count])
    train = [index for index in range(row_count) if index not in test]
    return train, sorted(test)


def load_rows():
    raw = DATA_PATH.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if digest != EXPECTED_SHA256:
        raise SystemExit(f"Dataset checksum mismatch: expected {EXPECTED_SHA256}, received {digest}")
    with DATA_PATH.open(encoding="utf-8", newline="") as source:
        rows = list(csv.DictReader(source, delimiter=";"))
    if len(rows) != 1599:
        raise SystemExit(f"Expected 1,599 red-wine rows, found {len(rows)}")
    return rows, digest


def rmse(actual, predicted):
    return math.sqrt(math.fsum((truth - estimate) ** 2
                               for truth, estimate in zip(actual, predicted)) / len(actual))


def main():
    rows, dataset_hash = load_rows()
    values = [(float(row["alcohol"]), float(row["quality"])) for row in rows]
    train_indices, test_indices = fixed_split_indices(len(values))
    train = [values[index] for index in train_indices]
    test = [values[index] for index in test_indices]
    train_targets = [target for _alcohol, target in train]
    train_mean = math.fsum(train_targets) / len(train_targets)

    mean_x = math.fsum(alcohol for alcohol, _target in train) / len(train)
    mean_y = train_mean
    denominator = math.fsum((alcohol - mean_x) ** 2 for alcohol, _target in train)
    slope = math.fsum((alcohol - mean_x) * (target - mean_y)
                      for alcohol, target in train) / denominator
    intercept = mean_y - slope * mean_x

    test_targets = [target for _alcohol, target in test]
    mean_predictions = [train_mean] * len(test)
    alcohol_predictions = [intercept + slope * alcohol for alcohol, _target in test]
    mean_rmse = rmse(test_targets, mean_predictions)
    alcohol_rmse = rmse(test_targets, alcohol_predictions)
    mean_value = f"{mean_rmse:.12f}"
    alcohol_value = f"{alcohol_rmse:.12f}"
    old, new = Decimal(mean_value), Decimal(alcohol_value)
    raw_reduction = Decimal(100) * (old - new) / old
    display_claim = raw_reduction.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    exact = Decimal(100) * (old - new) == display_claim * old

    dataset_name = "UCI Wine Quality Red (CC BY 4.0 snapshot)"
    partition_id = "wine-red-test-seed-2026-sha256-rank"
    with RUNS_OUT.open("w", encoding="utf-8", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=RUN_FIELDS)
        writer.writeheader()
        writer.writerows([
            {"run_id": "WINE-B01", "model": "TrainingMean", "dataset": dataset_name,
             "split": "test", "trajectories": partition_id, "metric": "RMSE",
             "unit": "quality_point", "aggregation": "row_mean", "value": mean_value},
            {"run_id": "WINE-C01", "model": "AlcoholOLS", "dataset": dataset_name,
             "split": "test", "trajectories": partition_id, "metric": "RMSE",
             "unit": "quality_point", "aggregation": "row_mean", "value": alcohol_value},
        ])

    claim = (f"Did AlcoholOLS reduce test RMSE by exactly {display_claim}% "
             "compared with TrainingMean?")
    CLAIM_OUT.write_text(claim + "\n", encoding="utf-8")
    manifest = {
        "dataset": "UCI Wine Quality, red wine subset",
        "citation": "Cortez et al. (2009), UCI Machine Learning Repository, DOI 10.24432/C56S3T",
        "license": "CC BY 4.0",
        "dataset_file": "data/uci_wine_quality/winequality-red.csv",
        "dataset_sha256": dataset_hash,
        "rows": len(rows),
        "feature": "alcohol",
        "target": "quality",
        "seed": SEED,
        "split_method": "Rank row indices by SHA256(ASCII(f'{seed}:{index}')); first round(n*0.20) rows are test; remainder are train.",
        "test_fraction": TEST_FRACTION,
        "train_rows": len(train_indices),
        "test_rows": len(test_indices),
        "models": {
            "TrainingMean": "Predict the arithmetic mean quality in the training partition for every test row.",
            "AlcoholOLS": "Fit a univariate ordinary least-squares line with intercept using training alcohol values only.",
        },
        "rmse_records_rounded_to_decimal_places": 12,
        "rmse": {"TrainingMean": mean_value, "AlcoholOLS": alcohol_value},
        "raw_reduction_from_recorded_rmse_percent": str(raw_reduction),
        "claim_percent_rounded_half_up_to_2_decimal_places": str(display_claim),
        "claim": claim,
        "exact_verdict_from_recorded_rmse": "supported" if exact else "contradicted",
        "rounding_policy": "The audit compares the 12-decimal RMSE records using exact Decimal cross-multiplication. The claim uses the raw reduction rounded HALF_UP to 2 decimals, so it is contradicted unless that rounded value is exactly equal to the recorded ratio. The displayed rounded value is not an exact percentage.",
        "generated_files": [RUNS_OUT.name, CLAIM_OUT.name],
        "reproduction_command": "python3 scripts/reproduce_wine_example.py",
    }
    MANIFEST_OUT.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
                            encoding="utf-8")
    print(f"Rows: {len(rows)} (train={len(train_indices)}, test={len(test_indices)})")
    print(f"Dataset SHA-256: {dataset_hash}")
    print(f"RMSE TrainingMean={mean_value}; AlcoholOLS={alcohol_value}")
    print(f"Measured reduction: {raw_reduction}%")
    print(f"Derived exact claim: {claim}")
    print(f"Expected exact-verifier outcome: {'supported' if exact else 'contradicted'}")
    print(f"Wrote {RUNS_OUT.relative_to(ROOT)}, {CLAIM_OUT.relative_to(ROOT)}, "
          f"{MANIFEST_OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
