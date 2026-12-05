#!/usr/bin/env python3
"""Create a deterministic v3 velocity-pattern dataset without altering v1.

Only the timestamp field is changed. The script intentionally fails closed if
its expected v1 structure or 25 six-transaction user-day clusters are absent.
It does not attempt to reproduce the undocumented original v2 randomization.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
from collections import defaultdict
from datetime import datetime, timedelta, time
from pathlib import Path
from typing import Dict, List, Tuple

DEFAULT_SEED = 20261126
EXPECTED_ROWS = 23890
EXPECTED_GROUPS = 25
EXPECTED_CHANGED = 150
REQUIRED_COLUMNS = [
    "txn_id", "user_id", "timestamp", "amount", "merchant", "category",
    "channel", "device", "location", "txn_type", "balance",
    "fraud_label", "fraud_reason",
]


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def deterministic_int(seed: int, key: str, low: int, high: int) -> int:
    """Stable hash-based integer; independent of Python's random module."""
    if high < low:
        raise ValueError(f"Invalid range: {low}..{high}")
    payload = f"finguard-v3|{seed}|{key}".encode("utf-8")
    value = int.from_bytes(hashlib.sha256(payload).digest()[:8], "big")
    return low + value % (high - low + 1)


def load_rows(path: Path) -> Tuple[List[str], List[dict]]:
    with path.open("r", newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames is None:
            raise ValueError("Input CSV has no header")
        fields = list(reader.fieldnames)
        if fields != REQUIRED_COLUMNS:
            raise ValueError(
                "Unexpected v1 schema. Expected columns in this exact order: "
                + ", ".join(REQUIRED_COLUMNS)
            )
        rows = list(reader)
    if len(rows) != EXPECTED_ROWS:
        raise ValueError(f"Expected {EXPECTED_ROWS} rows; found {len(rows)}")
    if any(None in row for row in rows):
        raise ValueError("Input contains rows with extra/unparsed CSV fields")
    return fields, rows


def select_velocity_groups(rows: List[dict]):
    """Find the tightest consecutive six-row window for each user-day with >=6 rows."""
    buckets = defaultdict(list)
    for idx, row in enumerate(rows):
        ts = datetime.fromisoformat(row["timestamp"])
        buckets[(row["user_id"], ts.date().isoformat())].append((ts, row["txn_id"], idx))

    groups = []
    for (user_id, day), items in buckets.items():
        if len(items) < 6:
            continue
        items.sort(key=lambda x: (x[0], x[1]))
        candidates = []
        for start in range(len(items) - 5):
            window = items[start:start + 6]
            span = (window[-1][0] - window[0][0]).total_seconds()
            candidates.append((span, window[0][0], tuple(x[1] for x in window), window))
        best = min(candidates, key=lambda x: (x[0], x[1], x[2]))
        groups.append({
            "user_id": user_id,
            "day": day,
            "indices": [x[2] for x in best[3]],
            "original_times": [x[0] for x in best[3]],
            "txn_ids": [x[1] for x in best[3]],
        })
    groups.sort(key=lambda g: (g["user_id"], g["day"]))
    return groups


def build_group_times(group: dict, seed: int, reserved_by_user: dict, unchanged_by_user: dict):
    user_id, day = group["user_id"], group["day"]
    key = f"{user_id}|{day}"
    choice = deterministic_int(seed, key + "|partition", 0, 2)
    burst_sizes = [(2, 4), (3, 3), (4, 2)][choice]

    gap1 = [deterministic_int(seed, key + f"|burst1_gap_{i}", 5, 90)
            for i in range(burst_sizes[0] - 1)]
    gap2 = [deterministic_int(seed, key + f"|burst2_gap_{i}", 5, 90)
            for i in range(burst_sizes[1] - 1)]
    burst2_span = sum(gap2)
    first_original = min(group["original_times"])
    midnight = datetime.combine(first_original.date(), time.min)
    end_of_day = midnight + timedelta(days=1) - timedelta(seconds=1)

    initial_offset = deterministic_int(seed, key + "|start_offset", 0, 59)
    # Search a bounded deterministic set of anchors. Moving the anchor back is
    # permitted only within the same calendar day to preserve all date values.
    for shift_minutes in range(0, 360):
        anchor = first_original.replace(second=0, microsecond=0)
        anchor = anchor + timedelta(seconds=initial_offset) - timedelta(minutes=shift_minutes)
        if anchor < midnight:
            break

        burst1_times = [anchor]
        for gap in gap1:
            burst1_times.append(burst1_times[-1] + timedelta(seconds=gap))
        last_first_burst = burst1_times[-1]
        max_inter_gap = int((end_of_day - last_first_burst).total_seconds()) - burst2_span
        if max_inter_gap < 900:
            continue
        between_gap = deterministic_int(
            seed, key + "|between_bursts", 900, min(3600, max_inter_gap)
        )
        burst2_start = last_first_burst + timedelta(seconds=between_gap)
        burst2_times = [burst2_start]
        for gap in gap2:
            burst2_times.append(burst2_times[-1] + timedelta(seconds=gap))
        candidate_times = burst1_times + burst2_times

        if candidate_times[-1] > end_of_day:
            continue
        if any(t in unchanged_by_user[user_id] or t in reserved_by_user[user_id]
               for t in candidate_times):
            continue
        # Every selected row must receive a genuinely changed timestamp.
        if any(t == original for t, original in zip(candidate_times, group["original_times"])):
            continue

        return candidate_times, burst_sizes, gap1, between_gap, gap2, shift_minutes

    raise RuntimeError(f"Could not create collision-free same-day bursts for {key}")


def generate_v3(input_path: Path, output_path: Path, seed: int = DEFAULT_SEED) -> dict:
    input_path, output_path = Path(input_path), Path(output_path)
    fields, rows = load_rows(input_path)
    groups = select_velocity_groups(rows)
    if len(groups) != EXPECTED_GROUPS:
        raise ValueError(f"Expected {EXPECTED_GROUPS} user-day clusters; found {len(groups)}")

    changed_indices = set(i for group in groups for i in group["indices"])
    if len(changed_indices) != EXPECTED_CHANGED:
        raise ValueError(f"Expected {EXPECTED_CHANGED} selected rows; found {len(changed_indices)}")

    unchanged_by_user = defaultdict(set)
    for i, row in enumerate(rows):
        if i not in changed_indices:
            unchanged_by_user[row["user_id"]].add(datetime.fromisoformat(row["timestamp"]))
    reserved_by_user = defaultdict(set)
    output_rows = [dict(row) for row in rows]
    manifest_groups = []

    for group in groups:
        result = build_group_times(group, seed, reserved_by_user, unchanged_by_user)
        times, sizes, gap1, between_gap, gap2, shift = result
        for idx, ts in zip(group["indices"], times):
            output_rows[idx]["timestamp"] = ts.isoformat(timespec="seconds")
            reserved_by_user[group["user_id"]].add(ts)
        manifest_groups.append({
            "user_id": group["user_id"],
            "date": group["day"],
            "transaction_ids": group["txn_ids"],
            "burst_sizes": list(sizes),
            "burst_1_gaps_seconds": gap1,
            "between_bursts_gap_seconds": between_gap,
            "burst_2_gaps_seconds": gap2,
            "anchor_shift_minutes_before_original_cluster_minute": shift,
        })

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields, lineterminator="\n", extrasaction="raise")
        writer.writeheader()
        writer.writerows(output_rows)

    # Validate the written bytes by reading them again, not just in-memory rows.
    out_fields, written_rows = load_rows(output_path)
    if out_fields != fields or len(written_rows) != len(rows):
        raise AssertionError("Written output does not match input schema/row count")
    changed = 0
    for i, (before, after) in enumerate(zip(rows, written_rows)):
        for col in fields:
            if col != "timestamp" and before[col] != after[col]:
                raise AssertionError(f"Non-timestamp field changed: row {i}, column {col}")
        changed += before["timestamp"] != after["timestamp"]
    if changed != EXPECTED_CHANGED:
        raise AssertionError(f"Expected {EXPECTED_CHANGED} changed timestamps; found {changed}")

    manifest_path = output_path.with_name(output_path.stem + "_manifest.json")
    manifest = {
        "dataset": output_path.name,
        "source_dataset": input_path.name,
        "seed": seed,
        "generation_method": "SHA-256 keyed deterministic timestamp construction; not a recreation of v2",
        "rows": len(rows),
        "columns": fields,
        "velocity_user_day_groups": len(groups),
        "changed_timestamps": changed,
        "unchanged_columns": [c for c in fields if c != "timestamp"],
        "source_sha256": sha256_file(input_path),
        "output_sha256": sha256_file(output_path),
        "groups": manifest_groups,
    }
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path, help="Path to preserved v1 CSV")
    parser.add_argument("--output", required=True, type=Path, help="Path for new v3 CSV")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    args = parser.parse_args()
    manifest = generate_v3(args.input, args.output, args.seed)
    print(json.dumps({k: manifest[k] for k in (
        "dataset", "seed", "rows", "velocity_user_day_groups",
        "changed_timestamps", "source_sha256", "output_sha256"
    )}, indent=2))
    print(f"Manifest: {args.output.with_name(args.output.stem + '_manifest.json')}")


if __name__ == "__main__":
    main()
