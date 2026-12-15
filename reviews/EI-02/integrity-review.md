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
