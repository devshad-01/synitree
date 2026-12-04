"""`/v1/tenants` (operator) and `/v1/tenant` (the caller's own)."""

from http import HTTPStatus
from typing import Annotated

from fastapi import APIRouter, Depends, Response, status

from synitree.controlplane.api_keys.schemas import IssuedApiKeyOut
from synitree.controlplane.tenants.schemas import CreateTenant, ProvisionedTenantOut, TenantOut
from synitree.controlplane.tenants.service import TenantService
from synitree.platform.http.auth import OperatorDependency, PrincipalDependency
from synitree.platform.http.problems import problem_responses
from synitree.shared.auth import Principal


def tenants_router(
    service: TenantService, principal: PrincipalDependency, operator: OperatorDependency
) -> APIRouter:
    router = APIRouter(
        prefix="/v1",
        tags=["tenants"],
        responses=problem_responses(HTTPStatus.UNAUTHORIZED, HTTPStatus.UNPROCESSABLE_CONTENT),
    )

    @router.post(
        "/tenants",
        status_code=status.HTTP_201_CREATED,
        dependencies=[Depends(operator)],
        responses=problem_responses(HTTPStatus.FORBIDDEN),
    )
    async def provision(body: CreateTenant, response: Response) -> ProvisionedTenantOut:
        tenant, issued = await service.provision(body.name, body.api_key_name)
        response.headers["Location"] = "/v1/tenant"
        return ProvisionedTenantOut(
            tenant=TenantOut.of(tenant), api_key=IssuedApiKeyOut.issued(issued)
        )

    @router.get("/tenant")
    async def current(caller: Annotated[Principal, Depends(principal)]) -> TenantOut:
        return TenantOut.of(await service.current(caller))

    return router
