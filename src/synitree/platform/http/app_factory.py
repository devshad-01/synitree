"""Builds the two ASGI apps: the public API and the admin listener (probes + metrics)."""

from collections.abc import Iterable, Mapping

from fastapi import APIRouter, FastAPI, Response
from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, generate_latest

from synitree.platform.http.health import ReadinessCheck, health_router
from synitree.platform.http.middleware import (
    AccessLogMiddleware,
    BodyLimitMiddleware,
    RequestContextMiddleware,
)
from synitree.platform.http.problems import install_problem_handlers, install_problem_schema
from synitree.platform.telemetry.metrics import HttpMetrics

API_TITLE = "Synitree API"
API_PREFIX = "/v1"


def create_api_app(
    *,
    version: str,
    metrics: HttpMetrics,
    max_body_bytes: int,
    routers: Iterable[APIRouter] = (),
) -> FastAPI:
    app = FastAPI(
        title=API_TITLE,
        version=version,
        summary="Multi-tenant, bidirectional record sync.",
        docs_url="/docs",
        redoc_url=None,
        openapi_url="/openapi.json",
    )
    for router in routers:
        # FastAPI includes routers lazily, so only a router's own prefix reaches the route template
        # that metrics and logs label by. Each context router declares "/v1/<resource>" itself.
        if not router.prefix.startswith(API_PREFIX):
            raise ValueError(f"router prefix {router.prefix!r} must start with {API_PREFIX}")
        app.include_router(router)
    install_problem_handlers(app)
    install_problem_schema(app)
    _install_middleware(app, metrics, max_body_bytes, log_requests=True)
    return app


def create_admin_app(
    *,
    version: str,
    metrics: HttpMetrics,
    registry: CollectorRegistry,
    checks: Mapping[str, ReadinessCheck],
) -> FastAPI:
    app = FastAPI(
        title="Synitree admin", version=version, docs_url=None, redoc_url=None, openapi_url=None
    )
    app.include_router(health_router(checks))

    @app.get("/metrics", include_in_schema=False)
    async def metrics_endpoint() -> Response:
        return Response(generate_latest(registry), media_type=CONTENT_TYPE_LATEST)

    install_problem_handlers(app)
    _install_middleware(app, metrics, max_body_bytes=1024, log_requests=False)
    return app


def _install_middleware(
    app: FastAPI, metrics: HttpMetrics, max_body_bytes: int, *, log_requests: bool
) -> None:
    # Starlette wraps in reverse order of registration: the last added runs first.
    app.add_middleware(BodyLimitMiddleware, max_bytes=max_body_bytes)
    app.add_middleware(AccessLogMiddleware, metrics=metrics, log_requests=log_requests)
    app.add_middleware(RequestContextMiddleware)
