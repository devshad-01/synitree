"""`/v1/api-keys`: issue, list and revoke the caller's tenant's keys."""

import uuid
from http import HTTPStatus
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status

from synitree.controlplane.api_keys.schemas import (
    ApiKeyOut,
    ApiKeyPage,
    CreateApiKey,
    IssuedApiKeyOut,
)
from synitree.controlplane.api_keys.service import ApiKeyService
from synitree.platform.http.auth import PrincipalDependency
from synitree.platform.http.problems import problem_responses
from synitree.shared.auth import Principal
from synitree.shared.pagination import DEFAULT_LIMIT, MAX_LIMIT, PageRequest, Position


def api_keys_router(service: ApiKeyService, principal: PrincipalDependency) -> APIRouter:
    router = APIRouter(
        prefix="/v1/api-keys",
        tags=["api keys"],
        responses=problem_responses(HTTPStatus.UNAUTHORIZED, HTTPStatus.UNPROCESSABLE_CONTENT),
    )

    @router.post("", status_code=status.HTTP_201_CREATED)
    async def issue(
        body: CreateApiKey, caller: Annotated[Principal, Depends(principal)], response: Response
    ) -> IssuedApiKeyOut:
        issued = await service.issue(caller, body.name)
        response.headers["Location"] = f"/v1/api-keys/{issued.key.id}"
        return IssuedApiKeyOut.issued(issued)

    @router.get("")
    async def list_keys(
        caller: Annotated[Principal, Depends(principal)],
        limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = DEFAULT_LIMIT,
        cursor: str | None = None,
    ) -> ApiKeyPage:
        after = Position.decode(cursor) if cursor else None
        page = await service.list(caller, PageRequest(limit, after))
        return ApiKeyPage(
            items=[ApiKeyOut.of(k) for k in page.items],
            next_cursor=page.next.encode() if page.next else None,
        )

    @router.delete(
        "/{key_id}",
        status_code=status.HTTP_204_NO_CONTENT,
        responses=problem_responses(HTTPStatus.NOT_FOUND),
    )
    async def revoke(key_id: uuid.UUID, caller: Annotated[Principal, Depends(principal)]) -> None:
        await service.revoke(caller, key_id)

    return router
