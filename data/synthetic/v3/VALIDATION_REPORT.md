# Behavioral v3 Validation Report

**Status: PASS** — v3 was generated and independently checked against the uploaded v1 baseline.

## Source and output integrity

| Check | Result |
|---|---:|
| Rows in v1 / v2 / v3 | 23,890 / 23,890 / 23,890 |
| Columns | 13 (same names and order in all three files) |
| Unique transaction IDs in v1 / v3 | 23,890 / 23,890 |
| Users in v1 / v3 | 120 / 120 |
| Timestamp values changed from v1 | 150 |
| Non-timestamp columns changed | 0 |
| Rows moved to a different calendar date | 0 |
| Missing amount values in v1 / v3 | 3 / 3 |
| Missing balance values in v1 / v3 | 325 / 325 |
| v1 / v2 / v3 fraud positives | 179 / 179 / 179 |
| Duplicate (user_id, timestamp) rows v1 / v3 | 50 / 0 |

All non-timestamp CSV field values were compared cell-by-cell as parsed CSV strings, including blanks/null representations. Every non-timestamp field matched v1 exactly.

## Velocity pattern

- User-day groups: 25
- Transactions timestamp-adjusted: 150
- Burst partitions (first + second burst): 2+4: 10, 3+3: 6, 4+2: 9
- Within-burst gaps: 100 observed, minimum 5 seconds, maximum 90 seconds; required range 5–90 seconds.
- Between-burst gaps: 25 observed, minimum 1064 seconds, maximum 3437 seconds; required range 900–3600 seconds.
- All generated timestamps remain on their source transaction's original date.

## SHA-256

- v1: `f087666a2bd0344de3a85286ede9c89f86dfa188749b4066ce61cee7b6f9b3a7`
- v2: `3fb7cdb27467e67456a2aa0980b8f7906c03828e1d44167a8fe67bafab228d90`
- v3: `66e0ac84a99cdf215ad47fa32a2887d27fde340124005bebe30dc957b50a24c1`

The v1 digest matches the source-v1 digest previously documented for this dataset; the v2 digest matches the previously recorded v2 digest.

## Reproducibility

`python -m unittest discover -s tests -v` passed all 3 tests, including byte-identical outputs from two runs with seed `20261126`, exact non-timestamp field preservation, 150 changed timestamps, and the burst timing constraints.

## Scope note

v3 is a new seeded generation using the documented timing constraints. It does not claim to recreate the unavailable v2 generator or v2's unknown random seed. No model training or model-artifact changes were performed.
