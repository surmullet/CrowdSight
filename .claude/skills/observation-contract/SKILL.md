---
name: observation-contract
description: Use when touching contracts/v1/ (the crowd-frame-observation schema or its fixtures) or the consumers in service/domain/ - validator.py, aggregation.py, freshness.py, zones.py. Covers the quality-state table, count rules, hash/provenance rules, and the six canonical fixtures.
---

# The v1 observation contract

`contracts/v1/crowd-frame-observation.schema.json` is the **AI/ML producer's per-frame output**. The AI/ML lead approved the producer baseline on 2026-09-26.

> **Ask the maintainer before changing the schema's shape or field names.** Any breaking field change requires a new contract version plus synchronized fixtures and consumer updates. This is not a file to "clean up".

## Quality states — the core safety rule

| Quality | Meaning | Zone-count behaviour |
|---|---|---|
| `VALID` | Usable frame, `fully_observed_zones` covers **every** configured zone. | Any nonnegative count, including a **genuine zero**. |
| `PARTIAL` | Only IDs in `fully_observed_zones` have complete usable coverage (nonempty proper subset). | Count **only** the listed zones; every other zone is unavailable. |
| `UNKNOWN` | Failed, unreadable, unsupported, or unusable observation. | **No** detections, **no** counts. Never substitute zero. |
| `STALE` | Evidence exceeds the service freshness policy. | **No** current detections or counts. Historical replay alone is not stale. |

- If no configured zone is fully observable -> `UNKNOWN`.
- `UNKNOWN` and `STALE` carry **no** detections and **no** `fully_observed_zones`.
- **An unavailable count is not zero.** A fully observed empty zone and missing evidence must be distinguishable end to end.
- An empty but well-formed detector result **is** a genuine zero for that frame. A missing result, malformed box/score, or inconsistent tracker output is an **inference failure** -> `UNKNOWN` or fail the job, never a zero count.

## Field rules

- `frame_index` is **zero-based**. `media_time_s` is elapsed time in the **source recording**, not wall-clock.
- `captured_at` is `null` for replay unless the source supplies a real capture timestamp. Replay time is not capture UTC.
- `bbox_xyxy` = `[x1,y1,x2,y2]` in **original-frame pixels**, right/bottom edges **exclusive**.
- `x`,`y` are normalized `[0,1]` **bottom-centre** anchors of the box. Use the same original dimensions when scaling overlays.
- `confidence` is an **uncalibrated raw detector score** — not a probability of correctness, never shown as a percentage. The `0.25` cutoff is an inference setting, not a site threshold.
- `track_id` is `null` for detector-only output. A non-null ID requires the matching `tracker_config_sha256` and is temporary within one session.
- `registration_valid: false` -> geographic projection and people/m² density are **unavailable**; an `IMAGE_SPACE` heat map is still allowed.

## Provenance / hashes

Persist `source_id`, `session_id`, `model_profile_id`, `model_profile_sha256`, `checkpoint_sha256`, and `tracker_config_sha256` **with the results**. Validate profile and checkpoint identity at the model boundary (`service/pipeline/model_boundary.py`); a hash mismatch is an error, not a warning.

## The six canonical fixtures

`contracts/v1/fixtures/crowd-frame-observation.<name>.json`, exposed as pytest fixtures in `tests/conftest.py` (`fixture_valid`, `fixture_zero`, `fixture_partial`, `fixture_unknown`, `fixture_stale`, `fixture_tracked`, and `all_six_fixtures`):

| Fixture | Represents |
|---|---|
| `valid` | One person, full zone coverage |
| `zero` | Fully observed, genuinely zero people |
| `partial` | Partial zone coverage |
| `unknown` | Unavailable frame |
| `stale` | Expired observation |
| `tracked` | Run-local tracked IDs |

Use these instead of real inference. If you add a quality/geometry case, add a fixture **and** cover it in `tests/unit/test_two_stage_validator.py`.

## Two-stage validation

JSON Schema checks structure and local field constraints only. A consumer **must additionally**:

1. Compare `fully_observed_zones` with the versioned configured zone set (`VALID`: exact coverage; `PARTIAL`: nonempty proper subset).
2. Verify box/image geometry and artifact hashes.
3. Apply freshness at its trust boundary (`domain/freshness.py`).

A producer must never infer complete zone coverage from a successful detector call alone — the video/application layer supplies coverage.

## After any change here

```bash
.venv/Scripts/python.exe -m pytest tests/unit/test_two_stage_validator.py tests/unit/test_aggregation.py \
    tests/unit/test_freshness.py tests/property/ -v
bash scripts/ai/verify.sh --full
```
