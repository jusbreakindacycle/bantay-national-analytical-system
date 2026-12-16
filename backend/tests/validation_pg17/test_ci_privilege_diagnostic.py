"""Read-only PostgreSQL privilege diagnostic. PREPARED ONLY; NOT APPROVED FOR ANY BRANCH.

Reports facts through a pytest warning (shown in the default warnings summary, so no
workflow change is needed). It never prints the connection string or any password.
Only SELECT statements are run.
"""

import json
import os
import warnings

import pytest
from sqlalchemy import create_engine, text

DSN = os.environ.get("DATABASE_URL")

QUERIES = {
    "current_user": "SELECT current_user",
    "role_attributes": (
        "SELECT rolname, rolsuper, rolinherit, rolcreaterole, rolcreatedb, "
        "rolbypassrls, rolcanlogin "
        "FROM pg_roles WHERE rolname = current_user"
    ),
    "server_version": "SELECT current_setting('server_version')",
    "database_owner": (
        "SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname = current_database()"
    ),
    "schema_owner_public": (
        "SELECT pg_get_userbyid(nspowner) FROM pg_namespace WHERE nspname = 'public'"
    ),
    "table_owners": (
        "SELECT tablename, tableowner FROM pg_tables WHERE schemaname = 'public' ORDER BY tablename"
    ),
    "audit_table_privileges": (
        "SELECT table_name, privilege_type FROM information_schema.role_table_grants "
        "WHERE table_schema = 'public' "
        "AND table_name IN ('audit_events', 'policy_decisions', 'audit_chain_head') "
        "ORDER BY table_name, privilege_type"
    ),
    "public_schema_create": "SELECT has_schema_privilege('public', 'public', 'CREATE')",
    "triggers": ("SELECT tgname, tgenabled FROM pg_trigger WHERE NOT tgisinternal ORDER BY tgname"),
}


@pytest.mark.skipif(not DSN or "postgresql" not in DSN, reason="PostgreSQL URL not set")
def test_ci_privilege_diagnostic_report() -> None:
    engine = create_engine(DSN)  # type: ignore[arg-type]
    report: dict[str, object] = {}
    try:
        with engine.connect() as connection:
            for name, sql in QUERIES.items():
                rows = connection.execute(text(sql)).fetchall()
                report[name] = [list(map(str, row)) for row in rows]
    finally:
        engine.dispose()
    warnings.warn("CI_PRIVILEGE_DIAGNOSTIC " + json.dumps(report, sort_keys=True), stacklevel=1)
