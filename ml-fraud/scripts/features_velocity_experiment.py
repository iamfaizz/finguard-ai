"""Experimental velocity features built from prior debit transactions only."""

import importlib.util
from pathlib import Path

import numpy as np
import pandas as pd


BASE_FEATURES_PATH = Path("/tmp/features_v2.py")

if not BASE_FEATURES_PATH.exists():
    raise FileNotFoundError(f"Missing {BASE_FEATURES_PATH}")

spec = importlib.util.spec_from_file_location(
    "features_v2", BASE_FEATURES_PATH
)
base_module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base_module)


FEATURES = base_module.FEATURES + [
    "amount_sum_10m",
    "amount_sum_1h",
    "avg_amount_10m",
]


def build_features(df: pd.DataFrame) -> pd.DataFrame:
    # Preserve the original 17 features.
    result = base_module.build_features(df)

    # Use exactly the same ordering as the baseline feature implementation.
    d = df.copy()
    d["timestamp"] = pd.to_datetime(d["timestamp"])
    d = d.sort_values(
        ["user_id", "timestamp", "txn_id"],
        kind="mergesort"
    ).reset_index(drop=True)

    d["_debit_amount"] = pd.to_numeric(
        d["amount"], errors="coerce"
    ).where(d["txn_type"] == "debit")

    sum_10m = np.zeros(len(d), dtype=float)
    sum_1h = np.zeros(len(d), dtype=float)
    avg_10m = np.full(len(d), np.nan, dtype=float)

    for _, group in d.groupby("user_id", sort=False):
        positions = group.index.to_numpy()
        timestamps = group["timestamp"].to_numpy()

        amounts = group["_debit_amount"].fillna(0).to_numpy(dtype=float)
        valid_counts = group["_debit_amount"].notna().to_numpy(dtype=int)

        amount_prefix = np.concatenate([[0.0], np.cumsum(amounts)])
        count_prefix = np.concatenate([[0], np.cumsum(valid_counts)])

        for i, position in enumerate(positions):
            left_10m = np.searchsorted(
                timestamps,
                timestamps[i] - np.timedelta64(10, "m"),
                side="left"
            )

            left_1h = np.searchsorted(
                timestamps,
                timestamps[i] - np.timedelta64(1, "h"),
                side="left"
            )

            total_10m = amount_prefix[i] - amount_prefix[left_10m]
            total_1h = amount_prefix[i] - amount_prefix[left_1h]

            count_10m = count_prefix[i] - count_prefix[left_10m]

            sum_10m[position] = total_10m
            sum_1h[position] = total_1h

            if count_10m > 0:
                avg_10m[position] = total_10m / count_10m

    result["amount_sum_10m"] = sum_10m
    result["amount_sum_1h"] = sum_1h
    result["avg_amount_10m"] = avg_10m

    return result
