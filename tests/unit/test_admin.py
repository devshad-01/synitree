from collections.abc import AsyncIterator

import httpx
import pytest
from prometheus_client import CollectorRegistry

from synitree.platform.http.app_factory import create_admin_app
from synitree.platform.telemetry.metrics import HttpMetrics


class Switch:
    def __init__(self) -> None:
        self.ok = True

    async def __call__(self) -> bool:
        return self.ok


@pytest.fixture
def db_check() -> Switch:
    return Switch()


@pytest.fixture
async def admin(db_check: Switch) -> AsyncIterator[httpx.AsyncClient]:
    registry = CollectorRegistry()
    app = create_admin_app(
        version="test",
        metrics=HttpMetrics(registry),
        registry=registry,
        checks={"database": db_check},
    )
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://admin") as client:
        yield client


async def test_livez_ignores_dependencies(admin: httpx.AsyncClient, db_check: Switch) -> None:
    db_check.ok = False
    response = await admin.get("/livez")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


async def test_readyz_follows_checks(admin: httpx.AsyncClient, db_check: Switch) -> None:
    ready = await admin.get("/readyz")
    assert ready.status_code == 200
    assert ready.json() == {"status": "ready", "checks": {"database": "ok"}}

    db_check.ok = False
    down = await admin.get("/readyz")
    assert down.status_code == 503
    assert down.json() == {"status": "unavailable", "checks": {"database": "failing"}}


async def test_probes_reject_other_methods(admin: httpx.AsyncClient) -> None:
    response = await admin.post("/livez")
    assert response.status_code == 405
    assert response.json()["code"] == "method_not_allowed"


async def test_metrics_endpoint_exposes_prometheus_text(admin: httpx.AsyncClient) -> None:
    await admin.get("/livez")
    response = await admin.get("/metrics")
    assert response.status_code == 200
    assert 'synitree_http_requests_total{method="GET",route="/livez",status="200"}' in response.text
