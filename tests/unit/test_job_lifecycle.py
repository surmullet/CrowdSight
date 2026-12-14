"""Job lifecycle tests: cancellation, failure states, and detector errors.

No real video decoding and no real model inference: the pipeline is driven
with the synthetic detector or patched outright.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select

from crowdsight.service.jobs.runner import JobManager
from crowdsight.service.storage.database import DatabaseManager
from crowdsight.service.storage.media_registry import MediaRegistry
from crowdsight.service.storage.models import (
    SessionRecord,
    ZoneSetRecord,
    ZoneSetVersionRecord,
)
from tests.e2e.test_synthetic_video_e2e import generate_synthetic_video


@pytest.fixture
def job_env(tmp_path: Path) -> tuple[JobManager, DatabaseManager, str]:
    """A JobManager with one registered video and a QUEUED session."""
    db = DatabaseManager(f"sqlite:///{tmp_path}/lifecycle.db")
    db.init_db()
    media_dir = tmp_path / "media"
    media_dir.mkdir()

    video = media_dir / "clip.mp4"
    generate_synthetic_video(video, num_frames=8, width=160, height=120)

    registry = MediaRegistry(media_dir, db)
    asset = registry.register_file(video, display_name="Clip")
    manager = JobManager(db, registry)

    with db.get_session() as session:
        session.add(ZoneSetRecord(id="zs-life", name="Lifecycle"))
        session.flush()
        zsv = ZoneSetVersionRecord(
            id="zsv-life",
            zone_set_id="zs-life",
            version=1,
            image_width=160,
            image_height=120,
            polygon_data={
                "zones": [
                    {
                        "zone_id": "zone-a",
                        "name": "Zone A",
                        "vertices": [[0, 0], [160, 0], [160, 120], [0, 120]],
                    }
                ]
            },
            sha256="b" * 64,
        )
        session.add(zsv)
        session.flush()
        session.add(
            SessionRecord(
                id="sess-life",
                media_asset_id=asset.id,
                zone_set_version_id="zsv-life",
                model_profile_id="crowd_best_local_v2",
                model_profile_sha256="c" * 64,
                checkpoint_sha256="d" * 64,
                status="QUEUED",
                synthetic=True,
                options={"frame_stride": 1},
            )
        )

    return manager, db, "sess-life"


# --- Cancellation ------------------------------------------------------------


def test_request_cancellation_marks_queued_job(
    job_env: tuple[JobManager, DatabaseManager, str],
) -> None:
    manager, db, session_id = job_env

    assert manager.request_cancellation(session_id) is True
    assert manager.is_cancelled(session_id) is True

    with db.get_session() as session:
        assert session.get(SessionRecord, session_id).status == "CANCELLING"


def test_request_cancellation_rejects_completed_job(
    job_env: tuple[JobManager, DatabaseManager, str],
) -> None:
    """A finished job cannot be cancelled, so the DB status must not change."""
    manager, db, session_id = job_env
    with db.get_session() as session:
        session.get(SessionRecord, session_id).status = "COMPLETED"

    assert manager.request_cancellation(session_id) is False
    with db.get_session() as session:
        assert session.get(SessionRecord, session_id).status == "COMPLETED"


def test_request_cancellation_for_unknown_session(
    job_env: tuple[JobManager, DatabaseManager, str],
) -> None:
    manager, _, _ = job_env
    assert manager.request_cancellation("no-such-session") is False


def test_clear_cancellation(job_env: tuple[JobManager, DatabaseManager, str]) -> None:
    manager, _, session_id = job_env
    manager.request_cancellation(session_id)
    assert manager.is_cancelled(session_id) is True

    manager.clear_cancellation(session_id)
    assert manager.is_cancelled(session_id) is False

    # Idempotent: clearing twice must not raise.
    manager.clear_cancellation(session_id)


def test_cancellation_is_cleared_after_run(
    job_env: tuple[JobManager, DatabaseManager, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The cancellation flag must not leak into a later run of the same id."""
    manager, _, session_id = job_env
    manager.request_cancellation(session_id)

    monkeypatch.setattr(
        "crowdsight.service.jobs.runner.SessionPipeline.run",
        lambda self, cancellation_check=None: "CANCELLED",
    )
    assert manager.run_session_job(session_id, detector=object()) == "CANCELLED"
    assert manager.is_cancelled(session_id) is False, "flag must be cleared in finally"


# --- Failure states ----------------------------------------------------------


def test_run_unknown_session_raises(
    job_env: tuple[JobManager, DatabaseManager, str],
) -> None:
    manager, _, _ = job_env
    with pytest.raises(ValueError, match="Session not found"):
        manager.run_session_job("no-such-session", detector=object())


def test_missing_zone_version_is_prevented_by_foreign_key(
    job_env: tuple[JobManager, DatabaseManager, str],
) -> None:
    """A session cannot reference a non-existent zone-set version.

    runner.py guards this with an explicit ValueError, but the FK constraint
    makes the dangling state unreachable in the first place. This pins the
    stronger guarantee: provenance of the configured zone set cannot be broken
    by an update.
    """
    from sqlalchemy.exc import IntegrityError

    manager, db, session_id = job_env

    with pytest.raises(IntegrityError):
        with db.get_session() as session:
            session.get(SessionRecord, session_id).zone_set_version_id = "ghost-version"

    # The session is still intact and runnable.
    with db.get_session() as session:
        assert session.get(SessionRecord, session_id).zone_set_version_id == "zsv-life"


def test_pipeline_exception_marks_job_failed(
    job_env: tuple[JobManager, DatabaseManager, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A pipeline crash must become an actionable FAILED state, never a zero count."""
    manager, db, session_id = job_env

    def boom(self: Any, cancellation_check: Any = None) -> str:
        raise RuntimeError("inference exploded")

    monkeypatch.setattr("crowdsight.service.jobs.runner.SessionPipeline.run", boom)

    assert manager.run_session_job(session_id, detector=object()) == "FAILED"

    with db.get_session() as session:
        job = session.get(SessionRecord, session_id)
        assert job.status == "FAILED"
        assert job.error_code == "INFERENCE_PIPELINE_ERROR"
        assert "inference exploded" in job.user_action_hint


def test_detector_initialization_failure_marks_job_failed(
    job_env: tuple[JobManager, DatabaseManager, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A detector that cannot be built must fail the job with a hint."""
    manager, db, session_id = job_env

    def bad_detector(self: Any, **kwargs: Any) -> Any:
        raise RuntimeError("checkpoint missing")

    monkeypatch.setattr(
        "crowdsight.service.pipeline.model_boundary.ModelBoundaryService.create_detector",
        bad_detector,
    )

    assert manager.run_session_job(session_id) == "FAILED"

    with db.get_session() as session:
        job = session.get(SessionRecord, session_id)
        assert job.status == "FAILED"
        assert job.error_code == "DETECTOR_INITIALIZATION_FAILED"
        assert "checkpoint missing" in job.user_action_hint


def test_model_boundary_error_preserves_error_code(
    job_env: tuple[JobManager, DatabaseManager, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A ModelBoundaryError's own code must reach the job record.

    Hash mismatches surface here, so the specific code must not be flattened
    into a generic failure.
    """
    manager, db, session_id = job_env
    from crowdsight.service.pipeline.model_boundary import ModelBoundaryError

    def raise_boundary(self: Any, **kwargs: Any) -> Any:
        raise ModelBoundaryError(
            code="CHECKPOINT_HASH_MISMATCH",
            message="Checkpoint SHA-256 does not match the selected profile.",
        )

    monkeypatch.setattr(
        "crowdsight.service.pipeline.model_boundary.ModelBoundaryService.create_detector",
        raise_boundary,
    )

    assert manager.run_session_job(session_id) == "FAILED"

    with db.get_session() as session:
        job = session.get(SessionRecord, session_id)
        assert job.status == "FAILED"
        assert job.error_code == "CHECKPOINT_HASH_MISMATCH"
        assert "SHA-256" in job.user_action_hint


# --- Successful run ----------------------------------------------------------


def test_successful_synthetic_run_completes(
    job_env: tuple[JobManager, DatabaseManager, str],
) -> None:
    """End to end with the synthetic detector: status becomes terminal."""
    manager, db, session_id = job_env

    status = manager.run_session_job(session_id)

    assert status in ("COMPLETED", "COMPLETED_WITH_GAPS"), status
    with db.get_session() as session:
        job = session.get(SessionRecord, session_id)
        assert job.status == status
        assert job.processed_frames > 0, "progress must be recorded"
        assert job.error_code is None


def test_run_sets_status_to_running_before_work(
    job_env: tuple[JobManager, DatabaseManager, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The job must be observably RUNNING while the pipeline executes."""
    manager, db, session_id = job_env
    observed: list[str] = []

    def record_status(self: Any, cancellation_check: Any = None) -> str:
        with db.get_session() as session:
            observed.append(session.get(SessionRecord, session_id).status)
        return "COMPLETED"

    monkeypatch.setattr(
        "crowdsight.service.jobs.runner.SessionPipeline.run", record_status
    )
    manager.run_session_job(session_id, detector=object())

    assert observed == ["RUNNING"]


def test_recover_orphaned_jobs_is_noop_without_orphans(
    job_env: tuple[JobManager, DatabaseManager, str],
) -> None:
    manager, db, session_id = job_env
    with db.get_session() as session:
        session.get(SessionRecord, session_id).status = "COMPLETED"

    assert manager.recover_orphaned_jobs() == 0


def test_recovery_leaves_queued_jobs_alone(
    job_env: tuple[JobManager, DatabaseManager, str],
) -> None:
    """A QUEUED job has not started, so recovery must not fail it."""
    manager, db, session_id = job_env

    assert manager.recover_orphaned_jobs() == 0
    with db.get_session() as session:
        assert session.get(SessionRecord, session_id).status == "QUEUED"


def test_frame_stride_option_is_honoured(
    job_env: tuple[JobManager, DatabaseManager, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Options must reach the pipeline rather than being silently dropped."""
    manager, db, session_id = job_env
    with db.get_session() as session:
        session.get(SessionRecord, session_id).options = {
            "frame_stride": 3,
            "db_batch_size": 7,
        }

    captured: dict[str, Any] = {}
    original_init = __import__(
        "crowdsight.service.pipeline.runner", fromlist=["SessionPipeline"]
    ).SessionPipeline.__init__

    def spy_init(self: Any, **kwargs: Any) -> None:
        captured.update(kwargs)
        original_init(self, **kwargs)

    monkeypatch.setattr(
        "crowdsight.service.jobs.runner.SessionPipeline.__init__", spy_init
    )
    monkeypatch.setattr(
        "crowdsight.service.jobs.runner.SessionPipeline.run",
        lambda self, cancellation_check=None: "COMPLETED",
    )

    manager.run_session_job(session_id, detector=object())

    assert captured["frame_stride"] == 3
    assert captured["db_batch_size"] == 7


def test_audit_log_written_for_each_recovered_job(
    job_env: tuple[JobManager, DatabaseManager, str],
) -> None:
    from crowdsight.service.storage.models import AuditLogRecord

    manager, db, session_id = job_env
    with db.get_session() as session:
        session.get(SessionRecord, session_id).status = "RUNNING"

    assert manager.recover_orphaned_jobs() == 1

    with db.get_session() as session:
        logs = list(
            session.scalars(
                select(AuditLogRecord).where(
                    AuditLogRecord.action == "JOB_RECOVERED_FROM_CRASH"
                )
            )
        )
        assert len(logs) == 1
        assert logs[0].entity_id == session_id
        assert logs[0].entity_type == "session"
