"""FastAPI application factory, lifespan management, and RFC 9457 error handlers."""
from __future__ import annotations

import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware

from crowdsight.service.api.deps import (
    get_current_user,
    get_job_manager,
    init_service_dependencies,
)
from crowdsight.service.api.errors import APIProblemException, problem_response
from crowdsight.service.api.routers import (
    analytics_router,
    artifacts_router,
    auth_router,
    frames_router,
    health_router,
    media_router,
    model_router,
    sessions_router,
    zone_sets_router,
)

logger = logging.getLogger("crowdsight.api")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Startup and shutdown lifecycle."""
    init_service_dependencies()
    job_mgr = get_job_manager()
    recovered = job_mgr.recover_orphaned_jobs()
    if recovered > 0:
        logger.warning("Recovered %d orphaned jobs on service startup", recovered)
    yield


def create_app() -> FastAPI:
    """Create and configure the FastAPI application."""
    app = FastAPI(
        title="CrowdSight Application API",
        version="1.0.0",
        description=(
            "Application API for CrowdSight recorded fixed-camera crowd monitoring. "
            "Provides media catalog, zone set versioning, session orchestration, "
            "synchronized playback queries, and relative image-space analytics. "
            "Fail-closed governance: operational alerts remain disabled in experimental views."
        ),
        lifespan=lifespan,
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
    )

    # CORS. A wildcard origin combined with allow_credentials lets any site
    # issue credentialed requests against the API, so origins are explicit and
    # configurable via CROWDSIGHT_CORS_ORIGINS (comma-separated).
    import os

    configured_origins = os.environ.get("CROWDSIGHT_CORS_ORIGINS", "").strip()
    allowed_origins = (
        [origin.strip() for origin in configured_origins.split(",") if origin.strip()]
        if configured_origins
        else [
            # Local Vite dev server (see web/vite.config.ts) and direct API access.
            "http://localhost:3000",
            "http://127.0.0.1:3000",
            "http://localhost:8001",
            "http://127.0.0.1:8001",
        ]
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
    )

    # RFC 9457 Exception Handlers
    @app.exception_handler(APIProblemException)
    async def problem_exception_handler(request: Request, exc: APIProblemException) -> Response:
        return problem_response(
            status_code=exc.problem.status,
            title=exc.problem.title,
            detail=exc.problem.detail,
            code=exc.problem.code,
            request=request,
            user_action_hint=exc.problem.user_action_hint,
            problem_type=exc.problem.type,
        )

    @app.exception_handler(HTTPException)
    async def http_exception_handler(request: Request, exc: HTTPException) -> Response:
        code_map = {
            404: "NOT_FOUND",
            400: "BAD_REQUEST",
            401: "UNAUTHORIZED",
            403: "FORBIDDEN",
            409: "CONFLICT",
            422: "UNPROCESSABLE_ENTITY",
            500: "INTERNAL_ERROR",
        }
        code = code_map.get(exc.status_code, "ERROR")
        return problem_response(
            status_code=exc.status_code,
            title="HTTP Request Error",
            detail=str(exc.detail),
            code=code,
            request=request,
        )

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(request: Request, exc: RequestValidationError) -> Response:
        errors = [f"{'/'.join(str(p) for p in err['loc'])}: {err['msg']}" for err in exc.errors()]
        return problem_response(
            status_code=422,
            title="Request Validation Error",
            detail="; ".join(errors),
            code="REQUEST_VALIDATION_FAILED",
            request=request,
            user_action_hint="Check request body fields and data types against API specification",
        )

    @app.exception_handler(Exception)
    async def generic_exception_handler(request: Request, exc: Exception) -> Response:
        logger.exception("Unhandled server error: %s", exc)
        return problem_response(
            status_code=500,
            title="Internal Server Error",
            detail=str(exc),
            code="INTERNAL_SERVER_ERROR",
            request=request,
            user_action_hint="Please report this issue to the engineering team",
        )

    # Mount Routers.
    #
    # Authentication is attached here, at the mount point, rather than on each
    # handler: a new route is then guarded by default instead of being exposed
    # until someone remembers to add a dependency. Enforced by
    # tests/unit/test_route_authorization.py, which enumerates the live route
    # table and fails on any unguarded route.
    #
    # Reads require an authenticated user; writes additionally require a
    # privileged role, so a VIEWER cannot mutate analysis data. Routers that
    # mix both declare the stricter requirement per-route instead.
    authenticated = [Depends(get_current_user)]

    # Public: liveness/readiness probes and login.
    app.include_router(health_router)
    app.include_router(auth_router)

    # Read-only for any authenticated operator.
    app.include_router(model_router, dependencies=authenticated)
    app.include_router(frames_router, dependencies=authenticated)
    app.include_router(artifacts_router, dependencies=authenticated)

    # Mixed read/write routers: authenticated by default, with writes
    # additionally gated by require_role on the individual routes.
    app.include_router(media_router, dependencies=authenticated)
    app.include_router(zone_sets_router, dependencies=authenticated)
    app.include_router(sessions_router, dependencies=authenticated)
    app.include_router(analytics_router, dependencies=authenticated)

    # Mount built frontend if available
    from pathlib import Path
    web_dist = Path(__file__).resolve().parents[4] / "web" / "dist"
    if web_dist.is_dir():
        from fastapi.staticfiles import StaticFiles
        app.mount("/", StaticFiles(directory=str(web_dist), html=True), name="static_web")

    return app


app = create_app()
