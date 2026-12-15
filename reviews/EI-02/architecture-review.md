# EI-02 Architecture Review

**Status:** Pending — independent first-pass review not yet performed.  
**Target SHA:** `dc7efa38361e076c4129d23672514da070d946408cf38889afa4839b9e43c6f2`

## Reviewer record
- Provider/product/model/version: Pending selection and recording.
- Review date and configuration: Pending.
- Tools and source scope: Pending.
- Reviewer must not be the implementation agent or adjudicator for this case.

## Mandate
Assess requirement traceability, domain boundaries, deterministic authorization placement, separation of duties, transaction boundaries, failure modes, migration compatibility, maintainability and whether implementation claims exceed the synthetic scope.

## Required questions
1. Does authorization occur at the trusted service boundary for every protected operation?
2. Can caller-controlled input influence actor identity, role, action or permission?
3. Are decision and audit writes atomic, including error paths?
4. Are identity administration, policy administration, audit custody and key custody sufficiently separated for the declared scope?
5. What assumptions are not enforced by code?
6. What architecture weaknesses remain if the database owner or host is compromised?

## Findings
No findings entered. This is a pending template, not a passed review.

## Required output
Record findings using the schema in `governance/independent-review-protocol.md`, with exact code references, reproduction/evidence, severity, confidence and remediation.

## Addendum: architecture observations (single-model, not independent)

**Label: single-model evidence. Not an independent finding.**

1. **Atomicity design.** `authorize_and_record` adds the policy decision and the audit event in one transaction and rolls both back if the audit write fails (fail-closed). Verified in code at `backend/src/bantay/authorization/service.py`.
2. **Ordering defect (verified on PostgreSQL).** The production session factory uses `autoflush=False`. The decision is not flushed before the audit event is inserted, so PostgreSQL raises a foreign-key violation (`audit_events_policy_decision_id_fkey`). The error is wrapped as `AuditPersistenceError`. Real call `POST /api/v1/synthetic/records/access` returned HTTP 503 with 0 decisions and 0 events. The system fails closed, but the feature does not work on PostgreSQL with the production factory.
3. **Why CI did not catch it.** The PostgreSQL test uses a `Session` with default autoflush, and the SQLite API tests do not exercise the foreign key. The gap is in the test harness, not only in the service code.
4. **Candidate fix (scratch only).** Insert `session.flush()` after `session.add(decision)`. Verified: patched API on PostgreSQL returned HTTP 200 with 1 decision and 1 event; SQLite suite 37 passed, 1 skipped. **Not verified:** the PostgreSQL pytest suite on the patched copy has not been run.
5. **Scope.** The architecture is a synthetic-only demonstrator with a single database. It has no external anchor and no separation between migration and runtime privileges in the repository.

**Unresolved:** whether the FK fix belongs in EI-02 or in a follow-up, and whether an independent architecture reviewer agrees with items 2 to 4.

## Addendum 2: test-coverage gap and candidate validation (2026-12-16; single-model, not independent)

**Label: single-model evidence.**

- **Why CI missed the defect.** The existing PostgreSQL test (`test_postgres_append_only.py`) creates its own `Session(engine)`, which has autoflush enabled. The production session factory (`build_session_factory`) uses `autoflush=False`. The test therefore never runs the production path. The SQLite tests do not enforce the foreign key. The architecture gap is that no test runs the service through the production factory on PostgreSQL.
- **Candidate fix.** One `session.flush()` in `authorize_and_record`. All production-path checks pass on PostgreSQL 16.15 (`reviews/EI-02/integrity-review.md`, Addendum 2). The fix is not committed.
- **Design observation.** The service writes the decision and the audit event in one transaction, and rolls back both on audit failure. This is the correct atomicity design and is confirmed by the injected-failure tests.
- **Unresolved.** Whether an independent architecture reviewer agrees. None exists.
