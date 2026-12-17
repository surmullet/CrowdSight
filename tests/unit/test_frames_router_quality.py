"""Tests for the frame observation endpoints, focused on quality-state safety.

The invariant under test throughout: UNKNOWN and STALE must never surface as a
zero count. An unavailable count is null plus an availability label, so that a
genuinely observed empty zone stays distinguishable from missing evidence.
"""
from __future__ import annotations

from collections.abc import Generator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from crowdsight.service.api.app import create_app
from crowdsight.service.api.deps import get_db_manager, init_service_dependencies
from crowdsight.service.storage.models import (
    MediaAssetRecord,
    ObservationRecord,
    SessionRecord,
    ZoneResultRecord,
    ZoneSetRecord,
    ZoneSetVersionRecord,
)
from tests.conftest import seed_users_and_authenticate

SESSION_ID = "11111111-1111-1111-1111-111111111111"


def _observation_payload(
    *,
    frame_index: int,
    media_time_s: float,
    quality: str,
    fully_observed_zones: list[str],
    detections: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build a v1-shaped observation payload matching the contract fixtures."""
    return {
        "source_id": "demo-camera-01",
        "session_id": SESSION_ID,
        "model_profile_id": "crowd_best_local_v2",
        "model_profile_sha256": "a" * 64,
        "checkpoint_sha256": "b" * 64,
        "tracker_config_sha256": None,
        "frame_index": frame_index,
        "media_time_s": media_time_s,
        "captured_at": None,
        "image_width": 1920,
        "image_height": 1080,
        "observation_valid": quality in ("VALID", "PARTIAL"),
        "registration_valid": False,
        "fully_observed_zones": fully_observed_zones,
        "confidence_semantics": "RAW_MODEL_SCORE",
        "quality": quality,
        "detections": detections or [],
    }


@pytest.fixture
def frames_context(tmp_path: Path) -> Generator[TestClient, None, None]:
    media_dir = tmp_path / "media"
    artifacts_dir = tmp_path / "artifacts"
    media_dir.mkdir()
    artifacts_dir.mkdir()

    init_service_dependencies(
        db_url=f"sqlite:///{tmp_path / 'frames.db'}",
        media_dir=media_dir,
        artifacts_dir=artifacts_dir,
    )
    app = create_app()
    client = seed_users_and_authenticate(TestClient(app))

    with get_db_manager().get_session() as db:
        asset = MediaAssetRecord(
            display_name="Clip",
            relpath="clip.mp4",
            sha256="c" * 64,
            duration_s=10.0,
            fps=25.0,
            frame_count=250,
            width=1920,
            height=1080,
            codec="avc1",
            browser_playable=True,
        )
        db.add(asset)
        db.flush()

        zone_set = ZoneSetRecord(id="gates", name="Gates")
        db.add(zone_set)
        db.flush()
        zsv = ZoneSetVersionRecord(
            id="gates-v1",
            zone_set_id=zone_set.id,
            version=1,
            image_width=1920,
            image_height=1080,
            polygon_data={
                "zones": [
                    {"zone_id": "north-gate", "polygon": [[0, 0], [100, 0], [100, 100], [0, 100]]},
                    {"zone_id": "south-gate", "polygon": [[200, 200], [300, 200], [300, 300], [200, 300]]},
                ]
            },
            sha256="d" * 64,
        )
        db.add(zsv)
        db.flush()

        db.add(
            SessionRecord(
                id=SESSION_ID,
                media_asset_id=asset.id,
                zone_set_version_id=zsv.id,
                model_profile_id="crowd_best_local_v2",
                model_profile_sha256="a" * 64,
                checkpoint_sha256="b" * 64,
                status="COMPLETED",
            )
        )
        db.flush()

        # VALID frame at t=1.0 with a real zero and a real count.
        db.add(
            ObservationRecord(
                session_id=SESSION_ID,
                frame_index=25,
                media_time_s=1.0,
                quality="VALID",
                payload_v1=_observation_payload(
                    frame_index=25,
                    media_time_s=1.0,
                    quality="VALID",
                    fully_observed_zones=["north-gate", "south-gate"],
                    detections=[
                        {
                            "track_id": None,
                            # x,y must be the normalized bottom-centre of bbox_xyxy:
                            # ((950.4+1008.0)/2)/1920 = 0.51, 777.6/1080 = 0.72
                            "x": 0.51,
                            "y": 0.72,
                            "confidence": 0.87,
                            "bbox_xyxy": [950.4, 600.0, 1008.0, 777.6],
                        }
                    ],
                ),
            )
        )
        db.add_all(
            [
                ZoneResultRecord(
                    session_id=SESSION_ID,
                    frame_index=25,
                    media_time_s=1.0,
                    zone_id="north-gate",
                    availability="COUNTED",
                    visible_count=1,
                ),
                ZoneResultRecord(
                    session_id=SESSION_ID,
                    frame_index=25,
                    media_time_s=1.0,
                    zone_id="south-gate",
                    availability="COUNTED",
                    visible_count=0,  # genuine, fully observed zero
                ),
            ]
        )

        # PARTIAL frame at t=2.0: only north-gate is fully observed.
        db.add(
            ObservationRecord(
                session_id=SESSION_ID,
                frame_index=50,
                media_time_s=2.0,
                quality="PARTIAL",
                payload_v1=_observation_payload(
                    frame_index=50,
                    media_time_s=2.0,
                    quality="PARTIAL",
                    fully_observed_zones=["north-gate"],
                ),
            )
        )
        db.add_all(
            [
                ZoneResultRecord(
                    session_id=SESSION_ID,
                    frame_index=50,
                    media_time_s=2.0,
                    zone_id="north-gate",
                    availability="COUNTED",
                    visible_count=3,
                ),
                ZoneResultRecord(
                    session_id=SESSION_ID,
                    frame_index=50,
                    media_time_s=2.0,
                    zone_id="south-gate",
                    availability="NOT_FULLY_OBSERVED",
                    visible_count=None,
                ),
            ]
        )

        # UNKNOWN frame at t=3.0: no evidence at all.
        db.add(
            ObservationRecord(
                session_id=SESSION_ID,
                frame_index=75,
                media_time_s=3.0,
                quality="UNKNOWN",
                reason_code="DECODE_FAILURE",
                payload_v1=_observation_payload(
                    frame_index=75,
                    media_time_s=3.0,
                    quality="UNKNOWN",
                    fully_observed_zones=[],
                ),
            )
        )
        db.add_all(
            [
                ZoneResultRecord(
                    session_id=SESSION_ID,
                    frame_index=75,
                    media_time_s=3.0,
                    zone_id=zone,
                    availability="UNKNOWN",
                    visible_count=None,
                )
                for zone in ("north-gate", "south-gate")
            ]
        )
        db.commit()

    yield client


# --- UNKNOWN / STALE never become zero --------------------------------------


def test_unknown_frame_never_yields_zero_count(frames_context: TestClient) -> None:
    """The central safety rule: UNKNOWN reports null counts, never 0."""
    resp = frames_context.get(
        f"/api/v1/sessions/{SESSION_ID}/frames/at", params={"t": 3.0, "max_gap_s": 2.0}
    )
    assert resp.status_code == 200
    body = resp.json()

    assert body["quality"] == "UNKNOWN"
    assert body["zones"], "zones must still be reported, as unavailable"
    for zone in body["zones"]:
        assert zone["visible_count"] is None, (
            f"UNKNOWN zone {zone['zone_id']} reported {zone['visible_count']}, "
            "must be null - never a zero count"
        )
        assert zone["availability"] != "COUNTED"
    assert body["observation"]["detections"] == []
    assert body["observation"]["fully_observed_zones"] == []


def test_stale_frame_never_yields_zero_count(frames_context: TestClient) -> None:
    """Querying far past the freshness gap must degrade to STALE, not to zero."""
    resp = frames_context.get(
        f"/api/v1/sessions/{SESSION_ID}/frames/at",
        params={"t": 9.5, "max_gap_s": 0.5},
    )
    assert resp.status_code == 200
    body = resp.json()

    assert body["quality"] == "STALE"
    assert body["freshness"] != "FRESH"
    for zone in body["zones"]:
        assert zone["visible_count"] is None, "STALE must not report a count"
        assert zone["availability"] == "STALE"
    assert body["observation"]["detections"] == [], "STALE carries no detections"


def test_stale_overrides_a_previously_valid_frame(frames_context: TestClient) -> None:
    """A VALID frame queried beyond the gap becomes STALE and loses its counts.

    Guards against replaying an old count as if it were current.
    """
    fresh = frames_context.get(
        f"/api/v1/sessions/{SESSION_ID}/frames/at", params={"t": 1.0, "max_gap_s": 2.0}
    ).json()
    assert fresh["quality"] == "VALID"
    assert any(z["visible_count"] == 1 for z in fresh["zones"])

    stale = frames_context.get(
        f"/api/v1/sessions/{SESSION_ID}/frames/at",
        params={"t": 1.0 + 5.0, "max_gap_s": 0.5},
    ).json()
    assert stale["quality"] == "STALE"
    assert all(z["visible_count"] is None for z in stale["zones"])


# --- VALID: a genuine zero is preserved --------------------------------------


def test_valid_frame_preserves_genuine_zero(frames_context: TestClient) -> None:
    """A fully observed empty zone must report 0, distinct from unavailable."""
    resp = frames_context.get(
        f"/api/v1/sessions/{SESSION_ID}/frames/at", params={"t": 1.0, "max_gap_s": 2.0}
    )
    assert resp.status_code == 200
    zones = {z["zone_id"]: z for z in resp.json()["zones"]}

    assert zones["south-gate"]["visible_count"] == 0
    assert zones["south-gate"]["availability"] == "COUNTED"
    assert zones["north-gate"]["visible_count"] == 1


def test_density_always_unavailable_without_calibration(
    frames_context: TestClient,
) -> None:
    """registration_valid is false, so metric density stays unavailable."""
    resp = frames_context.get(
        f"/api/v1/sessions/{SESSION_ID}/frames/at", params={"t": 1.0, "max_gap_s": 2.0}
    )
    for zone in resp.json()["zones"]:
        assert zone["density_people_per_m2"] is None
        assert zone["density_status"] == "UNAVAILABLE_NO_CALIBRATION"


def test_confidence_is_raw_model_score(frames_context: TestClient) -> None:
    """Confidence must travel as a raw, uncalibrated score."""
    resp = frames_context.get(
        f"/api/v1/sessions/{SESSION_ID}/frames/at", params={"t": 1.0, "max_gap_s": 2.0}
    )
    observation = resp.json()["observation"]
    assert observation["confidence_semantics"] == "RAW_MODEL_SCORE"
    assert observation["detections"][0]["confidence"] == 0.87


def test_provenance_hashes_persisted_with_results(frames_context: TestClient) -> None:
    """Profile and checkpoint hashes must survive persistence."""
    resp = frames_context.get(
        f"/api/v1/sessions/{SESSION_ID}/frames/at", params={"t": 1.0, "max_gap_s": 2.0}
    )
    observation = resp.json()["observation"]
    assert observation["model_profile_sha256"] == "a" * 64
    assert observation["checkpoint_sha256"] == "b" * 64
    assert observation["model_profile_id"] == "crowd_best_local_v2"


# --- PARTIAL counts only fully observed zones --------------------------------


def test_partial_counts_only_fully_observed_zones(frames_context: TestClient) -> None:
    """PARTIAL: listed zones carry counts, the rest are explicitly unavailable."""
    resp = frames_context.get(
        f"/api/v1/sessions/{SESSION_ID}/frames/at", params={"t": 2.0, "max_gap_s": 2.0}
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["quality"] == "PARTIAL"

    zones = {z["zone_id"]: z for z in body["zones"]}
    assert zones["north-gate"]["visible_count"] == 3
    assert zones["north-gate"]["availability"] == "COUNTED"
    assert zones["south-gate"]["visible_count"] is None, (
        "a zone absent from fully_observed_zones must not carry a count"
    )
    assert zones["south-gate"]["availability"] == "NOT_FULLY_OBSERVED"
    assert body["observation"]["fully_observed_zones"] == ["north-gate"]


# --- Range query -------------------------------------------------------------


def test_frames_in_range_filters_by_media_time(frames_context: TestClient) -> None:
    resp = frames_context.get(
        f"/api/v1/sessions/{SESSION_ID}/frames",
        params={"from_t": 0.0, "to_t": 2.5, "limit": 100},
    )
    assert resp.status_code == 200
    payloads = resp.json()
    times = [p["media_time_s"] for p in payloads]
    assert times == sorted(times), "results must be ordered by media_time_s"
    assert 3.0 not in times, "an out-of-window frame must be excluded"
    assert {1.0, 2.0}.issubset(set(times))


def test_frames_in_range_respects_limit(frames_context: TestClient) -> None:
    resp = frames_context.get(
        f"/api/v1/sessions/{SESSION_ID}/frames",
        params={"from_t": 0.0, "to_t": 100.0, "limit": 1},
    )
    assert resp.status_code == 200
    assert len(resp.json()) == 1


def test_frames_in_range_rejects_out_of_bounds_limit(
    frames_context: TestClient,
) -> None:
    for limit in (0, 501):
        resp = frames_context.get(
            f"/api/v1/sessions/{SESSION_ID}/frames",
            params={"from_t": 0.0, "to_t": 10.0, "limit": limit},
        )
        assert resp.status_code == 422


def test_frames_endpoints_404_for_unknown_session(frames_context: TestClient) -> None:
    missing = "99999999-9999-9999-9999-999999999999"
    assert frames_context.get(f"/api/v1/sessions/{missing}/frames").status_code == 404
    assert (
        frames_context.get(
            f"/api/v1/sessions/{missing}/frames/at", params={"t": 1.0}
        ).status_code
        == 404
    )


def test_frame_at_time_404_when_session_has_no_observations(
    frames_context: TestClient,
) -> None:
    """A session with no observations must 404, not fabricate an empty frame."""
    empty_id = "22222222-2222-2222-2222-222222222222"
    with get_db_manager().get_session() as db:
        template = db.get(SessionRecord, SESSION_ID)
        assert template is not None
        db.add(
            SessionRecord(
                id=empty_id,
                media_asset_id=template.media_asset_id,
                zone_set_version_id=template.zone_set_version_id,
                model_profile_id=template.model_profile_id,
                model_profile_sha256=template.model_profile_sha256,
                checkpoint_sha256=template.checkpoint_sha256,
                status="PENDING",
            )
        )
        db.commit()

    resp = frames_context.get(
        f"/api/v1/sessions/{empty_id}/frames/at", params={"t": 1.0}
    )
    assert resp.status_code == 404
    assert "No observations found" in resp.json()["detail"]


def test_frame_at_time_rejects_negative_t(frames_context: TestClient) -> None:
    resp = frames_context.get(
        f"/api/v1/sessions/{SESSION_ID}/frames/at", params={"t": -1.0}
    )
    assert resp.status_code == 422


def test_nearest_frame_selection(frames_context: TestClient) -> None:
    """t=1.9 must snap to the 2.0 observation, not the 1.0 one."""
    resp = frames_context.get(
        f"/api/v1/sessions/{SESSION_ID}/frames/at",
        params={"t": 1.9, "max_gap_s": 2.0},
    )
    assert resp.status_code == 200
    assert resp.json()["frame_index"] == 50
