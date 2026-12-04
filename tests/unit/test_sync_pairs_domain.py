import datetime as dt
import uuid

import pytest

from synitree.controlplane.sync_pairs import domain
from synitree.controlplane.sync_pairs.domain import (
    ConflictPolicy,
    DeletePolicy,
    Side,
    State,
    SyncPair,
)
from synitree.shared.errors import ValidationFailedError
from synitree.shared.ids import TenantId
from synitree.shared.mapping import Direction

NOW = dt.datetime(2026, 1, 1, tzinfo=dt.UTC)
GITEA, TAIGA = uuid.uuid4(), uuid.uuid4()


def pair(**mapping_field: str) -> SyncPair:
    return domain.new_pair(
        TenantId(uuid.uuid4()),
        side_a=Side(GITEA, "issue"),
        side_b=Side(TAIGA, "user_story"),
        direction=Direction.A_TO_B,
        mapping={"fields": [{"a": "title", "b": "subject", **mapping_field}]},
        conflict_policy=ConflictPolicy.PREFER_A,
        delete_policy=DeletePolicy.IGNORE,
        now=NOW,
    )


def test_new_pairs_start_active_at_version_one() -> None:
    created = pair()
    assert created.state is State.ACTIVE
    assert created.version == 1


def test_an_entity_cannot_sync_with_itself() -> None:
    with pytest.raises(ValidationFailedError, match="itself"):
        domain.new_pair(
            TenantId(uuid.uuid4()),
            side_a=Side(GITEA, "issue"),
            side_b=Side(GITEA, "issue"),
            direction=Direction.BOTH,
            mapping={"fields": [{"a": "title", "b": "title"}]},
            conflict_policy=ConflictPolicy.PREFER_A,
            delete_policy=DeletePolicy.IGNORE,
            now=NOW,
        )


@pytest.mark.parametrize("entity", ["Issue", "", "user-story", "9x"])
def test_entities_are_identifiers(entity: str) -> None:
    with pytest.raises(ValidationFailedError):
        Side(GITEA, entity)


def test_changing_direction_rechecks_the_mapping() -> None:
    lossy = pair(transform="lower")
    with pytest.raises(ValidationFailedError) as exc:
        lossy.revise(NOW, direction=Direction.BOTH)
    assert exc.value.issues


def test_revise_bumps_version_and_keeps_the_rest() -> None:
    revised = pair().revise(NOW + dt.timedelta(seconds=1), delete_policy=DeletePolicy.TOMBSTONE)
    assert revised.version == 2
    assert revised.delete_policy is DeletePolicy.TOMBSTONE
    assert revised.conflict_policy is ConflictPolicy.PREFER_A


def test_state_changes_are_idempotent() -> None:
    active = pair()
    assert active.with_state(State.ACTIVE, NOW) is active
    paused = active.with_state(State.PAUSED, NOW)
    assert paused.version == 2
    assert paused.with_state(State.PAUSED, NOW) is paused
