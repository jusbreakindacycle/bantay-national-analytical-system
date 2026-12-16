# EI-02 Adversarial Verification Review

**Status:** Pending — independent first-pass review not yet performed.  
**Target SHA:** `dc7efa38361e076c4129d23672514da070d946408cf38889afa4839b9e43c6f2`

## Reviewer record
- Provider/product/model/version: Pending selection and recording.
- Review date and configuration: Pending.
- Tools and source scope: Pending.
- Reviewer must not be the implementation agent or adjudicator for this case.

## Mandate
Assume implementation claims are incomplete. Attempt to falsify them through independent code inspection, test design and controlled synthetic experiments. Look for bypasses, untested trust assumptions, race conditions, replay, transaction edge cases, privileged administrator attacks and overclaiming.

## Required adversarial questions
- What is the shortest path to an unauthorized allow?
- Can an audit event be changed without detection?
- Can an attacker create two plausible histories or roll back the chain?
- Can the application continue if the audit system is unavailable?
- Can privileged administrators disable controls or erase evidence of doing so?
- What does the system fail to detect?
- Which tests are circular, self-confirming or too close to implementation details?

## Test safety
Destructive tests only in disposable synthetic databases/snapshots. No production, shared or real-data environment. Do not perform denial-of-service, destructive host operations or credential attacks against external infrastructure.

## Findings
No findings entered. This is a pending template, not a passed review.

## Addendum: AI-assisted adversarial demonstration (single-model, not independent)

**Label: adversarial database testing (scripted, synthetic data). Not penetration testing. Not an independent adversarial review.**

- Threat scenarios covered: direct modification, deletion, truncation, trigger disabling or dropping, forged appends, sequence manipulation, hash modification, chain-head manipulation, reordering and replacement with and without rehash, privileged bypass, and concurrent appends.
- Attacker privileges modeled: owner (table owner), application role (least privilege, hypothetical), superuser (stand-in for host administrator).
- Expected result for each scenario and observed result are in the integrity-review addendum (table A1 to G1). Expected and observed matched for all rows except where noted as undetected.
- **Undetected (not blocked, not detected) under this model:** B5, D1, D2, F2, F4. Mitigation needed: an external checkpoint of the chain head, plus removal of forge-capable privileges.
- Mitigations observed to work: trigger on UPDATE and DELETE (for non-superuser roles), privilege denial for the app role, UNIQUE(sequence), recomputation for internal inconsistency.
- Remaining attacks not tested: WAL or backup substitution, DDL event triggers, `policy_decisions` tampering, host-level file access, network attacks, API input fuzzing, and authentication bypass.
- Reproducibility: scripts are in scratchpad (`exp2_migrated.py`, `dba_experiments.py`). They are not committed to the repository and have not been independently re-run.

## Addendum 2: scope of adversarial work (2026-12-16; single-model, not independent)

**Label: adversarial database testing and application-boundary testing on synthetic data. Not penetration testing. Not an independent adversarial review.**

- Added since Addendum 1: production-path abuse tests (rollback, FK, duplicate, concurrency) on PostgreSQL; function-boundary abuse by the least-privilege role; signature-scenario experiment (`reviews/EI-02/evidence/authenticity_experiment.py`).
- Attacks that succeed under the modeled capabilities, recorded as undetected or unprevented: whole-chain rebuild by a privileged role (B5, F2, F4); forged events by owner or application role (D1, D2); allow recorded against a denied decision through the function (T4); unknown actor recorded through the function (T5).
- Not attempted: network attacks, API input fuzzing, authentication bypass, backup substitution, WAL tampering, host file access. These remain untested and are not claimed.
