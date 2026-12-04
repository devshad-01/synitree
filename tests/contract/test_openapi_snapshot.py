"""The committed `api/openapi.json` is the API contract; changing the API means updating it."""

import json
from pathlib import Path

from synitree.bootstrap.roles import openapi_document

SNAPSHOT = Path(__file__).resolve().parents[2] / "api" / "openapi.json"


def test_openapi_matches_committed_snapshot() -> None:
    committed = json.loads(SNAPSHOT.read_text())
    assert openapi_document() == committed, "API changed: run `make openapi` and commit the result"
