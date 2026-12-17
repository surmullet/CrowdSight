"""The model status endpoint must report real, distinct provenance.

Regression tests: the UI displayed the checkpoint SHA-256 in the "profile
SHA-256" slot because /model/profile never returned a profile hash, so both
fields showed the same value. The router also passed a placeholder
'a' * 64 as the profile hash to the applicability check.
"""
from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from crowdsight.service.api.app import create_app
from crowdsight.service.api.deps import init_service_dependencies
from crowdsight.service.api.routers.model import MODEL_CONFIG_PATH
from crowdsight.service.pipeline.model_boundary import sha256_file
from tests.conftest import seed_users_and_authenticate


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    (tmp_path / "media").mkdir()
    (tmp_path / "artifacts").mkdir()
    init_service_dependencies(
        db_url=f"sqlite:///{tmp_path / 'model.db'}",
        media_dir=tmp_path / "media",
        artifacts_dir=tmp_path / "artifacts",
    )
    return seed_users_and_authenticate(TestClient(create_app()))


def test_profile_sha256_is_reported(client: TestClient) -> None:
    body = client.get("/api/v1/model/profile").json()
    assert "model_profile_sha256" in body
    assert len(body["model_profile_sha256"]) == 64


def test_profile_sha256_is_the_hash_of_the_profile_file(client: TestClient) -> None:
    """It must be the actual SHA-256 of the YAML the server loaded."""
    assert MODEL_CONFIG_PATH.is_file()
    body = client.get("/api/v1/model/profile").json()
    assert body["model_profile_sha256"] == sha256_file(MODEL_CONFIG_PATH)


def test_profile_and_checkpoint_hashes_are_distinct(client: TestClient) -> None:
    """They identify different artifacts, so they must not be the same value."""
    body = client.get("/api/v1/model/profile").json()
    assert body["model_profile_sha256"] != body["checkpoint_sha256"]


def test_profile_sha256_is_not_a_placeholder(client: TestClient) -> None:
    body = client.get("/api/v1/model/profile").json()
    assert body["model_profile_sha256"] not in ("a" * 64, "0" * 64)
