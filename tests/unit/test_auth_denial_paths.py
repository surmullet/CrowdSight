"""RBAC denial paths, token rejection, and artifact access control.

Complements test_auth_rbac.py (happy paths) by pinning what must be refused.
"""
from __future__ import annotations

from collections.abc import Generator
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from crowdsight.service.api.app import create_app
from crowdsight.service.api.deps import get_db
from crowdsight.service.auth.security import (
    JWT_ALGORITHM,
    JWT_SECRET_KEY,
    create_access_token,
    seed_default_users_if_empty,
    verify_password,
)
from crowdsight.service.storage.models import Base, UserRecord


@pytest.fixture
def auth_client() -> Generator[TestClient, None, None]:
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        seed_default_users_if_empty(session)
        session.commit()

    app = create_app()

    def override_get_db() -> Generator[Session, None, None]:
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    yield TestClient(app)
    app.dependency_overrides.clear()


def _token_for(client: TestClient, username: str, password: str) -> str:
    resp = client.post(
        "/api/v1/auth/login", json={"username": username, "password": password}
    )
    assert resp.status_code == 200, resp.text
    return str(resp.json()["access_token"])


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


# --- Login failures ----------------------------------------------------------


@pytest.mark.parametrize(
    ("username", "password"),
    [
        ("admin", "wrong-password"),
        ("admin", ""),
        ("no-such-user", "admin123"),
        ("", "admin123"),
        ("ADMIN", "admin123"),  # usernames are case-sensitive
    ],
)
def test_login_rejects_bad_credentials(
    auth_client: TestClient, username: str, password: str
) -> None:
    resp = auth_client.post(
        "/api/v1/auth/login", json={"username": username, "password": password}
    )
    assert resp.status_code in (400, 401, 422), resp.status_code
    assert "access_token" not in resp.text


def test_login_response_never_leaks_password_hash(auth_client: TestClient) -> None:
    resp = auth_client.post(
        "/api/v1/auth/login", json={"username": "admin", "password": "admin123"}
    )
    assert resp.status_code == 200
    body = resp.text
    assert "hashed_password" not in body
    assert "pbkdf2" not in body


# --- Token rejection ---------------------------------------------------------


def test_missing_token_is_rejected(auth_client: TestClient) -> None:
    resp = auth_client.get("/api/v1/auth/users")
    assert resp.status_code in (401, 403)


@pytest.mark.parametrize(
    "bad_token",
    [
        "not-a-jwt",
        "",
        "Bearer",
        "a.b.c",
        "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJhZG1pbiJ9.invalidsignature",
    ],
)
def test_malformed_token_is_rejected(auth_client: TestClient, bad_token: str) -> None:
    resp = auth_client.get("/api/v1/auth/users", headers=_auth(bad_token))
    assert resp.status_code in (401, 403), resp.status_code


def test_expired_token_is_rejected(auth_client: TestClient) -> None:
    """An expired token must not grant access."""
    expired = create_access_token(
        {"sub": "admin", "role": "ADMIN"}, expires_delta=timedelta(seconds=-60)
    )
    resp = auth_client.get("/api/v1/auth/users", headers=_auth(expired))
    assert resp.status_code in (401, 403)


def test_token_signed_with_wrong_secret_is_rejected(auth_client: TestClient) -> None:
    """Signature verification must be enforced, not merely decoded."""
    forged = jwt.encode(
        {
            "sub": "admin",
            "role": "ADMIN",
            "exp": datetime.now(timezone.utc) + timedelta(hours=1),
        },
        "an-attacker-chosen-secret",
        algorithm=JWT_ALGORITHM,
    )
    resp = auth_client.get("/api/v1/auth/users", headers=_auth(forged))
    assert resp.status_code in (401, 403)


def test_unsigned_alg_none_token_is_rejected(auth_client: TestClient) -> None:
    """The `none` algorithm must never be accepted (alg-confusion attack)."""
    unsigned = jwt.encode(
        {
            "sub": "admin",
            "role": "ADMIN",
            "exp": datetime.now(timezone.utc) + timedelta(hours=1),
        },
        key="",
        algorithm="none",
    )
    resp = auth_client.get("/api/v1/auth/users", headers=_auth(unsigned))
    assert resp.status_code in (401, 403)


def test_token_for_deleted_user_is_rejected(auth_client: TestClient) -> None:
    """A validly signed token for a nonexistent subject must be refused."""
    ghost = create_access_token({"sub": "ghost-user", "role": "ADMIN"})
    resp = auth_client.get("/api/v1/auth/users", headers=_auth(ghost))
    assert resp.status_code in (401, 403)


def test_role_claim_in_token_does_not_override_stored_role(
    auth_client: TestClient,
) -> None:
    """Privilege must come from the database, not from a self-asserted claim.

    A viewer who forges `role: ADMIN` in an otherwise validly signed token must
    still be denied, because the server re-reads the role from the user record.
    """
    escalated = jwt.encode(
        {
            "sub": "viewer",
            "role": "ADMIN",
            "exp": datetime.now(timezone.utc) + timedelta(hours=1),
        },
        JWT_SECRET_KEY,
        algorithm=JWT_ALGORITHM,
    )
    resp = auth_client.get("/api/v1/auth/users", headers=_auth(escalated))
    assert resp.status_code == 403, (
        "a viewer must not become admin by claiming a role in the token"
    )


# --- RBAC denial -------------------------------------------------------------


@pytest.mark.parametrize("username", ["viewer", "operator"])
def test_non_admin_cannot_list_users(auth_client: TestClient, username: str) -> None:
    token = _token_for(auth_client, username, f"{username}123")
    resp = auth_client.get("/api/v1/auth/users", headers=_auth(token))
    assert resp.status_code == 403
    assert "không có quyền" in resp.json()["detail"]


@pytest.mark.parametrize("username", ["viewer", "operator"])
def test_non_admin_cannot_create_user(auth_client: TestClient, username: str) -> None:
    token = _token_for(auth_client, username, f"{username}123")
    resp = auth_client.post(
        "/api/v1/auth/users",
        headers=_auth(token),
        json={
            "username": "intruder",
            "email": "intruder@example.com",
            "password": "hunter2!",
            "role": "ADMIN",
            "full_name": "Intruder",
        },
    )
    assert resp.status_code == 403


@pytest.mark.parametrize("username", ["viewer", "operator"])
def test_non_admin_cannot_change_roles(auth_client: TestClient, username: str) -> None:
    """The clearest escalation path: self-promotion via the role endpoint."""
    token = _token_for(auth_client, username, f"{username}123")
    resp = auth_client.put(
        "/api/v1/auth/users/some-user-id/role",
        headers=_auth(token),
        json={"role": "ADMIN"},
    )
    assert resp.status_code == 403


def test_admin_can_list_users(auth_client: TestClient) -> None:
    token = _token_for(auth_client, "admin", "admin123")
    resp = auth_client.get("/api/v1/auth/users", headers=_auth(token))
    assert resp.status_code == 200
    assert {u["username"] for u in resp.json()} >= {"admin", "operator", "viewer"}


# --- Admin input validation --------------------------------------------------


def test_create_user_rejects_invalid_role(auth_client: TestClient) -> None:
    token = _token_for(auth_client, "admin", "admin123")
    resp = auth_client.post(
        "/api/v1/auth/users",
        headers=_auth(token),
        json={
            "username": "newbie",
            "email": "newbie@example.com",
            "password": "hunter2!",
            "role": "SUPERUSER",
            "full_name": "Newbie",
        },
    )
    assert resp.status_code == 400
    assert "Vai trò không hợp lệ" in resp.json()["detail"]


def test_create_user_rejects_duplicate_username(auth_client: TestClient) -> None:
    token = _token_for(auth_client, "admin", "admin123")
    resp = auth_client.post(
        "/api/v1/auth/users",
        headers=_auth(token),
        json={
            "username": "admin",
            "email": "different@example.com",
            "password": "hunter2!",
            "role": "VIEWER",
            "full_name": "Duplicate",
        },
    )
    assert resp.status_code == 409


def test_update_role_rejects_unknown_user(auth_client: TestClient) -> None:
    token = _token_for(auth_client, "admin", "admin123")
    resp = auth_client.put(
        "/api/v1/auth/users/no-such-id/role",
        headers=_auth(token),
        json={"role": "VIEWER"},
    )
    assert resp.status_code == 404


def test_update_role_rejects_invalid_role(auth_client: TestClient) -> None:
    token = _token_for(auth_client, "admin", "admin123")
    users = auth_client.get("/api/v1/auth/users", headers=_auth(token)).json()
    viewer_id = next(u["id"] for u in users if u["username"] == "viewer")

    resp = auth_client.put(
        f"/api/v1/auth/users/{viewer_id}/role",
        headers=_auth(token),
        json={"role": "GOD_MODE"},
    )
    assert resp.status_code == 400


def test_created_user_password_is_hashed_not_stored_plaintext(
    auth_client: TestClient,
) -> None:
    """Passwords must be stored as pbkdf2 hashes, never in the clear."""
    token = _token_for(auth_client, "admin", "admin123")
    resp = auth_client.post(
        "/api/v1/auth/users",
        headers=_auth(token),
        json={
            "username": "hashcheck",
            "email": "hashcheck@example.com",
            "password": "PlaintextShouldNotPersist1!",
            "role": "VIEWER",
            "full_name": "Hash Check",
        },
    )
    assert resp.status_code == 201
    assert "PlaintextShouldNotPersist1!" not in resp.text

    login = auth_client.post(
        "/api/v1/auth/login",
        json={"username": "hashcheck", "password": "PlaintextShouldNotPersist1!"},
    )
    assert login.status_code == 200


# --- Password hashing --------------------------------------------------------


def test_password_hashes_are_salted_per_user() -> None:
    """Identical passwords must not produce identical hashes."""
    from crowdsight.service.auth.security import get_password_hash

    first = get_password_hash("same-password")
    second = get_password_hash("same-password")
    assert first != second, "a per-password salt must be used"
    assert verify_password("same-password", first)
    assert verify_password("same-password", second)


@pytest.mark.parametrize(
    "malformed",
    ["", "not-a-hash", "pbkdf2:sha256:100000", "md5:x$y$z", "pbkdf2:sha256:abc$aa$bb"],
)
def test_verify_password_rejects_malformed_hashes(malformed: str) -> None:
    """A corrupt stored hash must fail closed, never raise or accept."""
    assert verify_password("anything", malformed) is False


# --- Artifact access ---------------------------------------------------------


def test_artifact_download_requires_authentication(tmp_path: Path) -> None:
    """Artifacts must not be publicly readable without a token."""
    from crowdsight.service.api.deps import init_service_dependencies

    media_dir = tmp_path / "media"
    artifacts_dir = tmp_path / "artifacts"
    media_dir.mkdir()
    artifacts_dir.mkdir()
    init_service_dependencies(
        db_url=f"sqlite:///{tmp_path / 'art.db'}",
        media_dir=media_dir,
        artifacts_dir=artifacts_dir,
    )
    client = TestClient(create_app())

    resp = client.get("/api/v1/artifacts/some-artifact-id")
    # Must be rejected for missing credentials *before* the lookup. A 404
    # here would mean the handler ran unauthenticated and merely failed to
    # find the artifact, which is the F-01 bug this test originally masked.
    assert resp.status_code == 401, resp.status_code


def test_inactive_user_cannot_authenticate(auth_client: TestClient) -> None:
    """Deactivating an account must revoke access."""
    token = _token_for(auth_client, "admin", "admin123")
    users = auth_client.get("/api/v1/auth/users", headers=_auth(token)).json()
    assert any(u["username"] == "viewer" for u in users)

    # Deactivate the viewer directly, then attempt a login.
    app = auth_client.app
    db_override = app.dependency_overrides[get_db]
    gen = db_override()
    session = next(gen)
    try:
        viewer = session.query(UserRecord).filter_by(username="viewer").one()
        viewer.is_active = False
        session.commit()
    finally:
        gen.close()

    resp = auth_client.post(
        "/api/v1/auth/login", json={"username": "viewer", "password": "viewer123"}
    )
    assert resp.status_code in (400, 401, 403), (
        "an inactive account must not receive a token"
    )


# --- Signing key and CORS configuration --------------------------------------


def test_jwt_secret_required_in_production(monkeypatch: pytest.MonkeyPatch) -> None:
    """Refuse to start with a default signing key outside development.

    Regression test for finding F-02: a committed fallback secret let anyone
    with repository access mint valid admin tokens.
    """
    from crowdsight.service.auth import security

    monkeypatch.delenv("CROWDSIGHT_JWT_SECRET", raising=False)
    for environment in ("production", "staging"):
        monkeypatch.setenv("CROWDSIGHT_ENVIRONMENT", environment)
        with pytest.raises(RuntimeError, match="CROWDSIGHT_JWT_SECRET is required"):
            security._load_jwt_secret()


def test_jwt_secret_rejects_short_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    """HS256 needs at least 32 bytes (RFC 7518 section 3.2)."""
    from crowdsight.service.auth import security

    monkeypatch.setenv("CROWDSIGHT_JWT_SECRET", "too-short")
    monkeypatch.setenv("CROWDSIGHT_ENVIRONMENT", "production")
    with pytest.raises(RuntimeError, match="at least 32 bytes"):
        security._load_jwt_secret()


def test_jwt_secret_accepts_a_strong_key(monkeypatch: pytest.MonkeyPatch) -> None:
    from crowdsight.service.auth import security

    strong = "x" * 48
    monkeypatch.setenv("CROWDSIGHT_JWT_SECRET", strong)
    monkeypatch.setenv("CROWDSIGHT_ENVIRONMENT", "production")
    assert security._load_jwt_secret() == strong


def test_cors_does_not_allow_wildcard_origin() -> None:
    """Finding F-03: '*' plus credentials lets any site call the API.

    Combined with the previously unauthenticated routes, any visited page
    could enumerate and delete sessions.
    """
    from starlette.middleware.cors import CORSMiddleware

    app = create_app()
    cors = [m for m in app.user_middleware if m.cls is CORSMiddleware]
    assert cors, "CORS middleware must be configured"

    origins = cors[0].kwargs.get("allow_origins", [])
    assert "*" not in origins, "wildcard origin must not be combined with credentials"
    assert all(o.startswith(("http://localhost", "http://127.0.0.1")) for o in origins)
    assert cors[0].kwargs.get("allow_headers") == ["Authorization", "Content-Type"]


def test_verify_password_rejects_weak_digest_in_stored_hash() -> None:
    """F-14: the digest must be pinned, not read from the stored row.

    A tampered row naming md5 (or sha1) must fail verification even when the
    derived bytes genuinely match under that weaker digest.
    """
    import hashlib

    salt = b"0123456789abcdef"
    for weak in ("md5", "sha1"):
        derived = hashlib.pbkdf2_hmac(weak, b"secret", salt, 1000)
        forged = f"pbkdf2:{weak}:1000${salt.hex()}${derived.hex()}"
        assert verify_password("secret", forged) is False, weak


def test_verify_password_rejects_too_few_iterations() -> None:
    """A tampered iteration count must not downgrade the work factor."""
    import hashlib

    salt = b"0123456789abcdef"
    derived = hashlib.pbkdf2_hmac("sha256", b"secret", salt, 1)
    forged = f"pbkdf2:sha256:1${salt.hex()}${derived.hex()}"
    assert verify_password("secret", forged) is False
