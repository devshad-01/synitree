"""Optimistic concurrency: `ETag: "<version>"` out, `If-Match: "<version>"` required in."""

from typing import Annotated

from fastapi import Depends, Header

from synitree.shared.errors import PreconditionFailedError, PreconditionRequiredError


def etag(version: int) -> str:
    return f'"{version}"'


async def _if_match(
    if_match: Annotated[
        str | None, Header(description='The ETag being updated, e.g. `"3"`')
    ] = None,
) -> int:
    if if_match is None:
        raise PreconditionRequiredError("this update needs an If-Match header with the ETag")
    value = if_match.strip().removeprefix("W/").strip('"')
    if not value.isdigit():
        # A malformed tag can't match any version, so it fails the precondition.
        raise PreconditionFailedError("If-Match doesn't match the current version")
    return int(value)


IfMatchVersion = Annotated[int, Depends(_if_match)]
