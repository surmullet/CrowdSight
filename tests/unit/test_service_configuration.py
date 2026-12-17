"""Deployment configuration must actually reach the service.

Regression tests: docker-compose.yml and the Dockerfile set
CROWDSIGHT_DATABASE_URL / CROWDSIGHT_MEDIA_ROOT / CROWDSIGHT_ARTIFACT_ROOT,
but the service read none of them. The SQLite file landed at
/app/data/crowdsight.db instead of on the mounted /app/data/db volume, so
recreating the container silently discarded every session.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from crowdsight.service.api import deps


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "CROWDSIGHT_DATABASE_URL",
        "DATABASE_URL",
        "CROWDSIGHT_MEDIA_ROOT",
        "CROWDSIGHT_ARTIFACT_ROOT",
    ):
        monkeypatch.delenv(name, raising=False)


def test_crowdsight_database_url_is_honoured(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_file = tmp_path / "db" / "crowdsight.db"
    monkeypatch.setenv("CROWDSIGHT_DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("CROWDSIGHT_MEDIA_ROOT", str(tmp_path / "m"))
    monkeypatch.setenv("CROWDSIGHT_ARTIFACT_ROOT", str(tmp_path / "a"))

    deps.init_service_dependencies()

    assert db_file.is_file(), "the database must be created at the configured path"
    assert deps.get_db_manager().db_url == f"sqlite:///{db_file}"


def test_legacy_database_url_still_works(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_file = tmp_path / "legacy.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("CROWDSIGHT_MEDIA_ROOT", str(tmp_path / "m"))
    monkeypatch.setenv("CROWDSIGHT_ARTIFACT_ROOT", str(tmp_path / "a"))

    deps.init_service_dependencies()

    assert db_file.is_file()


def test_crowdsight_prefixed_url_takes_precedence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    preferred = tmp_path / "preferred.db"
    monkeypatch.setenv("CROWDSIGHT_DATABASE_URL", f"sqlite:///{preferred}")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'other.db'}")
    monkeypatch.setenv("CROWDSIGHT_MEDIA_ROOT", str(tmp_path / "m"))
    monkeypatch.setenv("CROWDSIGHT_ARTIFACT_ROOT", str(tmp_path / "a"))

    deps.init_service_dependencies()

    assert preferred.is_file()
    assert not (tmp_path / "other.db").exists()


def test_media_and_artifact_roots_are_honoured(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    media = tmp_path / "volumes" / "media"
    artifacts = tmp_path / "volumes" / "artifacts"
    monkeypatch.setenv("CROWDSIGHT_DATABASE_URL", f"sqlite:///{tmp_path / 'c.db'}")
    monkeypatch.setenv("CROWDSIGHT_MEDIA_ROOT", str(media))
    monkeypatch.setenv("CROWDSIGHT_ARTIFACT_ROOT", str(artifacts))

    deps.init_service_dependencies()

    assert deps.get_media_registry().media_root == media.resolve()
    assert deps.get_artifact_store().root_dir == artifacts.resolve()


def test_explicit_arguments_override_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Tests and embedders pass paths directly; those must win over env."""
    monkeypatch.setenv("CROWDSIGHT_MEDIA_ROOT", str(tmp_path / "env-media"))
    explicit = tmp_path / "explicit-media"

    deps.init_service_dependencies(
        db_url=f"sqlite:///{tmp_path / 'e.db'}",
        media_dir=explicit,
        artifacts_dir=tmp_path / "a",
    )

    assert deps.get_media_registry().media_root == explicit.resolve()


def test_compose_mounts_the_paths_the_service_uses() -> None:
    """The compose file's env must point inside its own mounted volumes."""
    repo = Path(__file__).resolve().parents[2]
    compose = (repo / "docker-compose.yml").read_text(encoding="utf-8")

    assert "CROWDSIGHT_DATABASE_URL=sqlite:////app/data/db/" in compose
    assert ":/app/data/db" in compose
    assert "CROWDSIGHT_MEDIA_ROOT=/app/data/media" in compose
    assert ":/app/data/media" in compose
    # Production mode requires a signing key, so compose must supply one.
    assert "CROWDSIGHT_JWT_SECRET" in compose
