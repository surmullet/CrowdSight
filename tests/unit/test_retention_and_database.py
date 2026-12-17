"""Tests for retention purging and database URL/engine configuration.

All databases are SQLite in a temp dir. The Postgres cases only assert on URL
normalisation and engine configuration; no Postgres server is contacted.
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path

import pytest
from sqlalchemy import select

from crowdsight.service.artifacts.store import ArtifactStore
from crowdsight.service.storage.database import DatabaseManager
from crowdsight.service.storage.models import (
    ArtifactRecord,
    AuditLogRecord,
    MediaAssetRecord,
    NoteRecord,
    ObservationRecord,
    SessionRecord,
    ZoneResultRecord,
    ZoneSetRecord,
    ZoneSetVersionRecord,
)
from crowdsight.service.storage.retention import RetentionManager


@pytest.fixture
def retention_env(
    tmp_path: Path,
) -> tuple[RetentionManager, DatabaseManager, ArtifactStore]:
    db = DatabaseManager(f"sqlite:///{tmp_path}/retention.db")
    db.init_db()
    store = ArtifactStore(tmp_path / "artifacts")
    return RetentionManager(store), db, store


def _seed_session(
    db: DatabaseManager, *, session_id: str, age_days: float
) -> None:
    """Insert a session whose created_at is age_days in the past."""
    created = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=age_days)
    with db.get_session() as s:
        asset = s.scalar(select(MediaAssetRecord))
        if asset is None:
            asset = MediaAssetRecord(
                display_name="clip",
                relpath="clip.mp4",
                sha256="a" * 64,
                duration_s=10.0,
                fps=25.0,
                frame_count=250,
                width=640,
                height=480,
                codec="avc1",
                browser_playable=True,
            )
            s.add(asset)
            s.flush()

        if s.get(ZoneSetRecord, "zs-ret") is None:
            s.add(ZoneSetRecord(id="zs-ret", name="Retention"))
            s.flush()
            s.add(
                ZoneSetVersionRecord(
                    id="zsv-ret",
                    zone_set_id="zs-ret",
                    version=1,
                    image_width=640,
                    image_height=480,
                    polygon_data={"zones": []},
                    sha256="b" * 64,
                )
            )
            s.flush()

        s.add(
            SessionRecord(
                id=session_id,
                media_asset_id=asset.id,
                zone_set_version_id="zsv-ret",
                model_profile_id="crowd_best_local_v2",
                model_profile_sha256="c" * 64,
                checkpoint_sha256="d" * 64,
                status="COMPLETED",
                created_at=created,
            )
        )


# --- Session retention -------------------------------------------------------


def test_purge_removes_only_expired_sessions(
    retention_env: tuple[RetentionManager, DatabaseManager, ArtifactStore],
) -> None:
    manager, db, _ = retention_env
    _seed_session(db, session_id="old-session", age_days=40)
    _seed_session(db, session_id="new-session", age_days=1)

    with db.get_session() as s:
        assert manager.purge_expired_sessions(s, max_age_days=30) == 1

    with db.get_session() as s:
        assert s.get(SessionRecord, "old-session") is None
        assert s.get(SessionRecord, "new-session") is not None


def test_purge_cascades_to_child_records(
    retention_env: tuple[RetentionManager, DatabaseManager, ArtifactStore],
) -> None:
    """Observations, zone results, notes, and artifacts must all be removed."""
    manager, db, store = retention_env
    _seed_session(db, session_id="cascade-session", age_days=90)

    art_id, relpath, _ = store.save_bytes(
        b"heatmap-bytes", session_id="cascade-session", kind="HEATMAP", suffix=".png"
    )
    with db.get_session() as s:
        s.add_all(
            [
                ObservationRecord(
                    session_id="cascade-session",
                    frame_index=0,
                    media_time_s=0.0,
                    quality="VALID",
                    payload_v1={"quality": "VALID"},
                ),
                ZoneResultRecord(
                    session_id="cascade-session",
                    frame_index=0,
                    media_time_s=0.0,
                    zone_id="zone-a",
                    availability="COUNTED",
                    visible_count=2,
                ),
                NoteRecord(
                    session_id="cascade-session",
                    media_time_s=1.0,
                    author="operator",
                    text="reviewed",
                ),
                ArtifactRecord(
                    id=art_id,
                    session_id="cascade-session",
                    kind="HEATMAP",
                    relpath=relpath,
                    sha256="e" * 64,
                ),
            ]
        )

    artifact_file = store.root_dir / relpath
    assert artifact_file.is_file()

    with db.get_session() as s:
        assert manager.purge_expired_sessions(s, max_age_days=30) == 1

    with db.get_session() as s:
        assert s.scalars(select(ObservationRecord)).all() == []
        assert s.scalars(select(ZoneResultRecord)).all() == []
        assert s.scalars(select(NoteRecord)).all() == []
        assert s.scalars(select(ArtifactRecord)).all() == []
    assert not artifact_file.exists(), "physical artifact must be deleted"


def test_purge_writes_audit_record(
    retention_env: tuple[RetentionManager, DatabaseManager, ArtifactStore],
) -> None:
    """Deletion must be accountable: who purged what, and under which policy."""
    manager, db, _ = retention_env
    _seed_session(db, session_id="audited-session", age_days=60)

    with db.get_session() as s:
        manager.purge_expired_sessions(s, max_age_days=30, actor="nightly_worker")

    with db.get_session() as s:
        audit = s.scalars(
            select(AuditLogRecord).where(
                AuditLogRecord.action == "SESSION_RETENTION_PURGED"
            )
        ).one()
        assert audit.entity_id == "audited-session"
        assert audit.details["actor"] == "nightly_worker"
        assert audit.details["max_age_days"] == 30
        assert "created_at" in audit.details


@pytest.mark.parametrize("max_age_days", [0, -1, -30])
def test_purge_disabled_for_non_positive_age(
    retention_env: tuple[RetentionManager, DatabaseManager, ArtifactStore],
    max_age_days: int,
) -> None:
    """A non-positive retention window must disable purging, not delete all."""
    manager, db, _ = retention_env
    _seed_session(db, session_id="keep-me", age_days=9999)

    with db.get_session() as s:
        assert manager.purge_expired_sessions(s, max_age_days=max_age_days) == 0

    with db.get_session() as s:
        assert s.get(SessionRecord, "keep-me") is not None


def test_purge_with_no_expired_sessions_is_noop(
    retention_env: tuple[RetentionManager, DatabaseManager, ArtifactStore],
) -> None:
    manager, db, _ = retention_env
    _seed_session(db, session_id="fresh", age_days=0.5)

    with db.get_session() as s:
        assert manager.purge_expired_sessions(s, max_age_days=30) == 0


def test_purge_continues_when_artifact_file_is_missing(
    retention_env: tuple[RetentionManager, DatabaseManager, ArtifactStore],
) -> None:
    """A missing file on disk must not abort the purge of the DB rows."""
    manager, db, _ = retention_env
    _seed_session(db, session_id="ghost-art", age_days=45)

    with db.get_session() as s:
        s.add(
            ArtifactRecord(
                session_id="ghost-art",
                kind="HEATMAP",
                relpath="ghost-art/does-not-exist.png",
                sha256="f" * 64,
            )
        )

    with db.get_session() as s:
        assert manager.purge_expired_sessions(s, max_age_days=30) == 1
    with db.get_session() as s:
        assert s.get(SessionRecord, "ghost-art") is None


# --- Artifact expiry ---------------------------------------------------------


def test_purge_expired_artifacts_by_timestamp(
    retention_env: tuple[RetentionManager, DatabaseManager, ArtifactStore],
) -> None:
    manager, db, store = retention_env
    _seed_session(db, session_id="art-session", age_days=1)

    expired_id, expired_rel, _ = store.save_bytes(
        b"expired", session_id="art-session", kind="EXPORT", suffix=".csv"
    )
    live_id, live_rel, _ = store.save_bytes(
        b"live", session_id="art-session", kind="EXPORT", suffix=".csv"
    )
    now = dt.datetime.now(dt.timezone.utc)

    with db.get_session() as s:
        s.add_all(
            [
                ArtifactRecord(
                    id=expired_id,
                    session_id="art-session",
                    kind="EXPORT",
                    relpath=expired_rel,
                    sha256="1" * 64,
                    expires_at=now - dt.timedelta(hours=1),
                ),
                ArtifactRecord(
                    id=live_id,
                    session_id="art-session",
                    kind="EXPORT",
                    relpath=live_rel,
                    sha256="2" * 64,
                    expires_at=now + dt.timedelta(days=1),
                ),
            ]
        )

    with db.get_session() as s:
        assert manager.purge_expired_artifacts(s) == 1

    with db.get_session() as s:
        remaining = [a.id for a in s.scalars(select(ArtifactRecord))]
        assert remaining == [live_id]
    assert not (store.root_dir / expired_rel).exists()
    assert (store.root_dir / live_rel).is_file()


def test_artifacts_without_expiry_are_retained(
    retention_env: tuple[RetentionManager, DatabaseManager, ArtifactStore],
) -> None:
    """A null expires_at means 'keep', not 'expired'."""
    manager, db, store = retention_env
    _seed_session(db, session_id="perm-session", age_days=1)
    art_id, relpath, _ = store.save_bytes(
        b"permanent", session_id="perm-session", kind="HEATMAP", suffix=".png"
    )

    with db.get_session() as s:
        s.add(
            ArtifactRecord(
                id=art_id,
                session_id="perm-session",
                kind="HEATMAP",
                relpath=relpath,
                sha256="3" * 64,
                expires_at=None,
            )
        )

    with db.get_session() as s:
        assert manager.purge_expired_artifacts(s) == 0
    assert (store.root_dir / relpath).is_file()


def test_purge_expired_artifacts_noop_when_none(
    retention_env: tuple[RetentionManager, DatabaseManager, ArtifactStore],
) -> None:
    manager, db, _ = retention_env
    with db.get_session() as s:
        assert manager.purge_expired_artifacts(s) == 0


# --- Database URL normalisation and engine config ----------------------------


# No Postgres server or driver is required: these capture the URL handed to
# create_engine and the engine kwargs, without opening a connection.


def _captured_engine_call(
    url: str, monkeypatch: pytest.MonkeyPatch
) -> tuple[str, dict[str, object]]:
    """Instantiate DatabaseManager with create_engine stubbed out."""
    captured: dict[str, object] = {}

    def fake_create_engine(db_url: str, **kwargs: object) -> object:
        captured["url"] = db_url
        captured["kwargs"] = kwargs

        class _StubEngine:
            pass

        return _StubEngine()

    monkeypatch.setattr(
        "crowdsight.service.storage.database.create_engine", fake_create_engine
    )
    monkeypatch.setattr(
        "crowdsight.service.storage.database.sessionmaker",
        lambda **kwargs: object(),
    )
    manager = DatabaseManager(url)
    return manager.db_url, dict(captured)


def test_postgres_scheme_is_normalised(monkeypatch: pytest.MonkeyPatch) -> None:
    """Heroku/Supabase-style postgres:// must become postgresql:// for SQLAlchemy 2."""
    db_url, captured = _captured_engine_call(
        "postgres://user:pw@localhost:5432/crowdsight", monkeypatch
    )
    assert db_url == "postgresql://user:pw@localhost:5432/crowdsight"
    assert captured["url"] == "postgresql://user:pw@localhost:5432/crowdsight"


def test_postgres_scheme_replaced_only_once(monkeypatch: pytest.MonkeyPatch) -> None:
    """Only the leading scheme is rewritten, not a later occurrence."""
    db_url, _ = _captured_engine_call(
        "postgres://user:postgres://@localhost:5432/db", monkeypatch
    )
    assert db_url == "postgresql://user:postgres://@localhost:5432/db"


def test_postgresql_scheme_left_unchanged(monkeypatch: pytest.MonkeyPatch) -> None:
    url = "postgresql://user:pw@localhost:5432/crowdsight"
    db_url, _ = _captured_engine_call(url, monkeypatch)
    assert db_url == url


def test_postgres_engine_configured_with_pooling(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Postgres gets a recycling, pre-pinging pool sized for concurrent jobs."""
    from sqlalchemy.pool import QueuePool

    _, captured = _captured_engine_call(
        "postgresql://user:pw@localhost:5432/crowdsight", monkeypatch
    )
    kwargs = captured["kwargs"]
    assert kwargs["poolclass"] is QueuePool
    assert kwargs["pool_size"] == 10
    assert kwargs["max_overflow"] == 20
    assert kwargs["pool_recycle"] == 300
    assert kwargs["pool_pre_ping"] is True


def test_sqlite_engine_has_no_pool_kwargs(monkeypatch: pytest.MonkeyPatch) -> None:
    """SQLite must not receive Postgres-only pooling options."""
    _, captured = _captured_engine_call("sqlite:///:memory:", monkeypatch)
    kwargs = captured["kwargs"]
    assert "poolclass" not in kwargs
    assert "pool_pre_ping" not in kwargs


def test_sqlite_parent_directory_is_created(tmp_path: Path) -> None:
    """A nested SQLite path must be usable without manual mkdir."""
    nested = tmp_path / "deep" / "nested" / "dir" / "crowdsight.db"
    manager = DatabaseManager(f"sqlite:///{nested}")
    manager.init_db()
    assert nested.parent.is_dir()
    assert nested.is_file()


def test_sqlite_memory_url_needs_no_directory() -> None:
    manager = DatabaseManager("sqlite:///:memory:")
    manager.init_db()
    with manager.get_session() as s:
        assert s.scalars(select(SessionRecord)).all() == []


def test_sqlite_enforces_foreign_keys(tmp_path: Path) -> None:
    """The PRAGMA hook must actually enable FK enforcement."""
    from sqlalchemy import text

    manager = DatabaseManager(f"sqlite:///{tmp_path}/fk.db")
    manager.init_db()
    with manager.get_session() as s:
        assert s.execute(text("PRAGMA foreign_keys")).scalar() == 1


def test_get_session_rolls_back_on_exception(tmp_path: Path) -> None:
    """A failed unit of work must not leave a partial write behind."""
    manager = DatabaseManager(f"sqlite:///{tmp_path}/rollback.db")
    manager.init_db()

    with pytest.raises(RuntimeError):
        with manager.get_session() as s:
            s.add(
                MediaAssetRecord(
                    display_name="rollback",
                    relpath="rollback.mp4",
                    sha256="9" * 64,
                    duration_s=1.0,
                    fps=25.0,
                    frame_count=25,
                    width=320,
                    height=240,
                    codec="avc1",
                    browser_playable=True,
                )
            )
            s.flush()
            raise RuntimeError("fail mid-transaction")

    with manager.get_session() as s:
        assert s.scalars(select(MediaAssetRecord)).all() == []


def test_drop_db_removes_tables(tmp_path: Path) -> None:
    from sqlalchemy import inspect

    manager = DatabaseManager(f"sqlite:///{tmp_path}/drop.db")
    manager.init_db()
    assert "sessions" in inspect(manager.engine).get_table_names()

    manager.drop_db()
    assert "sessions" not in inspect(manager.engine).get_table_names()
