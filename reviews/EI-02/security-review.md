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

## Addendum 2: application-role boundary and function-boundary test (2026-12-16; single-model, not independent)

**Label: single-model evidence. Disposable PostgreSQL 16.15, synthetic data only. Not a penetration test.**

### Finding: the shipped application connects as the table owner

- CI (`ci.yml`, backend job) sets `DATABASE_URL` to the role `bantay`. That role owns all seven tables and holds SELECT, INSERT, UPDATE, DELETE, TRUNCATE and TRIGGER on `audit_events`, `audit_chain_head` and `policy_decisions`.
- Consequence: the append-only triggers are the only barrier, and an owner can disable them. The application's own credential can therefore rewrite audit history. The "least-privilege" role in earlier experiments does not describe the shipped configuration.
- Recommendation (not implemented): a separate migration role (owner) and a runtime role with no DDL, no TRUNCATE, no UPDATE or DELETE on audit tables, and no trigger rights. This does not stop forged appends (see below), so it is a necessary but insufficient step.

### Function-boundary test

Setup (`reviews/EI-02/evidence/fn_boundary_setup.sql`): the least-privilege role `bantay_app` was given SELECT only on the three tables, and EXECUTE on a `SECURITY DEFINER` function `append_event_test` owned by the table owner. The function checks that the decision exists, takes the chain-head lock, computes a hash, inserts an event, and updates the head. A DENY decision was inserted as the owner, as the service would.

Results, transcribed from the run output (single-model):

| Test | Statement as `bantay_app` | Result |
|---|---|---|
| T1 | Direct `INSERT` into `audit_events` | Denied: `permission denied for table audit_events` |
| T2 | Direct `UPDATE` of `audit_chain_head` | Denied: `permission denied for table audit_chain_head` |
| T3 | Function with unknown decision ID | Denied by the function: `unknown decision` |
| T4 | Function records `allow` for the DENY decision | **Succeeded** (sequence 1). Resulting row: `allow`, actor `synthetic-analyst-001`, against a decision recorded as deny |
| T5 | Function with an actor that does not exist | **Succeeded** (sequence 2). Resulting row: actor `attacker-claims-anything` |

Conclusion: the function removes direct writes, but it trusts caller content. It does not derive the decision or actor from the decision row, and it does not authenticate the caller. A compromised application can still record false events through it. Provenance therefore needs a component the application cannot invoke at will (see `reviews/EI-02/external-anchoring-proposal.md`, section 4.3).

Limits: the function's hash is computed in SQL and is not identical to the Python ledger's hash. The test shows the privilege boundary, not a chain that the Python verifier accepts.
