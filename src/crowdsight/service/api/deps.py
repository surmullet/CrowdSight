"""FastAPI dependency injection provider for service singletons and repositories."""
from __future__ import annotations

from collections.abc import Callable, Generator
from pathlib import Path

from fastapi import Depends, Header, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from crowdsight.service.artifacts.store import ArtifactStore
from crowdsight.service.auth.security import UserRole, decode_access_token
from crowdsight.service.jobs.runner import JobManager
from crowdsight.service.storage.database import DatabaseManager
from crowdsight.service.storage.media_registry import MediaRegistry
from crowdsight.service.storage.models import UserRecord

_db_manager: DatabaseManager | None = None
_media_registry: MediaRegistry | None = None
_artifact_store: ArtifactStore | None = None
_job_manager: JobManager | None = None


def init_service_dependencies(
    *,
    db_url: str | None = None,
    media_dir: Path | None = None,
    artifacts_dir: Path | None = None,
) -> None:
    """Initialize global service dependencies (called at application lifespan startup)."""
    global _db_manager, _media_registry, _artifact_store, _job_manager

    import os

    try:
        from dotenv import load_dotenv
        load_dotenv()
    except ImportError:
        pass

    # Explicit arguments win (tests, embedders). Otherwise read the
    # CROWDSIGHT_* variables that docker-compose.yml and the Dockerfile set;
    # previously they were ignored, so the database was written outside the
    # mounted volume and lost when the container was recreated. DATABASE_URL
    # is still accepted for existing local setups.
    if not db_url:
        db_url = (
            os.environ.get("CROWDSIGHT_DATABASE_URL")
            or os.environ.get("DATABASE_URL")
            or "sqlite:///./data/crowdsight.db"
        )

    base_dir = Path("./data").resolve()
    env_media = os.environ.get("CROWDSIGHT_MEDIA_ROOT", "").strip()
    env_artifacts = os.environ.get("CROWDSIGHT_ARTIFACT_ROOT", "").strip()
    if media_dir:
        media_path = Path(media_dir).resolve()
    elif env_media:
        media_path = Path(env_media).resolve()
    else:
        media_path = base_dir / "media"
    if artifacts_dir:
        art_path = Path(artifacts_dir).resolve()
    elif env_artifacts:
        art_path = Path(env_artifacts).resolve()
    else:
        art_path = base_dir / "artifacts"

    media_path.mkdir(parents=True, exist_ok=True)
    art_path.mkdir(parents=True, exist_ok=True)

    _db_manager = DatabaseManager(db_url)
    _db_manager.init_db()

    # Seed default users if empty
    with _db_manager.get_session() as session:
        from crowdsight.service.auth.security import seed_default_users_if_empty
        seed_default_users_if_empty(session)

    _media_registry = MediaRegistry(media_path, _db_manager)
    _artifact_store = ArtifactStore(art_path)
    _job_manager = JobManager(_db_manager, _media_registry, _artifact_store)


def get_db_manager() -> DatabaseManager:
    global _db_manager
    if _db_manager is None:
        init_service_dependencies()
    assert _db_manager is not None
    return _db_manager


def get_db() -> Generator[Session, None, None]:
    manager = get_db_manager()
    with manager.get_session() as session:
        yield session


def get_media_registry() -> MediaRegistry:
    global _media_registry
    if _media_registry is None:
        init_service_dependencies()
    assert _media_registry is not None
    return _media_registry


def get_artifact_store() -> ArtifactStore:
    global _artifact_store
    if _artifact_store is None:
        init_service_dependencies()
    assert _artifact_store is not None
    return _artifact_store


def get_job_manager() -> JobManager:
    global _job_manager
    if _job_manager is None:
        init_service_dependencies()
    assert _job_manager is not None
    return _job_manager


def get_optional_user(
    authorization: str | None = Header(None, alias="Authorization"),
    db: Session = Depends(get_db),
) -> UserRecord | None:
    """Retrieve authenticated user if valid Bearer token provided, otherwise return None."""
    if not authorization or not authorization.startswith("Bearer "):
        return None
    token = authorization.split(" ", 1)[1].strip()
    try:
        payload = decode_access_token(token)
        username = str(payload.get("sub", ""))
        if not username:
            return None
        user = db.scalar(select(UserRecord).where(UserRecord.username == username, UserRecord.is_active.is_(True)))
        return user
    except Exception:
        return None


def get_current_user(
    user: UserRecord | None = Depends(get_optional_user),
) -> UserRecord:
    """Enforce authentication requirement."""
    if not user:
        raise HTTPException(
            status_code=401,
            detail="Yêu cầu xác thực tài khoản. Vui lòng đăng nhập với token hợp lệ.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


def require_role(*roles: str) -> Callable[[UserRecord], UserRecord]:
    """Enforce Role-Based Access Control (RBAC)."""
    def role_checker(user: UserRecord = Depends(get_current_user)) -> UserRecord:
        if user.role not in roles:
            raise HTTPException(
                status_code=403,
                detail=f"Tài khoản vai trò '{user.role}' không có quyền thực hiện thao tác này. Yêu cầu một trong các vai trò: {', '.join(roles)}",
            )
        return user

    return role_checker


# Shared guard for state-changing routes: a VIEWER may read analysis results
# but must never create, modify, or delete them. Applied per-route on write
# handlers; reads are covered by the router-level get_current_user dependency
# in api/app.py.
require_write_role = require_role(UserRole.ADMIN.value, UserRole.OPERATOR.value)


