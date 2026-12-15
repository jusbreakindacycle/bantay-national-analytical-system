# EI-02 Application Security Review

**Status:** Pending — independent first-pass review not yet performed.  
**Target SHA:** `dc7efa38361e076c4129d23672514da070d946408cf38889afa4839b9e43c6f2`

## Reviewer record
- Provider/product/model/version: Pending selection and recording.
- Review date and configuration: Pending.
- Tools and source scope: Pending.
- Reviewer must not be the implementation agent or adjudicator for this case.

## Mandate
Threat-model authentication assumptions, actor identity, authorization enforcement, deny-by-default behavior, privilege escalation, request tampering, cross-matter/resource isolation, API exposure, secret handling, failure behavior and abuse paths.

## Required scenarios
- Caller forges or changes actor headers and request fields.
- Caller attempts to supply role, permission, action or scope.
- Actor is inactive, unassigned, expired or outside matter scope.
- Missing/invalid purpose or legal-basis reference.
- Policy service or audit persistence fails.
- Replay, duplicate request and concurrent authorization changes.
- Direct API invocation bypasses frontend assumptions.
- Synthetic-only safeguards are misconfigured.

## Findings
No findings entered. This is a pending template, not a passed review.

## Required output
Record confirmed defects separately from plausible risks and untested hypotheses. Include exact request/test, expected and observed result, severity, confidence and remediation.

## Addendum: security observations (single-model, not independent)

**Label: single-model evidence. Not an independent finding. Not a penetration test.**

- The database protections in the migration (BEFORE UPDATE OR DELETE triggers) block ordinary application-level UPDATE and DELETE. Verified on PostgreSQL 16.15 through the real app path.
- A least-privilege application role (`bantay_app`, hypothetical, created in the sandbox only) is denied UPDATE, DELETE, TRUNCATE and DISABLE TRIGGER (permission denied).
- The table owner can disable or drop triggers, truncate tables and run `session_replication_role = replica` is denied for owners but allowed for superusers. A superuser can bypass the triggers.
- **Limitation:** the least-privilege role can still forge appends and rewrite the chain head (see the DBA addendum). Privilege separation alone does not protect integrity.
- **Not tested:** DDL event triggers, WAL and backup tampering, logging, host access, network attacks, SQL injection in the API, and authentication. These are not claimed as tested.
- **Unresolved:** whether the production deployment uses an owner role for the application. No production deployment exists.
