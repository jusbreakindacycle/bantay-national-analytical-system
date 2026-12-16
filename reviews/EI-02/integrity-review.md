# EI-02 Database, Audit and Evidence-Integrity Review

**Status:** Pending — independent first-pass review not yet performed.  
**Target SHA:** `dc7efa38361e076c4129d23672514da070d946408cf38889afa4839b9e43c6f2`

## Reviewer record
- Provider/product/model/version: Pending selection and recording.
- Review date and configuration: Pending.
- Tools and source scope: Pending.
- Reviewer must not be the implementation agent or adjudicator for this case.

## Mandate
Examine schema constraints, migrations, transaction atomicity, append-only triggers, audit sequence, event canonicalization, hash computation, chain verification, backup/restore, key management assumptions, administrative separation and custody limitations.

## Required DBA test matrix
For each case, record actor privilege, preconditions, exact SQL/operation, expected control, observed result, logs/alerts, recovery, evidence and residual risk:
- UPDATE an existing event.
- DELETE an event.
- Reorder or alter sequence metadata.
- Replace event content or substitute a different event.
- Alter prior-hash, event-hash or chain-head metadata.
- Disable, drop or replace append-only triggers.
- Write directly outside the application service.
- Escalate role, ownership or privileges.
- Restore an older backup or substitute a forked database.
- Tamper with host, replica, logs or external key custody where the synthetic environment can safely model it.

## Required privilege distinctions
Test ordinary application role separately from database owner and PostgreSQL superuser. Host administrator, cloud control-plane administrator and cryptographic key custodian are distinct threat actors and may require design analysis rather than unsafe live simulation.

## Findings
No findings entered. This is a pending template, not a passed review.

## Required conclusion
State exactly which classes of modification are prevented, detected, recoverable or outside the tested trust boundary. Do not use the phrase “tamper-proof” unless the claim is narrowly defined and independently substantiated.

## Addendum: DBA integrity experiments on migrated PostgreSQL 16 (single-model, not independent)

**Label: single-model evidence. Synthetic data only. Sandbox PostgreSQL 16.15. No production data. Not a penetration test.**

Method: fresh Alembic-migrated database; synthetic seed; 28 scenarios run through the real application code (patched candidate, `ei02_fix`). `verify_pass` is the application's `verify_audit_chain`. "Undetected" means verification passed after the change.

| ID | Role | Action | Write succeeded | Verify result | Note |
|---|---|---|---|---|---|
| A1 | owner | UPDATE event seq 3 | No (trigger) | Pass | Blocked |
| A2 | app (least privilege) | UPDATE | No (permission denied) | Pass | Blocked |
| A3 | superuser | UPDATE with trigger active | No (trigger) | Pass | Blocked |
| A4 | superuser | UPDATE after DISABLE TRIGGER | Yes | **Fail** (seq 3 payload/hash mismatch) | Detected |
| B1 | owner | DELETE | No (trigger) | Pass | Blocked |
| B2 | app | DELETE | No (permission denied) | Pass | Blocked |
| B3 | app | TRUNCATE | No (permission denied) | Pass | Blocked |
| B4 | owner | TRUNCATE | Yes | **Fail** (head mismatch) | Detected |
| B5 | superuser | TRUNCATE + head reset to genesis | Yes | **Pass** | **Undetected** |
| C1 | app | DISABLE TRIGGER | No (permission denied) | Pass | Blocked |
| C2 | owner | DISABLE TRIGGER | Yes | Pass (not yet changed) | Owner can disable |
| C3 | owner | UPDATE after disable | Yes | **Fail** | Detected |
| C4 | owner | DROP TRIGGER | Yes | n/a | Owner can drop |
| C5 | owner | session_replication_role = replica | No (requires superuser) | Pass | Blocked |
| C6 | superuser | session_replication_role = replica, then change | Yes | **Fail** | Detected by recomputation only |
| D1 | owner | Fabricated INSERT plus correct head update | Yes | **Pass** | **Undetected** |
| D2 | app | Same forgery | Yes | **Pass** | **Undetected**: least privilege does not stop forgery |
| D3 | owner | INSERT copy with sequence 99 | Yes | **Fail** | Detected |
| D4 | owner | Duplicate sequence 1 with new event_id | No (UNIQUE(sequence)) | n/a | Blocked. Note: the verify result in this row is cumulative from D3 |
| E1 | owner | UPDATE event_hash with trigger | No (trigger) | Pass | Blocked |
| E2 | superuser | UPDATE event_hash, trigger disabled | Yes | **Fail** | Detected |
| E3 | app | UPDATE chain head hash | Yes | **Fail** (head mismatch) | Detected |
| E4 | app | UPDATE chain head sequence | Yes | **Fail** | Detected |
| F1 | superuser | Swap sequences 2 and 3, no rehash | Yes | **Fail** | Detected |
| F2 | superuser | Swap, then recompute all hashes and head | Yes | **Pass** | **Undetected** |
| F3 | superuser | Replace event 4 contents, no rehash | Yes | **Fail** | Detected |
| F4 | superuser | Replace and rebuild chain and head | Yes | **Pass** | **Undetected** |
| G1 | concurrency (application path, 4 threads × 10 appends + 5 seed) | Concurrent appends | — | Chain verifies | 45 events, expected 45, gap-free, 0 errors. Patched copy only |

**Findings (single-model):**
1. Undetected changes are all done by a role that can rewrite the whole chain (superuser, or a forger with INSERT and head UPDATE privileges). Internal verification cannot detect a consistent rewrite. An external checkpoint is required for that class.
2. Least privilege reduces ordinary attack paths (A2, B2, B3, C1) but does not stop forged appends (D2).
3. Concurrency: no gaps or duplicates were observed in one run. One run is not proof of concurrency safety.

**Not tested:** backup and restore substitution, WAL, logging, DDL event triggers, `policy_decisions` tampering beyond its trigger definition, and an independent reproduction.

## Addendum 2: candidate fix validation and audit-authenticity findings (2026-12-16; single-model, not independent)

**Label: single-model evidence. Disposable PostgreSQL 16.15 (CI uses PostgreSQL 17; see limits). Synthetic data only. The candidate fix is not committed to the EI-02 branch.**

### 2a. Commands (run on the scratch copies)

Environment: Python 3.13.18, SQLAlchemy 2.0.59, Alembic 1.20.1, psycopg 3.3.10, FastAPI 0.168.1, pytest 9.2.0. Each database was migrated with `alembic upgrade head` and seeded with `python -m bantay.synthetic.seed` under `BANTAY_ENV=synthetic`. Evidence logs are in `reviews/EI-02/evidence/`.

| Check | Unpatched EI-02 (`dc7efa3`) | Patched candidate (`dc7efa3` + one `session.flush()`) |
|---|---|---|
| Full pytest, PostgreSQL URL set (38 original tests) | 38 passed, 0 failed | 38 passed, 0 failed |
| Candidate production-path tests (7 new, PostgreSQL only) | 3 passed, **4 failed** | **7 passed** |
| Full pytest including the new tests (45) | not run as a single pass; the 4 failures above are the same defect | 45 passed |
| SQLite only (no `DATABASE_URL`) | 37 passed, 1 skipped | 37 passed, 8 skipped (the 7 new tests and 1 original are PostgreSQL-only) |
| Ruff format, ruff lint, strict mypy on `src` | not run on this tree | Passed (format: 15 files; lint: all checks; mypy: 13 source files) |
| Coverage | not run | 94% total; `service.py` 100% |
| Migration round trip (upgrade, downgrade base, upgrade) | not run | Passed (all three steps ran; the exit status was masked by a pipe, but the logged output confirms each step) |
| `pip-audit` | not run | No known vulnerabilities in the dependencies it could check. The project itself was skipped ("not found on PyPI"), so the audit is partial |

The four unpatched failures are all `AuditPersistenceError` raised from HTTP 503 (`Authorization audit is unavailable; the operation was not performed.`). The three that pass on the unpatched tree are the rollback-after-flush test, the foreign-key enforcement test, and the rollback-on-injected-failure test. These are expected: the unpatched code fails closed.

### 2b. What the new tests verify (CI-equivalent production session factory, `autoflush=False`)

| Requirement | Test | Result (patched) |
|---|---|---|
| Exactly one decision and one audit event per allowed API call | `test_api_allowed_creates_exactly_one_decision_and_one_event` | Pass |
| Exactly one decision and one audit event per denied API call | `test_api_denied_records_one_decision_and_one_event_and_no_record_content` | Pass. Denied response contains no record content |
| Failed audit insertion rolls back the decision | `test_audit_insert_failure_rolls_back_decision` (injected failure, HTTP 503) | Pass. Row counts unchanged |
| Failure after the event row is flushed rolls back flushed rows | `test_audit_failure_after_flush_rolls_back_flushed_rows` | Pass. Row counts unchanged |
| Failed authorization does not release protected records | the same denied test, plus the 503 test | Pass |
| No duplicate audit events under repeated calls | `test_repeated_api_calls_produce_no_duplicate_events` (5 calls) | Pass: 5 decisions, 5 events, no decision with more than one event |
| Foreign keys remain enforced on PostgreSQL | `test_foreign_key_still_enforced_on_postgresql` (event with unknown decision) | Pass: `IntegrityError` |
| Concurrent authorization | `test_chain_verifies_after_api_and_concurrent_writes` (4 threads × 10 calls) | Pass: 40 decisions, 40 events, no errors, sequences contiguous, chain verifies |
| SQLite and PostgreSQL are not treated as equivalent | Separate runs above. The SQLite suite passes on both trees and does not exercise the defect | Recorded as separate results |

### 2c. Candidate fix

- Change: `session.flush()` inserted after `session.add(decision)` in `authorize_and_record` (`backend/src/bantay/authorization/service.py`). The diff is in `reviews/EI-02/evidence/candidate_fix.diff`.
- Verified: all production-path tests above pass on PostgreSQL 16.15. The full suite passes.
- **Not verified:** CI on PostgreSQL 17 (the CI service version); a real PostgreSQL pytest run through the GitHub Actions workflow; any independent review.
- **Not committed.** Owner decision 1 (option A) authorized validation only.

### 2d. Audit authenticity findings (separate security property)

- **Integrity and authenticity are different.** The hash chain shows that history changed, and only if the change was not rebuilt. It does not show who created an event. A database owner or a least-privilege application role can insert an event with a valid chain (experiments D1 and D2).
- **The shipped configuration runs the application as the table owner.** The CI `DATABASE_URL` uses the `bantay` role, which owns the audit tables and holds SELECT, INSERT, UPDATE, DELETE, TRUNCATE and TRIGGER on them. The only barrier to rewriting history is the trigger, and an owner can disable it (experiment C2). In the shipped configuration, the application's own credential can rewrite audit history. This is a more serious finding than the previous "least-privilege" framing suggested.
- **Signatures are not implemented.** The events carry no signature. Authenticity cannot be established by the current design.
- **Signature mechanics (single-model, synthetic).** `reviews/EI-02/evidence/authenticity_experiment.py`, results in `authenticity.json`:
  - Unsigned fabricated event with a valid chain: rejected.
  - Fabricated event signed by an attacker's own key: rejected.
  - Key readable by the application process: fabricated events accepted. **Key custody location decides the outcome.**
  - Tampered content with recomputed hash and kept signature: rejected.
  - Replay of a genuine signature at another position: rejected.
  - Compromised signer signing a false decision: accepted. Signatures prove key use, not correctness.
- Database-side validation: a trigger on INSERT can check conditions but cannot hold a secret safely, because the owner can drop or disable it. A `SECURITY DEFINER` append function narrows the write path but does not establish provenance (see the security review addendum).
- Design response: `reviews/EI-02/external-anchoring-proposal.md`. It is a proposal. Nothing is implemented.

### 2e. Limits of this addendum

- PostgreSQL 16.15 was used; CI uses PostgreSQL 17. Behavior difference was not tested.
- The authenticity experiment is a model in one Python process, not a deployed key-custody system.
- Single-model work. No independent reproduction.

## Addendum 3 (2026-12-16): corrections to earlier counts

- Pristine `dc7efa3`: 38 collected; without a PostgreSQL URL, 37 passed and 1 skipped (the PostgreSQL test).
- Candidate + scratch: 45 collected; without a PostgreSQL URL, 37 passed and 8 skipped (the same 1 plus 7 scratch PostgreSQL tests).
- With a PostgreSQL 16.15 URL: pristine 38 passed; candidate 38 passed (CI replica) and 45 passed with scratch (full run).
- Scratch production-path tests: pristine 3 passed, 4 failed (HTTP 503, `AuditPersistenceError`); candidate 7 passed.
- A foreign-key scratch test was initially data-dependent (it copied an existing event). It was rewritten to be self-contained. Source of the candidate was not changed.
- Details, commands, and exit codes: `reviews/EI-02/reconciliation-v1.3.md`.
