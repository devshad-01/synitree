"""`/v1/sync-pairs`: create, read, revise, pause, resume and remove sync pairs."""

import uuid
from http import HTTPStatus
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status

from synitree.controlplane.sync_pairs.domain import State
from synitree.controlplane.sync_pairs.schemas import (
    CreateSyncPair,
    SyncPairOut,
    SyncPairPage,
    UpdateSyncPair,
)
from synitree.controlplane.sync_pairs.service import SyncPairService
from synitree.platform.http.auth import PrincipalDependency
from synitree.platform.http.concurrency import IfMatchVersion, etag
from synitree.platform.http.problems import problem_responses
from synitree.shared.auth import Principal
from synitree.shared.pagination import DEFAULT_LIMIT, MAX_LIMIT, PageRequest, Position

# `:uuid` keeps the id from swallowing a `:pause` / `:resume` custom-method suffix.
_ONE = "/{pair_id:uuid}"


def sync_pairs_router(service: SyncPairService, principal: PrincipalDependency) -> APIRouter:
    router = APIRouter(
        prefix="/v1/sync-pairs",
        tags=["sync pairs"],
        responses=problem_responses(HTTPStatus.UNAUTHORIZED, HTTPStatus.UNPROCESSABLE_CONTENT),
    )
    Caller = Annotated[Principal, Depends(principal)]  # noqa: N806 - a type alias, not a variable

    def respond(response: Response, pair: SyncPairOut) -> SyncPairOut:
        response.headers["ETag"] = etag(pair.version)
        return pair

    @router.post(
        "", status_code=status.HTTP_201_CREATED, responses=problem_responses(HTTPStatus.CONFLICT)
    )
    async def create(body: CreateSyncPair, caller: Caller, response: Response) -> SyncPairOut:
        pair = await service.create(caller, body.to_new())
        response.headers["Location"] = f"/v1/sync-pairs/{pair.id}"
        return respond(response, SyncPairOut.of(pair))

    @router.get("")
    async def list_pairs(
        caller: Caller,
        limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = DEFAULT_LIMIT,
        cursor: str | None = None,
    ) -> SyncPairPage:
        after = Position.decode(cursor) if cursor else None
        page = await service.list(caller, PageRequest(limit, after))
        return SyncPairPage(
            items=[SyncPairOut.of(p) for p in page.items],
            next_cursor=page.next.encode() if page.next else None,
        )

    @router.get(_ONE, responses=problem_responses(HTTPStatus.NOT_FOUND))
    async def get(pair_id: uuid.UUID, caller: Caller, response: Response) -> SyncPairOut:
        return respond(response, SyncPairOut.of(await service.get(caller, pair_id)))

    @router.patch(
        _ONE,
        responses=problem_responses(
            HTTPStatus.NOT_FOUND, HTTPStatus.PRECONDITION_FAILED, HTTPStatus.PRECONDITION_REQUIRED
        ),
    )
    async def update(
        pair_id: uuid.UUID,
        body: UpdateSyncPair,
        version: IfMatchVersion,
        caller: Caller,
        response: Response,
    ) -> SyncPairOut:
        pair = await service.update(caller, pair_id, version, body.to_changes())
        return respond(response, SyncPairOut.of(pair))

    @router.post(f"{_ONE}:pause", responses=problem_responses(HTTPStatus.NOT_FOUND))
    async def pause(pair_id: uuid.UUID, caller: Caller, response: Response) -> SyncPairOut:
        """Stops new work for the pair. Pausing a paused pair changes nothing."""
        pair = await service.set_state(caller, pair_id, State.PAUSED)
        return respond(response, SyncPairOut.of(pair))

    @router.post(f"{_ONE}:resume", responses=problem_responses(HTTPStatus.NOT_FOUND))
    async def resume(pair_id: uuid.UUID, caller: Caller, response: Response) -> SyncPairOut:
        """Starts the pair again. Resuming an active pair changes nothing."""
        pair = await service.set_state(caller, pair_id, State.ACTIVE)
        return respond(response, SyncPairOut.of(pair))

    @router.delete(
        _ONE,
        status_code=status.HTTP_204_NO_CONTENT,
        responses=problem_responses(HTTPStatus.NOT_FOUND),
    )
    async def delete(pair_id: uuid.UUID, caller: Caller) -> None:
        await service.delete(caller, pair_id)

    return router
