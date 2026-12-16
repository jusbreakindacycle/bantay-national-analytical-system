# Database Privilege Separation: Inventory, Proposed Model, and Test Plan

Status: **Proposed. Architecture and planning only. The role migration is not implemented and is not authorized** (owner decision: privilege separation may proceed through architecture and implementation planning only; no production code or migration changes without further approval).

Evidence basis: read-only inventory of the candidate database (`evidence-v1.3/privilege/current_inventory_candidate.txt`); a scratch dry run of the proposed matrix on a disposable PostgreSQL 16.15 database (`privilege/proposed_matrix_dryrun.sql`, `proposed_matrix_results*.tsv`, `event_guard_results.tsv`). Single-model work. Not independently reviewed.

Maps to **IIRI-C01** (separation of duties and privileged authority) and supports **IIRI-C02/C03** (evidence custody and audit custody).

## 1. Current privilege inventory (verified)

Database `bantay_candidate_rerun`, PostgreSQL 16.15, fresh migration and seed on the candidate. Read-only queries.

| Object | Owner | Grants beyond owner | Notes |
|---|---|---|---|
| Database `bantay_candidate_rerun` | `bantay` | none recorded | — |
| Schema `public` | `pg_database_owner` | `USAGE` for PUBLIC; no `CREATE` for PUBLIC | PostgreSQL 15+ default |
| `alembic_version`, `audit_chain_head`, `audit_events`, `policy_decisions`, `synthetic_actors`, `synthetic_matters`, `synthetic_records` | `bantay` | none (`relacl` empty) | Owner holds all privileges, including TRUNCATE and TRIGGER |
| Sequence `audit_chain_head_id_seq` | `bantay` | none | — |
| Trigger `audit_events_append_only` | — | — | `BEFORE DELETE OR UPDATE`, enabled (`O`), function `bantay_reject_immutable_change()` |
| Trigger `policy_decisions_append_only` | — | — | `BEFORE DELETE OR UPDATE`, enabled (`O`) |
| Function `bantay_reject_immutable_change()` | `bantay` | — | **Not** `SECURITY DEFINER`; no fixed `search_path` |
| Default privileges (`pg_default_acl`) | none | — | — |
| Role `bantay` | **LOGIN, CREATEDB, NOT superuser** (in this replica) | — | **In CI the same name is `POSTGRES_USER` of the official image, which is documented as a superuser. Not verified live.** |
| Roles `postgres` | superuser | — | Sandbox administrator |
| Roles `bantay_app`, `bantay_migrator`, `bantay_owner` | LOGIN, no superuser | No grants on this database | Hypothetical roles created by earlier scratch experiments; **not in the repository** |

### Inventory findings

1. **The application connects as the table owner.** The CI `DATABASE_URL` uses `bantay`, which owns every audit table. Ownership includes UPDATE, DELETE, TRUNCATE, TRIGGER, and the right to disable or drop triggers. The triggers are the only write barrier, and an owner can disable them.
2. **The trigger set is incomplete.** There is no `BEFORE TRUNCATE` trigger, no `INSERT` validation, no DDL guard, and no protection of `audit_chain_head`.
3. **If CI's `bantay` is a superuser**, `session_replication_role = replica` bypasses all triggers for it. This is the most serious unverified assumption in this document. Verification step: run `SELECT rolsuper FROM pg_roles WHERE rolname = current_user` inside the CI job (requires a workflow change, not authorized).
4. **The append function is not a security boundary.** No such function exists in the repository; all writes are ORM inserts from the application role.

## 2. Proposed role and ownership structure

| Role (proposed name) | Login | Attributes | Owns | Purpose | Must not |
|---|---|---|---|---|---|
| `bantay_owner` | No | `NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT` | All tables, sequences, functions, schema `public` | Holds all object ownership. Cannot be used directly | Be used by any running service |
| `bantay_migrator` | Yes (migration pipeline only) | `NOINHERIT NOSUPERUSER`; member of `bantay_owner` with **SET only** (`INHERIT FALSE, SET TRUE`) | Nothing | Runs Alembic migrations via `SET ROLE bantay_owner` | Be present in any runtime environment; hold the runtime credential |
| `bantay_runtime` | Yes (application) | `NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE`; not a member of owner | Nothing | Application reads and calls the append functions | Own, alter, truncate, delete, update, create triggers, or create objects in `public` |
| `bantay_verifier` | Yes (verification job) | `NOINHERIT NOSUPERUSER` | Nothing | Read-only verification and reconciliation | Insert, update, or execute append functions |
| `bantay_signer_reader` | Yes (signing service only, if a DB-backed fact source is used) | `NOINHERIT NOSUPERUSER` | Nothing | Read-only authorization facts for the signing service | Write any table |
| `postgres` (superuser) | Break-glass only | superuser | — | Platform administration | Be used by any application. Use is a recorded break-glass event |

**Ownership rule:** all objects are owned by `bantay_owner`. The schema `public` is owned by `bantay_owner`. `CREATE` on `public` is revoked from PUBLIC.

## 3. Explicit GRANT/REVOKE matrix (proposed)

Notation: `S` SELECT, `I` INSERT, `U` UPDATE, `D` DELETE, `T` TRUNCATE, `X` EXECUTE, `—` none. "Owner" means `bantay_owner` (implicit full rights, exercised only via `SET ROLE`).

| Object | `bantay_owner` | `bantay_migrator` | `bantay_runtime` | `bantay_verifier` | `bantay_signer_reader` | PUBLIC |
|---|---|---|---|---|---|---|
| `policy_decisions` | owner | — | `S` only | `S` | `S` | — |
| `audit_events` | owner | — | `S` only | `S` | — | — |
| `audit_chain_head` | owner | — | — | `S` | — | — |
| `synthetic_actors`, `synthetic_matters`, `synthetic_records` | owner | — | `S` | `S` | `S` | — |
| `alembic_version` | owner | — | — | — | — | — |
| `audit_append_event(varchar, varchar, varchar)` (`SECURITY DEFINER`, `SET search_path = pg_catalog, public`) | owner | — | `X` | — | — | — |
| `policy_decision_record(...)` (`SECURITY DEFINER`, same search_path) | owner | — | `X` | — | — | — |
| Schema `public` | `CREATE, USAGE` | `USAGE` (via SET ROLE only) | `USAGE` | `USAGE` | `USAGE` | `USAGE` only; **`CREATE` revoked** |

### SQL

```sql
-- Roles (created by a superuser during provisioning; not by the application)
CREATE ROLE bantay_owner NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;
CREATE ROLE bantay_migrator LOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE;
CREATE ROLE bantay_runtime  LOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE;
CREATE ROLE bantay_verifier LOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE;
GRANT bantay_owner TO bantay_migrator WITH INHERIT FALSE, SET TRUE;

-- Ownership
ALTER SCHEMA public OWNER TO bantay_owner;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
ALTER TABLE policy_decisions OWNER TO bantay_owner;
ALTER TABLE audit_events OWNER TO bantay_owner;
ALTER TABLE audit_chain_head OWNER TO bantay_owner;
ALTER TABLE synthetic_actors OWNER TO bantay_owner;
ALTER TABLE synthetic_matters OWNER TO bantay_owner;
ALTER TABLE synthetic_records OWNER TO bantay_owner;
ALTER TABLE alembic_version OWNER TO bantay_owner;

-- Revoke everything from non-owners, then grant the minimum
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM PUBLIC, bantay_runtime, bantay_verifier, bantay_migrator;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO bantay_runtime, bantay_verifier, bantay_migrator;
GRANT SELECT ON policy_decisions, audit_events, synthetic_actors, synthetic_matters, synthetic_records TO bantay_runtime;
GRANT SELECT ON policy_decisions, audit_events, audit_chain_head TO bantay_verifier;
GRANT EXECUTE ON FUNCTION audit_append_event(varchar, varchar, varchar) TO bantay_runtime;
GRANT EXECUTE ON FUNCTION policy_decision_record(varchar, varchar, boolean) TO bantay_runtime;

-- Protections on audit objects (owner-level triggers apply to the owner too)
CREATE TRIGGER audit_events_no_truncate BEFORE TRUNCATE ON audit_events FOR EACH STATEMENT EXECUTE FUNCTION reject_audit_mutation();
CREATE TRIGGER policy_decisions_no_truncate BEFORE TRUNCATE ON policy_decisions FOR EACH STATEMENT EXECUTE FUNCTION reject_audit_mutation();
-- Event-trigger guard (created by a superuser; owner cannot create or drop event triggers)
CREATE EVENT TRIGGER guard_audit_ddl_trg ON ddl_command_end WHEN TAG IN ('ALTER TABLE','DROP TRIGGER','CREATE TRIGGER','DROP TABLE') EXECUTE FUNCTION guard_audit_ddl();
```

**Explicit denials (verified by the dry run, section 5):** `bantay_runtime` has no `INSERT`, `UPDATE`, `DELETE`, `TRUNCATE`, `REFERENCES`, or `TRIGGER` on any audit object; no `CREATE` in `public`; no membership in or `SET ROLE` to `bantay_owner`; no `session_replication_role`; no `ALTER` or ownership of any object. `bantay_verifier` has no write privilege and no `EXECUTE`.

## 4. Design requirements for the append functions (must be met before implementation)

A `SECURITY DEFINER` function that accepts caller-supplied values only prevents direct writes. The dry run confirmed that the function records whatever the caller passes (an "allow" against a "deny" decision, and an actor that does not exist). Therefore the function must:

1. Take **only** `decision_id` as input. It must read `decision`, `actor_id`, `matter_id`, `resource_id`, and `allowed` from `policy_decisions`, not from the caller.
2. Verify that the decision row was written by `policy_decision_record`, for example by recording a `written_by_function` marker that only the owner-level function sets. This is a consistency check, not authentication.
3. Derive the actor from a connection-bound identity that the runtime cannot choose freely. `session_user` is shared by all users of `bantay_runtime`, so per-actor identity must come from the signing and authorization path (see the authenticity architecture, section 4).
4. Lock the chain head (`FOR UPDATE`), compute the hash exactly as the Python ledger does (the dry-run hash is SQL-computed and **not** identical to the Python hash), and be covered by a cross-implementation test.
5. Never return or expose audit rows to the caller beyond the new sequence number.

**Limit that remains after all five:** a compromised runtime that can call `policy_decision_record` can still create decisions and then events. Preventing this requires that decisions themselves be authorized by the signing service, not by the runtime (see the authenticity architecture).

## 5. Dry-run results (scratch, PostgreSQL 16.15, NOT the repository migration)

Database `priv_dryrun`; roles `priv_owner` (NOLOGIN), `priv_migrator`, `priv_runtime`, `priv_verifier` (scratch names). Results file `privilege/proposed_matrix_results.tsv` (v1) and `..._v2.tsv`.

| ID | Role | Statement | Expected | Observed | Result |
|---|---|---|---|---|---|
| R01 | runtime | INSERT audit_events | denied | denied (permission) | PASS |
| R02 | runtime | UPDATE audit_events | denied | denied (permission) | PASS |
| R03 | runtime | DELETE audit_events | denied | denied (permission) | PASS |
| R04 | runtime | TRUNCATE audit_events | denied | denied (permission) | PASS |
| R05 | runtime | ALTER TABLE … DISABLE TRIGGER ALL | denied | denied (must be owner) | PASS |
| R06 | runtime | CREATE TRIGGER on audit_events | denied | denied (permission) | PASS |
| R07 | runtime | DROP TRIGGER | denied | denied (must be owner) | PASS |
| R08 | runtime | UPDATE audit_chain_head | denied | denied (permission) | PASS |
| R09 | runtime | CREATE TABLE in public | denied | denied (schema) | PASS |
| R10 | runtime | SET ROLE priv_owner | denied | denied | PASS |
| R11 | runtime | ALTER FUNCTION … OWNER | denied | denied (must be owner) | PASS |
| R12 | runtime | INSERT policy_decisions | denied | denied (permission) | PASS |
| R13 | runtime | SELECT audit_events | allowed | allowed | PASS |
| R14 | runtime | SET session_replication_role | denied | denied (superuser) | PASS |
| R15 | runtime | `audit_append_event('no-such-decision',…)` | **denied by function** | denied: `unknown decision` | PASS (*expectation corrected: the first run mislabeled this as "allowed"; the denial is the correct behavior*) |
| R16 | verifier | INSERT audit_events | denied | denied | PASS |
| R17 | verifier | EXECUTE append function | denied | denied | PASS |
| R18 | verifier | SELECT audit_chain_head | allowed | allowed | PASS |
| M01 | migrator | CREATE TABLE without SET ROLE (**v1: allowed**) | denied | **v1: allowed (FAIL); v2 after `NOINHERIT`: denied (schema)** | Finding, corrected |
| M02 | migrator | TRUNCATE audit_events | denied | v1: denied by trigger; v2: denied (permission) | PASS |
| M03 | migrator | `SET ROLE priv_owner; CREATE TABLE` | allowed (migration) | allowed | PASS |
| M04 | migrator | `SET ROLE priv_owner; DISABLE TRIGGER` | **residual** | **allowed** | Residual risk (section 7) |
| G01 | migrator | Disable trigger outside migration window (event guard) | denied | denied by guard | PASS |
| G02 | migrator | Disable trigger with `bantay.migration_window='open'` | allowed | allowed | PASS, **but shows the guard is self-declared** |
| G03 | runtime | Disable trigger with window open | denied | denied (must be owner) | PASS |
| G04 | migrator | CREATE TRIGGER outside window | denied | denied by guard (after widening the object match) | PASS. **Initially allowed because a trigger's object identity is `t2 on public.audit_events`, not `public.audit_events.t2`; corrected** |
| G05 | migrator | CREATE then DROP trigger inside window | allowed | allowed | PASS |
| S01 | superuser | UPDATE a real event with `session_replication_role = replica` | **residual** | **succeeded**; event 1 changed from `fn` to `superuser-bypass` | Residual risk (section 7) |

### Findings from the dry run

- **`NOINHERIT` is required.** PostgreSQL roles inherit by default. Without it the migration role silently gets owner rights for ordinary statements. Fixed in the proposal (`WITH INHERIT FALSE, SET TRUE`).
- **The event-trigger guard is an accident guard, not a control against a malicious migrator.** The migration window is a setting the migrator can set itself (G02). It prevents accidental and unreviewed DDL only.
- **Triggers do not stop a superuser.** S01 proves that replication-mode bypass works for superusers and changes real data without leaving a trace in the database.

## 6. Migration and rollback strategy (planning only)

Not to be executed without approval. Each step is a separate, reviewed migration with preflight and postflight checks, run in a transaction where PostgreSQL allows.

| Step | Action | Preflight | Postflight | Rollback |
|---|---|---|---|---|
| 0 | Capture inventory (section 1) and a logical backup of all tables | Backup verified by restore into a scratch database | Hash manifest of each table matches | Not needed |
| 1 | Create roles (NOLOGIN/LOGIN, NOINHERIT) | Role names unused | `pg_roles` attributes match | `DROP ROLE` after dependent grants are removed |
| 2 | Transfer ownership of schema, tables, sequences, functions to `bantay_owner` | Current owner is `bantay` | All objects owned by `bantay_owner`; row counts and chain verify unchanged | `ALTER … OWNER TO bantay` |
| 3 | Add `BEFORE TRUNCATE` statement triggers | Trigger name unused | `TRUNCATE` denied for owner and others | `DROP TRIGGER` |
| 4 | Create `SECURITY DEFINER` append and decision-record functions with fixed `search_path` | Function names unused; ledger hash cross-test passes | Function output equals Python ledger output on the same inputs | `DROP FUNCTION` |
| 5 | Apply the grant matrix (section 3); revoke runtime's direct write grants | Matrix test suite (section 7) passes on a copy | R01–R18 pass on the target | Re-grant previous privileges from the recorded snapshot |
| 6 | Create the event-trigger guard (superuser provisioning step) | Superuser approval recorded | Guard denies DDL outside window | `DROP EVENT TRIGGER` (superuser) |
| 7 | Switch the application connection to `bantay_runtime` | Application change reviewed and approved (**application code or configuration change**) | Application integration tests pass; runtime cannot write | Revert connection string |

**Rollback rules:** rollback must never delete audit history or evidence (IIRI-C07). Rollback restores privileges and ownership only. Each step records a custody event (who, when, which snapshot). Migrations are not edited after release; a fix is a new migration.

**Parity:** all steps must be tested on the CI PostgreSQL service major version (17) before any production-like use. Local PostgreSQL 16 results are not sufficient alone.

## 7. Threat model: compromised runtime credentials and database administrators

| Actor | Capability | Prevented by the design | Detected by | Residual |
|---|---|---|---|---|
| Compromised **runtime** credential (`bantay_runtime`) | Read; call append and decision-record functions with chosen arguments | Direct INSERT, UPDATE, DELETE, TRUNCATE, DDL, trigger changes, role switching, replication mode | Function-level checks (unknown decision); audit reconciliation against independent receipts | Can still record false decisions and events through the functions (dry run T4, T5). **Needs the signing and receipt design** |
| Compromised **application process** (has the runtime credential and the signing client) | As above, plus any request the application can send | As above | Independent receipt log (see evidence-completeness document) | Attacker's own calls that look legitimate are recorded as such. Fabricated events without a receipt are detected |
| Compromised **migration** credential (`bantay_migrator`) | `SET ROLE bantay_owner`: any DDL, disable triggers, drop triggers, rewrite tables | `NOINHERIT` prevents accidental owner rights; TRUNCATE trigger applies | DDL guard (self-declared window: weak); external DDL logging (not designed in detail) | **Strong residual.** Migrator must be isolated: separate credential store, approval per use, logged use. Still a single point of compromise |
| **Database owner** (`bantay_owner` if used directly, or `bantay` in current CI) | Everything the owner can do | Only if the owner is not used by services | Chain verification after the next checkpoint | Current CI `bantay` is owner. Until split, owner can rewrite history |
| **Superuser / DBA** (`postgres`) | Replication mode bypasses triggers; can read and change all data; can drop event triggers | Nothing inside the database | External checkpoints and receipts (S01 shows undetected changes until reconciled) | **Irreducible inside the database.** Requires external custody (checkpoints, receipts, signer outside the DB) and break-glass controls |
| Insider with host or backup access | Replace database files or restore an older backup | Nothing in this model | Head regression against the newest external checkpoint | Requires restore reconciliation (IIRI-C09). Not tested |

**Conclusion:** database privilege separation is necessary and worth implementing. It does not, on its own, prevent forged events, does not stop a superuser, and must be combined with an external signer, independent receipts, and external checkpoints.

## 8. PostgreSQL integration test plan (to be executed only after approval)

Each test records command, PostgreSQL version, role, expected result, observed result, and exit code. Tests run on PostgreSQL 17 (CI service image) and PostgreSQL 16 (local). Positive, negative, abuse, collusion, and recovery tests are included, as required by specification §7.6.

| ID | Type | Test | Expected |
|---|---|---|---|
| P01 | positive | Runtime executes the append function with a valid decision and gets one event and a contiguous sequence | 1 event, sequence = previous + 1, chain verifies |
| P02 | positive | Runtime reads audit history | Succeeds |
| P03 | positive | Migrator runs the migration via `SET ROLE bantay_owner` | Succeeds |
| N01–N18 | negative | The R01–R18 matrix (section 5) on the target database | All denied as listed |
| N19 | negative | Migrator without `SET ROLE` cannot create or alter objects (regression for NOINHERIT) | Denied |
| N20 | negative | Runtime calls the append function with an unknown decision | Denied |
| N21 | negative | Runtime calls the append function with a decision it did not create (decision written by another path) | Denied |
| A01 | abuse | Runtime tries to alter the function body or `search_path` to hijack resolution | Denied |
| A02 | abuse | Caller-supplied actor and decision values are ignored in favor of the decision row (requires the design change in section 4) | Recorded values equal the decision row |
| A03 | abuse | Runtime attempts a privilege escalation via a `SECURITY DEFINER` function that calls `EXECUTE` with caller input | Denied / no dynamic SQL |
| C01 | collusion | Migrator and runtime credentials used together to disable a trigger, insert, and re-enable | Each step needs the migration window and is logged; detected by the guard log or external record |
| C02 | collusion | Migrator writes events directly (not via the append function) | Denied for runtime; migrator without SET ROLE denied; with SET ROLE allowed and must be detected by reconciliation |
| R01 | recovery | Restore the backup into a scratch database and verify chain, checkpoint, and receipt reconciliation | Matches the last checkpoint |
| R02 | recovery | Rollback of step 5 (grants) restores prior privileges exactly | Snapshot equals pre-change state |
| R03 | recovery | Rollback never deletes an audit row | Row count unchanged |
| X01 | parity | The full suite on PostgreSQL 17 (CI image) | Pass |
| X02 | parity | Role attributes on the CI image (`rolsuper` for the role used by CI) | Recorded; expected `false` after change, `true` before (unverified) |

**Approval needed before any of this runs against more than a scratch database:** a change to the CI workflow (role used by CI) and the application connection string.

## 9. Status

- Current inventory: **verified** (read-only, candidate database, PostgreSQL 16).
- Proposed model and matrix: **proposed**.
- Dry-run of the matrix on a scratch database: **tested (scratch)**. Three defects in the first proposal were found and corrected: `NOINHERIT`, trigger object identity in the guard, and the expectation label for R15.
- Implementation: **not implemented, not authorized.**
- Independent review: **none.** Human approval: **none.** Merged: **no.**
