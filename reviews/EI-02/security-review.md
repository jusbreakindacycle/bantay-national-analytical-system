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
