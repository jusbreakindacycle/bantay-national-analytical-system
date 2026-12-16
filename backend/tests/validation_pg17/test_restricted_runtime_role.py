"""Validation-only: restricted runtime role on PostgreSQL. Not production code.

The administrator connection is used only to create disposable test roles and to
grant the minimum privileges the application needs. Every assertion about runtime
behaviour is made while connected as the restricted runtime role. Passwords are
generated per run, are never printed, and are never written to the repository.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import uuid
import warnings
from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from bantay.audit import ledger
from bantay.authorization.service import authorize_and_record
from bantay.database import build_engine, build_session_factory
from bantay.models import AuditEvent, PolicyDecision
from bantay.synthetic.seed import LEGAL_BASIS, PURPOSE

ADMIN_URL = os.getenv("DATABASE_URL", "")
pytestmark = pytest.mark.skipif(
    not ADMIN_URL.startswith(("postgresql://", "postgresql+psycopg://")),
    reason="PostgreSQL only",
)

INSUFFICIENT_PRIVILEGE = "42501"
_SAFE_SECRET = re.compile(r"^[A-Za-z0-9_-]+$")
REPORT: dict[str, Any] = {}


def _runtime_url(password: str, admin: str, role: str) -> str:
    return (
        make_url(admin).set(username=role, password=password).render_as_string(hide_password=False)
    )


@pytest.fixture(scope="module")
def test_roles() -> Iterator[dict[str, str]]:
    suffix = uuid.uuid4().hex[:8]
    names = {
        "runtime": f"rt_{suffix}_runtime",
        "verifier": f"rt_{suffix}_verifier",
        "owner": f"rt_{suffix}_owner",
        "migrator": f"rt_{suffix}_migrator",
    }
    passwords = {key: secrets.token_urlsafe(32) for key in ("runtime", "verifier")}
    for value in passwords.values():
        assert _SAFE_SECRET.match(value)
    admin = create_engine(ADMIN_URL)
    try:
        with admin.begin() as c:
            c.execute(text(f"CREATE ROLE {names['owner']} NOLOGIN NOINHERIT"))
            c.execute(text(f"CREATE ROLE {names['migrator']} NOLOGIN NOINHERIT"))
            c.execute(
                text(
                    f"CREATE ROLE {names['runtime']} LOGIN NOSUPERUSER NOINHERIT "
                    "NOCREATEDB NOCREATEROLE NOBYPASSRLS "
                    f"PASSWORD '{passwords['runtime']}'"
                )
            )
            c.execute(
                text(
                    f"CREATE ROLE {names['verifier']} LOGIN NOSUPERUSER NOINHERIT "
                    "NOCREATEDB NOCREATEROLE NOBYPASSRLS "
                    f"PASSWORD '{passwords['verifier']}'"
                )
            )
            # Minimum grants for the current application path, as found in the code:
            # ledger reads and locks the head row; the service inserts decisions and
            # events; the head row is updated on append.
            c.execute(text(f"GRANT SELECT ON ALL TABLES IN SCHEMA public TO {names['runtime']}"))
            c.execute(text(f"GRANT INSERT ON policy_decisions, audit_events TO {names['runtime']}"))
            c.execute(text(f"GRANT SELECT, UPDATE ON audit_chain_head TO {names['runtime']}"))
            c.execute(
                text(f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {names['runtime']}")
            )
            c.execute(text(f"GRANT SELECT ON ALL TABLES IN SCHEMA public TO {names['verifier']}"))
        yield {
            **names,
            "runtime_password": passwords["runtime"],
            "verifier_password": passwords["verifier"],
        }
    finally:
        with admin.begin() as c:
            for role in names.values():
                c.execute(text(f"DROP OWNED BY {role}"))
                c.execute(text(f"DROP ROLE IF EXISTS {role}"))
        admin.dispose()


@pytest.fixture(scope="module")
def runtime_engine(test_roles: dict[str, str]) -> Iterator[Engine]:
    url = _runtime_url(test_roles["runtime_password"], ADMIN_URL, test_roles["runtime"])
    engine = build_engine(url)
    yield engine
    engine.dispose()


def _expect_denied(engine: Engine, sql: str, params: dict[str, Any] | None = None) -> str:
    with engine.connect() as connection:
        with pytest.raises(DBAPIError) as info:
            connection.execute(text(sql), params or {})
            connection.commit()
    sqlstate = getattr(info.value.orig, "sqlstate", None)
    assert sqlstate == INSUFFICIENT_PRIVILEGE, f"expected 42501, got {sqlstate}"
    return str(sqlstate)


def _count(engine: Engine, model: type) -> int:
    with Session(engine) as session:
        return int(session.scalar(select(func.count()).select_from(model)) or 0)


def test_runtime_role_is_not_privileged(runtime_engine: Engine) -> None:
    with runtime_engine.connect() as connection:
        row = connection.execute(
            text(
                "SELECT rolname, rolsuper, rolinherit, rolcreaterole, rolcreatedb, "
                "rolbypassrls, rolcanlogin FROM pg_roles WHERE rolname = current_user"
            )
        ).one()
    REPORT["runtime_role_attributes"] = [str(value) for value in row]
    assert row.rolsuper is False
    assert row.rolinherit is False
    assert row.rolcreaterole is False
    assert row.rolcreatedb is False
    assert row.rolbypassrls is False


def test_required_application_operations_work(runtime_engine: Engine) -> None:
    before_decisions = _count(runtime_engine, PolicyDecision)
    before_events = _count(runtime_engine, AuditEvent)
    factory = build_session_factory(runtime_engine)
    with factory() as session:
        authorize_and_record(
            session,
            environment="synthetic",
            actor_id="synthetic-analyst-001",
            matter_id="SYN-MATTER-001",
            resource_id="SYN-RECORD-001",
            purpose_code=PURPOSE,
            legal_basis_reference=LEGAL_BASIS,
            correlation_id=str(uuid.uuid4()),
        )
    with factory() as session:
        authorize_and_record(
            session,
            environment="synthetic",
            actor_id="synthetic-analyst-002",
            matter_id="SYN-MATTER-001",
            resource_id="SYN-RECORD-001",
            purpose_code=PURPOSE,
            legal_basis_reference=LEGAL_BASIS,
            correlation_id=str(uuid.uuid4()),
        )
    assert _count(runtime_engine, PolicyDecision) == before_decisions + 2
    assert _count(runtime_engine, AuditEvent) == before_events + 2
    with factory() as session:
        assert ledger.verify_audit_chain(session) is True


def test_runtime_cannot_update_audit_events(runtime_engine: Engine) -> None:
    REPORT["update_audit_events"] = _expect_denied(
        runtime_engine, "UPDATE audit_events SET reason_code = 'tampered'"
    )


def test_runtime_cannot_delete_audit_events(runtime_engine: Engine) -> None:
    REPORT["delete_audit_events"] = _expect_denied(runtime_engine, "DELETE FROM audit_events")


def test_runtime_cannot_truncate_audit_tables(runtime_engine: Engine) -> None:
    REPORT["truncate_audit_events"] = _expect_denied(runtime_engine, "TRUNCATE audit_events")
    REPORT["truncate_policy_decisions"] = _expect_denied(
        runtime_engine, "TRUNCATE policy_decisions"
    )


def test_runtime_cannot_disable_or_alter_protective_triggers(runtime_engine: Engine) -> None:
    REPORT["disable_triggers_audit_events"] = _expect_denied(
        runtime_engine, "ALTER TABLE audit_events DISABLE TRIGGER ALL"
    )
    REPORT["drop_trigger_audit_events"] = _expect_denied(
        runtime_engine, "DROP TRIGGER audit_events_append_only ON audit_events"
    )
    REPORT["create_trigger_on_audit_events"] = _expect_denied(
        runtime_engine,
        "CREATE TRIGGER rt_probe BEFORE UPDATE ON audit_events "
        "FOR EACH ROW EXECUTE FUNCTION bantay_reject_immutable_change()",
    )


def test_runtime_cannot_create_objects_in_public(runtime_engine: Engine) -> None:
    REPORT["create_table_public"] = _expect_denied(
        runtime_engine, "CREATE TABLE public.rt_probe (id integer)"
    )


def test_runtime_cannot_assume_other_roles(
    runtime_engine: Engine, test_roles: dict[str, str]
) -> None:
    admin_user = make_url(ADMIN_URL).username or "postgres"
    targets = {
        "owner": test_roles["owner"],
        "migrator": test_roles["migrator"],
        "admin_superuser": admin_user,
    }
    for label, target in targets.items():
        REPORT[f"set_role_{label}"] = _expect_denied(runtime_engine, f"SET ROLE {target}")


def test_denied_operations_leave_audit_state_unchanged(runtime_engine: Engine) -> None:
    before = _count(runtime_engine, AuditEvent)
    with runtime_engine.connect() as connection:
        before_hash = connection.execute(
            text("SELECT last_hash FROM audit_chain_head WHERE id = 1")
        ).scalar_one()
    _expect_denied(runtime_engine, "UPDATE audit_events SET decision = 'deny'")
    _expect_denied(runtime_engine, "DELETE FROM audit_events")
    assert _count(runtime_engine, AuditEvent) == before
    with runtime_engine.connect() as connection:
        after_hash = connection.execute(
            text("SELECT last_hash FROM audit_chain_head WHERE id = 1")
        ).scalar_one()
    assert after_hash == before_hash
    factory = build_session_factory(runtime_engine)
    with factory() as session:
        assert ledger.verify_audit_chain(session) is True


def test_verifier_role_is_read_only(test_roles: dict[str, str]) -> None:
    engine = build_engine(
        _runtime_url(test_roles["verifier_password"], ADMIN_URL, test_roles["verifier"])
    )
    try:
        with engine.connect() as connection:
            count = connection.execute(text("SELECT count(*) FROM audit_events")).scalar_one()
        assert int(count) >= 0
        REPORT["verifier_select_audit_events"] = "allowed"
        REPORT["verifier_insert_audit_events"] = _expect_denied(
            engine,
            "INSERT INTO audit_events SELECT * FROM audit_events LIMIT 0",
        )
        REPORT["verifier_update_audit_events"] = _expect_denied(
            engine, "UPDATE audit_events SET reason_code = 'x'"
        )
    finally:
        engine.dispose()


def test_direct_insert_is_possible_and_is_only_detected_by_chain_verification(
    runtime_engine: Engine,
) -> None:
    """Known gap, recorded as a finding: the runtime role has INSERT on audit_events.

    A row inserted outside the authorization service is accepted by the database.
    Chain verification is the only control that can notice it.
    """
    with runtime_engine.connect() as connection:
        head = connection.execute(
            text("SELECT last_sequence, last_hash FROM audit_chain_head WHERE id = 1")
        ).one()
        decision_id = connection.execute(
            text("SELECT decision_id FROM policy_decisions LIMIT 1")
        ).scalar_one()
    with runtime_engine.connect() as connection:
        connection.execute(
            text(
                "INSERT INTO audit_events (event_id, sequence, policy_decision_id, event_type, "
                "actor_id, action, resource_id, matter_id, decision, reason_code, policy_version, "
                "correlation_id, occurred_at, previous_hash, event_hash) VALUES "
                "(:event_id, :sequence, :decision_id, 'probe', 'synthetic-analyst-001', "
                "'synthetic.record.read', 'SYN-RECORD-001', 'SYN-MATTER-001', 'allow', 'probe', "
                "'probe', :correlation, now(), :previous_hash, :event_hash)"
            ),
            {
                "event_id": str(uuid.uuid4()),
                "sequence": int(head.last_sequence) + 1,
                "decision_id": decision_id,
                "correlation": str(uuid.uuid4()),
                "previous_hash": head.last_hash,
                "event_hash": "0" * 64,
            },
        )
        connection.commit()
    factory = build_session_factory(runtime_engine)
    with factory() as session:
        REPORT["chain_verification_after_direct_insert"] = bool(ledger.verify_audit_chain(session))
    assert REPORT["chain_verification_after_direct_insert"] is False


def test_zz_report_privilege_enumeration(
    test_roles: dict[str, str], runtime_engine: Engine
) -> None:
    with runtime_engine.connect() as connection:
        rows = connection.execute(
            text(
                "SELECT c.relname, COALESCE(r.rolname, 'PUBLIC') AS grantee, a.privilege_type "
                "FROM pg_class c "
                "JOIN pg_namespace n ON n.oid = c.relnamespace AND n.nspname = 'public' "
                "CROSS JOIN LATERAL aclexplode(COALESCE(c.relacl, acldefault('r', c.relowner))) a "
                "LEFT JOIN pg_roles r ON r.oid = a.grantee "
                "WHERE c.relkind = 'r' AND c.relname IN "
                "('audit_events', 'policy_decisions', 'audit_chain_head') "
                "ORDER BY 1, 2, 3"
            )
        ).fetchall()
    REPORT["effective_table_privileges_audit_tables"] = [list(map(str, row)) for row in rows]
    public_rows = [row for row in rows if row[1] == "PUBLIC"]
    assert public_rows == []
    warnings.warn(
        "RESTRICTED_ROLE_REPORT " + json.dumps(REPORT, sort_keys=True, default=str),
        stacklevel=1,
    )
