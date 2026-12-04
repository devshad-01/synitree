from collections.abc import AsyncIterator

import httpx
import pytest
from fastapi import APIRouter
from prometheus_client import CollectorRegistry
from pydantic import BaseModel

from synitree.platform.http.app_factory import create_api_app
from synitree.platform.http.problems import PROBLEM_JSON
from synitree.platform.telemetry.metrics import HttpMetrics
from synitree.shared.errors import NotFoundError

MAX_BODY = 64


class Item(BaseModel):
    name: str


def _router() -> APIRouter:
    router = APIRouter(prefix="/v1")

    @router.get("/items/{item_id}")
    async def get_item(item_id: int) -> dict[str, int]:
        if item_id == 404:
            raise NotFoundError("no such item")
        return {"id": item_id}

    @router.post("/items")
    async def create_item(item: Item) -> Item:
        return item

    @router.get("/crash")
    async def crash() -> None:
        raise RuntimeError("boom")

    return router


@pytest.fixture
def registry() -> CollectorRegistry:
    return CollectorRegistry()


@pytest.fixture
async def client(registry: CollectorRegistry) -> AsyncIterator[httpx.AsyncClient]:
    app = create_api_app(
        version="test",
        metrics=HttpMetrics(registry),
        max_body_bytes=MAX_BODY,
        routers=[_router()],
    )
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


async def test_request_id_is_generated_and_echoed(client: httpx.AsyncClient) -> None:
    response = await client.get("/v1/items/1")
    assert response.status_code == 200
    assert len(response.headers["x-request-id"]) == 32


@pytest.mark.parametrize(
    ("sent", "kept"),
    [("abc-123.DEF_4", True), ("has space", False), ("x" * 129, False)],
)
async def test_client_request_id_kept_only_when_safe(
    client: httpx.AsyncClient, sent: str, kept: bool
) -> None:
    response = await client.get("/v1/items/1", headers={"x-request-id": sent})
    assert (response.headers["x-request-id"] == sent) is kept


async def test_domain_error_becomes_problem(client: httpx.AsyncClient) -> None:
    response = await client.get("/v1/items/404", headers={"x-request-id": "req-1"})
    assert response.status_code == 404
    assert response.headers["content-type"] == PROBLEM_JSON
    body = response.json()
    assert body == {
        "type": "about:blank",
        "title": "Not Found",
        "status": 404,
        "code": "not_found",
        "detail": "no such item",
        "request_id": "req-1",
    }


async def test_crash_becomes_500_problem_without_leaking(client: httpx.AsyncClient) -> None:
    response = await client.get("/v1/crash")
    assert response.status_code == 500
    assert response.headers["content-type"] == PROBLEM_JSON
    assert response.json()["code"] == "internal"
    assert "boom" not in response.text
    assert response.headers["x-request-id"] == response.json()["request_id"]


async def test_validation_error_lists_fields(client: httpx.AsyncClient) -> None:
    response = await client.post("/v1/items", json={"nope": 1})
    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "validation_failed"
    assert body["errors"][0]["location"] == ["body", "name"]


@pytest.mark.parametrize(
    ("method", "path", "status", "code"),
    [("GET", "/v1/missing", 404, "not_found"), ("DELETE", "/v1/items", 405, "method_not_allowed")],
)
async def test_routing_errors_are_problems(
    client: httpx.AsyncClient, method: str, path: str, status: int, code: str
) -> None:
    response = await client.request(method, path)
    assert response.status_code == status
    assert response.headers["content-type"] == PROBLEM_JSON
    assert response.json()["code"] == code


async def test_body_limit_with_honest_content_length(client: httpx.AsyncClient) -> None:
    response = await client.post("/v1/items", json={"name": "x" * MAX_BODY})
    assert response.status_code == 413
    assert response.json()["code"] == "body_too_large"


async def test_body_limit_when_streamed_without_length(client: httpx.AsyncClient) -> None:
    async def chunks() -> AsyncIterator[bytes]:
        yield b'{"name": "'
        yield b"x" * MAX_BODY
        yield b'"}'

    response = await client.post(
        "/v1/items", content=chunks(), headers={"content-type": "application/json"}
    )
    assert response.status_code == 413


async def test_metrics_use_route_templates(
    client: httpx.AsyncClient, registry: CollectorRegistry
) -> None:
    await client.get("/v1/items/7")
    await client.get("/v1/items/8")
    await client.get("/v1/nowhere/123")

    def count(route: str, status: str) -> float | None:
        return registry.get_sample_value(
            "synitree_http_requests_total", {"method": "GET", "route": route, "status": status}
        )

    assert count("/v1/items/{item_id}", "200") == 2
    assert count("unmatched", "404") == 1
