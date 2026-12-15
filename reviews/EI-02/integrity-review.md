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
