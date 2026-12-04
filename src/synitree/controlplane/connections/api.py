"""`/v1/connections`: register, read, update and remove external-system connections."""

import uuid
from http import HTTPStatus
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status

from synitree.controlplane.connections.schemas import (
    ConnectionOut,
    ConnectionPage,
    CreateConnection,
    UpdateConnection,
)
from synitree.controlplane.connections.service import ConnectionService
from synitree.platform.http.auth import PrincipalDependency
from synitree.platform.http.concurrency import IfMatchVersion, etag
from synitree.platform.http.problems import problem_responses
from synitree.shared.auth import Principal
from synitree.shared.pagination import DEFAULT_LIMIT, MAX_LIMIT, PageRequest, Position


def connections_router(service: ConnectionService, principal: PrincipalDependency) -> APIRouter:
    router = APIRouter(
        prefix="/v1/connections",
        tags=["connections"],
        responses=problem_responses(HTTPStatus.UNAUTHORIZED, HTTPStatus.UNPROCESSABLE_CONTENT),
    )
    Caller = Annotated[Principal, Depends(principal)]  # noqa: N806 - a type alias, not a variable

    @router.post(
        "", status_code=status.HTTP_201_CREATED, responses=problem_responses(HTTPStatus.CONFLICT)
    )
    async def create(body: CreateConnection, caller: Caller, response: Response) -> ConnectionOut:
        connection = await service.create(caller, body.to_new())
        response.headers["Location"] = f"/v1/connections/{connection.id}"
        response.headers["ETag"] = etag(connection.version)
        return ConnectionOut.of(connection)

    @router.get("")
    async def list_connections(
        caller: Caller,
        limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = DEFAULT_LIMIT,
        cursor: str | None = None,
    ) -> ConnectionPage:
        after = Position.decode(cursor) if cursor else None
        page = await service.list(caller, PageRequest(limit, after))
        return ConnectionPage(
            items=[ConnectionOut.of(c) for c in page.items],
            next_cursor=page.next.encode() if page.next else None,
        )

    @router.get("/{connection_id}", responses=problem_responses(HTTPStatus.NOT_FOUND))
    async def get(connection_id: uuid.UUID, caller: Caller, response: Response) -> ConnectionOut:
        connection = await service.get(caller, connection_id)
        response.headers["ETag"] = etag(connection.version)
        return ConnectionOut.of(connection)

    @router.patch(
        "/{connection_id}",
        responses=problem_responses(
            HTTPStatus.NOT_FOUND,
            HTTPStatus.CONFLICT,
            HTTPStatus.PRECONDITION_FAILED,
            HTTPStatus.PRECONDITION_REQUIRED,
        ),
    )
    async def update(
        connection_id: uuid.UUID,
        body: UpdateConnection,
        version: IfMatchVersion,
        caller: Caller,
        response: Response,
    ) -> ConnectionOut:
        connection = await service.update(caller, connection_id, version, body.to_changes())
        response.headers["ETag"] = etag(connection.version)
        return ConnectionOut.of(connection)

    @router.delete(
        "/{connection_id}",
        status_code=status.HTTP_204_NO_CONTENT,
        responses=problem_responses(HTTPStatus.NOT_FOUND, HTTPStatus.CONFLICT),
    )
    async def delete(connection_id: uuid.UUID, caller: Caller) -> None:
        await service.delete(caller, connection_id)

    return router
