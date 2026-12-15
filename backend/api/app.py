"""FastAPI application factory (Requirements 2.1, 2.2, 3.1, 9.6, 12.3, 15.1, 15.4, 15.5 to 15.7).

Run with ``uvicorn api.app:create_app --factory``. ``create_app`` opens no connection: the Redis
client, the database engine and the S3 client connect on first use, so the OpenAPI schema can be
generated offline (``scripts/export_openapi.py``).

Request pipeline, outermost first:

1. ``RequestContextMiddleware`` takes a valid inbound ``X-Request-ID`` or makes a new one, puts it
   in the logging context, echoes it on every response (including 429 and 500) and records one
   access log line and the request metrics (Req 15.1, 15.4).
2. ``RateLimitMiddleware`` verifies the bearer token if one is present, then counts the request
   against the user (verified token) or the client IP (anything else). Over the limit gives 429
   with ``Retry-After`` (Req 15.5 to 15.7). The Redis-failure behaviour is documented there.
3. Routes. Authentication is a dependency, so the liveness, readiness and OpenAPI routes carry
   none and every other route sits on the ``protected`` router (Req 3.1).

There is no rate-limit exemption for the health endpoints yet (task 15).
"""

from __future__ import annotations

# ruff sorts ``api`` with the third-party imports, which pylint reports. Ruff is authoritative.
# pylint: disable=wrong-import-order
import asyncio
import logging
import re
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Collection, Mapping
from contextlib import asynccontextmanager
from typing import TextIO

import redis.asyncio as aioredis
from api.auth import (
    AuthenticationError,
    TokenVerifier,
    UserIdentity,
    authenticate,
    authentication_error_handler,
    bearer_token,
    get_current_user,
)
from api.errors import (
    ApiError,
    ErrorResponse,
    api_error_handler,
    validation_error_handler,
)
from api.job_queue import JobQueue
from api.json_logging import configure_logging, request_id_var
from api.metrics import Metrics
from api.ratelimit import RateLimiter, RateLimitExceeded, rate_limit_exceeded_handler
from api.routes_capacity import router as capacity_router
from api.routes_jobs import router as jobs_router
from api.routes_references import router as references_router
from api.routes_uploads import router as uploads_router
from api.settings import Settings, get_settings
from api.storage import Storage, storage_from_settings
from fastapi import APIRouter, Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, PlainTextResponse
from fastapi.security import HTTPBearer
from pydantic import BaseModel
from redis.exceptions import RedisError
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send
from watermark_core.formats import FormatRegistry, default_registry

logger = logging.getLogger("api")

API_VERSION = "0.1.0"
REQUEST_ID_HEADER = "X-Request-ID"
#: Inbound request IDs are only trusted in this shape, which keeps log lines free of injected text.
_VALID_REQUEST_ID = re.compile(r"^[A-Za-z0-9._\-]{1,64}$")
#: Seconds each readiness probe may take.
READINESS_TIMEOUT_SECONDS = 3.0

ReadinessCheck = Callable[[], Awaitable[None]]
_BEARER_SCHEME = HTTPBearer(auto_error=False)


class FormatItem(BaseModel):
    """One supported audio format."""

    name: str
    extensions: list[str]
    mime_types: list[str]
    lossy: bool


class FormatsResponse(BaseModel):
    """Body of ``GET /formats``."""

    formats: list[FormatItem]


class HealthResponse(BaseModel):
    """Body of the health endpoints. ``checks`` is set by the readiness endpoint only."""

    status: str
    checks: dict[str, str] | None = None


def new_request_id() -> str:
    """Return a fresh request ID."""
    return uuid.uuid4().hex


class RequestContextMiddleware:  # pylint: disable=too-few-public-methods
    """Request ID, access log line and request metrics (Req 15.1, 15.4)."""

    def __init__(self, app: ASGIApp, metrics: Metrics) -> None:
        self.app = app
        self.metrics = metrics

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        inbound = Headers(scope=scope).get(REQUEST_ID_HEADER, "")
        request_id = inbound if _VALID_REQUEST_ID.match(inbound) else new_request_id()
        context_token = request_id_var.set(request_id)
        started_at = time.perf_counter()
        status = 500
        response_started = False

        async def send_with_id(message: Message) -> None:
            nonlocal status, response_started
            if message["type"] == "http.response.start":
                response_started = True
                status = message["status"]
                MutableHeaders(scope=message)[REQUEST_ID_HEADER] = request_id
            await send(message)

        try:
            try:
                await self.app(scope, receive, send_with_id)
            except Exception:  # pylint: disable=broad-exception-caught
                logger.exception("unhandled error", extra={"path": scope.get("path")})
                if response_started:
                    raise
                response = JSONResponse(
                    status_code=500,
                    content={"code": "internal_error", "message": "Internal server error."},
                )
                await response(scope, receive, send_with_id)
        finally:
            elapsed = time.perf_counter() - started_at
            route = getattr(scope.get("route"), "path", None)
            self.metrics.observe(scope["method"], route, status, elapsed)
            logger.info(
                "request",
                extra={
                    "method": scope["method"],
                    "path": scope.get("path"),
                    "route": route,
                    "status": status,
                    "duration_ms": round(elapsed * 1000, 3),
                },
            )
            request_id_var.reset(context_token)


class RateLimitMiddleware:  # pylint: disable=too-few-public-methods
    """Count each request against its user or client IP and answer 429 over the limit.

    **Redis failure behaviour: fail open.** When Redis cannot be reached (connection error or
    timeout), the request is let through, a warning is logged, and
    ``rate_limit_backend_failures_total`` is incremented. Rationale: the limiter protects
    against abuse and is not a security boundary (every protected route still needs a valid
    token), and failing closed would turn a Redis outage into a total API outage, including
    for read-only calls that need no Redis. A Redis outage is already surfaced by
    ``/health/ready`` (503) and by the failure counter. The Redis client uses short socket
    timeouts, so the added delay per request is bounded.
    """

    def __init__(
        self,
        app: ASGIApp,
        limiter: RateLimiter,
        verifier: TokenVerifier,
        metrics: Metrics,
        exempt_paths: Collection[str] = (),
    ) -> None:
        self.app = app
        self.limiter = limiter
        self.verifier = verifier
        self.metrics = metrics
        self.exempt_paths = frozenset(exempt_paths)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        # Exempt paths (liveness and readiness probes) skip the check entirely, so they never
        # get 429 and never touch Redis. Exact match only; ``/openapi.json`` stays limited.
        if scope["type"] != "http" or scope["path"] in self.exempt_paths:
            await self.app(scope, receive, send)
            return

        request = Request(scope)
        identity: UserIdentity | None = None
        if bearer_token(request):
            # Verification may fetch the JWKS over the network, so keep it off the event loop.
            identity = await run_in_threadpool(authenticate, request, self.verifier)
        client_ip = request.client.host if request.client else None
        try:
            await self.limiter.enforce(identity.sub if identity else None, client_ip)
        except RateLimitExceeded as exc:
            response = await rate_limit_exceeded_handler(request, exc)
            await response(scope, receive, send)
            return
        except (RedisError, OSError):
            logger.warning("rate limiter backend unavailable, allowing request", exc_info=True)
            self.metrics.count_rate_limit_backend_failure()
        await self.app(scope, receive, send)


async def _run_check(name: str, check: ReadinessCheck) -> tuple[str, bool]:
    try:
        await asyncio.wait_for(check(), READINESS_TIMEOUT_SECONDS)
    except Exception:  # pylint: disable=broad-exception-caught
        logger.warning("readiness check failed", extra={"check": name}, exc_info=True)
        return name, False
    return name, True


def _default_readiness_checks(
    settings: Settings, redis_client: aioredis.Redis, storage: Storage
) -> dict[str, ReadinessCheck]:
    engine = None

    async def database() -> None:
        nonlocal engine
        if engine is None:  # built on first use, so the app starts without a driver or database
            engine = create_engine(settings.database_url, pool_pre_ping=True)

        def ping() -> None:
            with engine.connect() as connection:
                connection.execute(text("SELECT 1"))

        await run_in_threadpool(ping)

    async def redis() -> None:
        await redis_client.ping()

    async def object_store() -> None:
        await run_in_threadpool(storage.check_reachable)

    return {"database": database, "redis": redis, "object_store": object_store}


def _build_router(
    registry: FormatRegistry, metrics: Metrics, readiness_checks: Mapping[str, ReadinessCheck]
) -> tuple[APIRouter, APIRouter]:
    public = APIRouter()
    protected = APIRouter(
        # The scheme only documents the Bearer security in OpenAPI. Verification is the second one.
        dependencies=[Depends(_BEARER_SCHEME), Depends(get_current_user)],
        responses={401: {"model": ErrorResponse}},
    )

    @public.get("/health/live", response_model=HealthResponse, tags=["health"])
    async def live() -> HealthResponse:
        """Liveness: 200 while the process runs (Req 2.1)."""
        return HealthResponse(status="ok")

    @public.get(
        "/health/ready",
        response_model=HealthResponse,
        responses={503: {"model": HealthResponse}},
        tags=["health"],
    )
    async def ready() -> JSONResponse:
        """Readiness: 200 when database, Redis and object store answer, else 503 (Req 2.2)."""
        results = dict(
            await asyncio.gather(*(_run_check(n, c) for n, c in readiness_checks.items()))
        )
        ok = all(results.values())
        body = HealthResponse(
            status="ready" if ok else "unavailable",
            checks={n: "ok" if good else "unavailable" for n, good in results.items()},
        )
        return JSONResponse(status_code=200 if ok else 503, content=body.model_dump())

    @protected.get("/formats", response_model=FormatsResponse, tags=["formats"])
    async def formats() -> FormatsResponse:
        """List the audio formats the platform accepts (Req 9.6)."""
        return FormatsResponse(
            formats=[
                FormatItem(
                    name=info.name,
                    extensions=list(info.extensions),
                    mime_types=list(info.mime_types),
                    lossy=info.lossy,
                )
                for info in registry.supported()
            ]
        )

    @protected.get("/metrics", response_class=PlainTextResponse, include_in_schema=False)
    async def metrics_endpoint() -> PlainTextResponse:
        """Prometheus text metrics. Needs a token like every non-health route (Req 3.1)."""
        return PlainTextResponse(
            metrics.render(), media_type="text/plain; version=0.0.4; charset=utf-8"
        )

    protected.include_router(uploads_router)
    protected.include_router(capacity_router)
    protected.include_router(references_router)
    protected.include_router(jobs_router)

    return public, protected


def create_app(  # pylint: disable=too-many-arguments,too-many-locals
    settings: Settings | None = None,
    *,
    verifier: TokenVerifier | None = None,
    redis_client: aioredis.Redis | None = None,
    storage: Storage | None = None,
    registry: FormatRegistry | None = None,
    readiness_checks: Mapping[str, ReadinessCheck] | None = None,
    log_stream: TextIO | None = None,
    session_factory: sessionmaker[Session] | None = None,
    job_queue: JobQueue | None = None,
) -> FastAPI:
    """Build the application. Every collaborator can be replaced, which tests rely on."""
    settings = settings or get_settings()
    configure_logging("api", settings.log_level, log_stream)
    registry = registry or default_registry()

    owns_redis = redis_client is None
    if redis_client is None:
        redis_client = aioredis.Redis.from_url(
            settings.redis_url, socket_timeout=1.0, socket_connect_timeout=1.0
        )
    verifier = verifier or TokenVerifier.from_settings(settings)
    metrics = Metrics()
    limiter = RateLimiter(
        redis_client,  # type: ignore[arg-type]
        user_limit=settings.rate_limit_user_per_min,
        anon_limit=settings.rate_limit_anon_per_min,
    )
    if readiness_checks is None:
        readiness_checks = _default_readiness_checks(
            settings, redis_client, storage or storage_from_settings(settings)
        )

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        yield
        if owns_redis:
            await redis_client.aclose()

    app = FastAPI(
        title="Audio Watermark API",
        version=API_VERSION,
        lifespan=lifespan,
        docs_url=None,  # the interactive docs would be served without a token (Req 3.1)
        redoc_url=None,
        responses={429: {"model": ErrorResponse}},
    )
    app.state.settings = settings
    app.state.verifier = verifier
    app.state.metrics = metrics
    app.state.redis = redis_client
    app.state.storage = storage
    app.state.session_factory = session_factory
    app.state.job_queue = job_queue
    app.state.algorithms = None
    app.state.registry = registry

    app.add_exception_handler(AuthenticationError, authentication_error_handler)
    app.add_exception_handler(ApiError, api_error_handler)
    app.add_exception_handler(RequestValidationError, validation_error_handler)
    app.add_exception_handler(RateLimitExceeded, rate_limit_exceeded_handler)

    public, protected = _build_router(registry, metrics, readiness_checks)
    app.include_router(public)
    app.include_router(protected)

    # Added last runs first: the request context wraps the rate limiter.
    app.add_middleware(
        RateLimitMiddleware,
        limiter=limiter,
        verifier=verifier,
        metrics=metrics,
        exempt_paths=settings.rate_limit_exempt_paths,
    )
    app.add_middleware(RequestContextMiddleware, metrics=metrics)
    return app
