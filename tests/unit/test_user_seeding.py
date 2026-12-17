"""Default account seeding must never ship public credentials to production.

Regression tests for finding F-07: every empty database, including
production, was seeded with admin/admin123, operator/operator123 and
viewer/viewer123, which are printed in the README.
"""
from __future__ import annotations

from collections.abc import Generator

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from crowdsight.service.auth.security import (
    seed_default_users_if_empty,
    verify_password,
)
from crowdsight.service.storage.models import Base, UserRecord


@pytest.fixture
def session() -> Generator[Session, None, None]:
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    with Session(engine) as s:
        yield s


def _users(session: Session) -> dict[str, UserRecord]:
    return {u.username: u for u in session.scalars(select(UserRecord))}


def test_development_seeds_the_documented_demo_accounts(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CROWDSIGHT_ENVIRONMENT", "development")
    seed_default_users_if_empty(session)

    users = _users(session)
    assert set(users) == {"admin", "operator", "viewer"}
    assert verify_password("admin123", users["admin"].hashed_password)


@pytest.mark.parametrize("environment", ["production", "staging"])
def test_production_never_seeds_demo_passwords(
    session: Session, monkeypatch: pytest.MonkeyPatch, environment: str
) -> None:
    monkeypatch.setenv("CROWDSIGHT_ENVIRONMENT", environment)
    monkeypatch.delenv("CROWDSIGHT_ADMIN_PASSWORD", raising=False)

    seed_default_users_if_empty(session)

    users = _users(session)
    assert "operator" not in users and "viewer" not in users
    for user in users.values():
        assert not verify_password("admin123", user.hashed_password)


def test_production_without_admin_password_creates_no_accounts(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CROWDSIGHT_ENVIRONMENT", "production")
    monkeypatch.delenv("CROWDSIGHT_ADMIN_PASSWORD", raising=False)

    seed_default_users_if_empty(session)

    assert _users(session) == {}


def test_production_seeds_only_an_admin_with_the_configured_password(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CROWDSIGHT_ENVIRONMENT", "production")
    monkeypatch.setenv("CROWDSIGHT_ADMIN_PASSWORD", "a-long-operator-chosen-passphrase")

    seed_default_users_if_empty(session)

    users = _users(session)
    assert set(users) == {"admin"}
    assert users["admin"].role == "ADMIN"
    assert verify_password("a-long-operator-chosen-passphrase", users["admin"].hashed_password)
    assert not verify_password("admin123", users["admin"].hashed_password)


def test_production_rejects_a_short_admin_password(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CROWDSIGHT_ENVIRONMENT", "production")
    monkeypatch.setenv("CROWDSIGHT_ADMIN_PASSWORD", "short")

    with pytest.raises(RuntimeError, match="at least 12 characters"):
        seed_default_users_if_empty(session)


def test_existing_users_are_never_touched(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CROWDSIGHT_ENVIRONMENT", "development")
    seed_default_users_if_empty(session)
    before = {u.username: u.hashed_password for u in session.scalars(select(UserRecord))}

    monkeypatch.setenv("CROWDSIGHT_ENVIRONMENT", "production")
    monkeypatch.setenv("CROWDSIGHT_ADMIN_PASSWORD", "a-long-operator-chosen-passphrase")
    seed_default_users_if_empty(session)

    after = {u.username: u.hashed_password for u in session.scalars(select(UserRecord))}
    assert after == before
