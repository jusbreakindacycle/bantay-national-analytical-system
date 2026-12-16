from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime

import pytest

from bantay.authorization.policy import (
    ActorContext,
    MatterContext,
    PolicyInput,
    SourceContext,
    evaluate_policy,
)
from bantay.synthetic.seed import LEGAL_BASIS, PURPOSE

NOW = datetime(2026, 12, 15, 0, 0, tzinfo=UTC)
ACTOR = ActorContext(
    actor_id="synthetic-analyst-001",
    role="analyst",
    is_active=True,
    is_synthetic=True,
)
SOURCE = SourceContext(
    source_id="SYN-SOURCE-001",
    classification="synthetic",
    status="enabled",
    permitted_purposes=(PURPOSE,),
    available_fields=("record_id", "title", "content"),
    is_synthetic=True,
)
MATTER = MatterContext(
    matter_id="SYN-MATTER-001",
    status="approved",
    purpose_code=PURPOSE,
    legal_basis_reference=LEGAL_BASIS,
    authorized_actor_ids=("synthetic-analyst-001",),
    allowed_actions=("synthetic.record.read",),
    allowed_resource_ids=("SYN-RECORD-001",),
    allowed_source_ids=("SYN-SOURCE-001",),
    allowed_fields=("record_id", "title", "content"),
    expires_at=datetime(2030, 1, 1, tzinfo=UTC),
    is_synthetic=True,
)


def request(**overrides: object) -> PolicyInput:
    base = PolicyInput(
        environment="synthetic",
        actor=ACTOR,
        matter=MATTER,
        source=SOURCE,
        requested_fields=("title", "content"),
        action="synthetic.record.read",
        resource_id="SYN-RECORD-001",
        purpose_code=PURPOSE,
        legal_basis_reference=LEGAL_BASIS,
        requested_at=NOW,
    )
    return replace(base, **overrides)


def test_fully_scoped_synthetic_request_is_allowed() -> None:
    result = evaluate_policy(request())
    assert result.decision == "allow"
    assert result.reason_code == "authorized"


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        ({"environment": "production"}, "environment_not_synthetic"),
        ({"actor": None}, "actor_unrecognized"),
        ({"actor": replace(ACTOR, is_synthetic=False)}, "actor_not_synthetic"),
        ({"actor": replace(ACTOR, is_active=False)}, "actor_inactive"),
        ({"actor": replace(ACTOR, role="viewer")}, "role_not_permitted"),
        ({"matter": None}, "matter_not_found"),
        ({"matter": replace(MATTER, is_synthetic=False)}, "matter_not_synthetic"),
        ({"matter": replace(MATTER, status="pending")}, "matter_not_approved"),
        (
            {"matter": replace(MATTER, expires_at=datetime(2020, 1, 1, tzinfo=UTC))},
            "matter_expired",
        ),
        ({"actor": replace(ACTOR, actor_id="synthetic-analyst-002")}, "actor_not_assigned"),
        ({"purpose_code": "SYNTHETIC_OTHER_PURPOSE"}, "purpose_mismatch"),
        ({"legal_basis_reference": "SYNTHETIC_OTHER_BASIS"}, "legal_basis_mismatch"),
        ({"action": "synthetic.record.export"}, "action_not_allowed"),
        ({"resource_id": "SYN-RECORD-002"}, "resource_out_of_scope"),
        ({"source": None}, "source_not_found"),
        ({"source": replace(SOURCE, is_synthetic=False)}, "source_not_synthetic"),
        (
            {"source": replace(SOURCE, classification="protected")},
            "source_classification_not_synthetic",
        ),
        ({"source": replace(SOURCE, status="disabled")}, "source_disabled"),
        ({"source": replace(SOURCE, source_id="SYN-SOURCE-002")}, "source_out_of_scope"),
        (
            {"source": replace(SOURCE, permitted_purposes=("SYNTHETIC_OTHER_PURPOSE",))},
            "source_purpose_not_permitted",
        ),
        ({"requested_fields": ()}, "fields_required"),
        ({"requested_fields": ("title", "administrative_notes")}, "field_out_of_scope"),
        (
            {"source": replace(SOURCE, available_fields=("record_id", "title"))},
            "field_not_available_from_source",
        ),
        ({"requested_fields": ("title", "title")}, "duplicate_requested_fields"),
    ],
)
def test_policy_denies_every_missing_or_mismatched_condition(
    overrides: dict[str, object], reason: str
) -> None:
    result = evaluate_policy(request(**overrides))
    assert result.decision == "deny"
    assert result.reason_code == reason


def test_expiry_at_exact_request_time_is_denied() -> None:
    result = evaluate_policy(request(matter=replace(MATTER, expires_at=NOW)))
    assert result.decision == "deny"
    assert result.reason_code == "matter_expired"
