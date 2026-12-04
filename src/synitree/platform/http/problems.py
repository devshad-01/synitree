"""RFC 9457 problem details. Every error response, from any layer, leaves through here."""

from collections.abc import Mapping
from http import HTTPStatus
from typing import Any, cast

import structlog
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from synitree.shared import errors

PROBLEM_JSON = "application/problem+json"

_DOMAIN_STATUS: dict[type[errors.SynitreeError], HTTPStatus] = {
    errors.ValidationFailedError: HTTPStatus.UNPROCESSABLE_CONTENT,
    errors.NotFoundError: HTTPStatus.NOT_FOUND,
    errors.ConflictError: HTTPStatus.CONFLICT,
    errors.UnauthenticatedError: HTTPStatus.UNAUTHORIZED,
    errors.ForbiddenError: HTTPStatus.FORBIDDEN,
    errors.RateLimitedError: HTTPStatus.TOO_MANY_REQUESTS,
    errors.UnavailableError: HTTPStatus.SERVICE_UNAVAILABLE,
}

_STATUS_CODES = {
    HTTPStatus.NOT_FOUND: "not_found",
    HTTPStatus.METHOD_NOT_ALLOWED: "method_not_allowed",
    HTTPStatus.CONTENT_TOO_LARGE: "body_too_large",
}


def problem(
    status: HTTPStatus,
    code: str,
    detail: str | None = None,
    *,
    headers: Mapping[str, str] | None = None,
    **extra: Any,
) -> JSONResponse:
    body: dict[str, Any] = {"type": "about:blank", "title": status.phrase, "status": status.value}
    body["code"] = code
    if detail:
        body["detail"] = detail
    request_id = structlog.contextvars.get_contextvars().get("request_id")
    if request_id:
        body["request_id"] = request_id
    body.update(extra)
    return JSONResponse(
        body, status_code=status.value, media_type=PROBLEM_JSON, headers=dict(headers or {})
    )


def status_for(exc: errors.SynitreeError) -> HTTPStatus:
    for cls in type(exc).__mro__:
        if cls in _DOMAIN_STATUS:
            return _DOMAIN_STATUS[cls]
    return HTTPStatus.INTERNAL_SERVER_ERROR


def install_problem_handlers(app: FastAPI) -> None:
    async def domain_error(_: Request, exc: Exception) -> JSONResponse:
        exc = cast("errors.SynitreeError", exc)
        return problem(status_for(exc), exc.code, exc.detail)

    async def http_error(_: Request, exc: Exception) -> JSONResponse:
        exc = cast("StarletteHTTPException", exc)
        status = HTTPStatus(exc.status_code)
        code = _STATUS_CODES.get(status, status.phrase.lower().replace(" ", "_"))
        detail = exc.detail if exc.detail != status.phrase else None
        return problem(status, code, detail, headers=exc.headers)

    async def validation_error(_: Request, exc: Exception) -> JSONResponse:
        exc = cast("RequestValidationError", exc)
        fields = [
            {"location": list(err["loc"]), "message": err["msg"], "type": err["type"]}
            for err in exc.errors()
        ]
        return problem(
            HTTPStatus.UNPROCESSABLE_CONTENT,
            "validation_failed",
            "the request didn't match the schema",
            errors=fields,
        )

    app.add_exception_handler(errors.SynitreeError, domain_error)
    app.add_exception_handler(StarletteHTTPException, http_error)
    app.add_exception_handler(RequestValidationError, validation_error)
