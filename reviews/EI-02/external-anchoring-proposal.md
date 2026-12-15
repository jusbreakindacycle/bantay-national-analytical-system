# External Audit Anchoring: Design Proposal (EI-02 follow-up)

Status: **Proposed. Not implemented. Not authorized for deployment.**
Scope: synthetic-only EI-02 audit ledger. No external service, credential, deployment, or recurring cost is authorized by this document (owner decision 3, option A: design only).

Evidence basis: experiments on a disposable PostgreSQL 16.15 database with synthetic data (`reviews/EI-02/integrity-review.md`, `reviews/EI-02/evidence/`). Single-model work, not independently reviewed.

## 1. Problem statement, in plain terms

The audit log is a chain: each record stores a fingerprint (hash) of the record before it. If someone edits a record and does not rebuild the rest of the chain, the application detects it. If someone rebuilds the whole chain, the application does not detect it, because it only checks the chain against itself.

An external anchor is a copy of the latest chain fingerprint, stored where the database administrator cannot change it. Comparing the live chain against the anchor catches a full rebuild, because the rebuilt chain no longer matches the anchored fingerprint.

## 2. Two properties that must be kept separate

| Property | Question it answers | What provides it | What does not |
|---|---|---|---|
| **Integrity** | Has the recorded history changed since it was written? | Hash chain plus an external anchor of the head | Hash chaining alone (defeated by a full rebuild). Database triggers alone (disabled by an owner or superuser) |
| **Authenticity** | Did a component holding a trusted key create this record? | A signature by a key that the application and the database administrator cannot read | Hashes alone (anyone with database write access can compute them). An unsigned event |

Neither property alone implies the other. A signed event can be signed for a false decision (scenario A6 in `reviews/EI-02/evidence/authenticity.json`). An anchored chain can contain fabricated events if the fabrication happened before the anchor was taken.

## 3. Threat assumptions

| Actor | Capability assumed | In scope? | Expected protection |
|---|---|---|---|
| A. Application process | Full use of the application's database login | Yes | Must not be able to write events directly. Must not hold signing keys |
| B. Database owner (the migration role; in EI-02 CI, the same role as the application) | Insert, update, delete, truncate, disable triggers | Yes | Must not be able to rewrite history without detection after the next anchor |
| C. Superuser or host administrator | Everything in B, plus bypassing triggers and reading files on disk | Yes (hostile-administrator case) | Detection after the next anchor. Cannot prevent the rewrite itself |
| D. Backup restore operator | Replace the database with an older copy | Yes | Detection by comparing the restored head against the newest anchor |
| E. Anchor storage operator | Read and possibly delete anchor records | Yes | Signatures and independent copies limit this, but collusion is not prevented |
| F. Signing key holder | Sign anything | Yes | Detection requires key rotation and a revocation record. Authenticity of false content is not prevented |

Out of scope for this proposal: network attacks on the anchor service, physical theft of hardware, and compromised operating-system kernels.

## 4. Architecture

### 4.1 Checkpoint creation

- A checkpoint records: checkpoint sequence number, the last event sequence covered, the chain head hash, the previous checkpoint hash, a UTC timestamp, and the policy version.
- Trigger: every N events or every T minutes, whichever is first. N and T are owner decisions (recommended starting values: N = 100, T = 15 minutes; these are proposals, not tested values).
- A checkpoint is created by a **separate signer component**, not by the application process. The signer reads the head through a read-only connection.

### 4.2 Independent storage

- Checkpoints are written to storage the database administrator cannot modify. Options under consideration: object storage with write-once retention, or a second independent database under a different administrator.
- Each checkpoint is written at least twice to two separate administrative domains.
- Storage choice requires owner approval because it introduces a service and possibly cost (section 9).

### 4.3 Signing and key management

- Algorithm: Ed25519 (a standard digital-signature scheme). The `cryptography` Python library supports it. Key generation has not been performed for any deployment.
- Key custody: the private key lives in a key-management service or hardware security module (HSM) that the application and database credentials cannot read. The signer requests signing operations; it never exports the key.
- Keys are generated under dual control (two named people), and the public key is published with a key identifier.
- Rotation: scheduled rotation plus emergency revocation. A revoked key's signatures remain valid only for checkpoints created before the revocation time, recorded in a signed revocation record.
- Owner decision required: which key-management provider to use, and whether the owner holds the root of trust.

### 4.4 Independent verification

- A verifier, separate from the application and the signer, reads the events table and the stored checkpoints. It recomputes the chain, checks each checkpoint's signature with the published public key, and compares the head to each checkpoint.
- The verifier reports: all checkpoints valid; chain consistent up to the last checkpoint; events after the last checkpoint not yet anchored.
- The verifier has read-only access.

### 4.5 Schedules

| Job | Frequency | Owner |
|---|---|---|
| Checkpoint creation | Every N events or T minutes | Signer |
| Independent verification | Hourly and after any restore | Verifier |
| Key-rotation check | Monthly | Owner |
| Anchor-store integrity check | Daily | Verifier |
| Restore drill (synthetic) | Quarterly | Engineering |

### 4.6 Tamper alerts

Alerts are raised for:
- Chain verification failure.
- Checkpoint signature failure.
- Head regression (head sequence lower than the last anchored sequence).
- Missing checkpoints beyond the schedule.
- Any direct write to the events table outside the application path (detected with database logging; not yet designed in detail).
- Any change to trigger definitions or privileges (detected with DDL audit; not yet designed).

Alerts go to the owner. Delivery channel requires owner approval.

## 5. Failure handling

| Failure | Behavior | Rationale |
|---|---|---|
| Anchor store unavailable | Keep writing decisions to the database. Queue checkpoints. Raise an alert. Do not silently skip | Availability of the decision path is separate from anchoring. Owner must choose: fail closed (refuse authorizations) or fail open with alert. **Recommended: fail closed for authorizations**, because the EI-02 slice already fails closed on audit failure |
| Signer unavailable | Same as above. Checkpoints are queued in the database, not dropped | Prevents a gap in anchored history |
| Key compromise suspected | Revoke key; re-anchor from the last verified checkpoint under dual control; record the revocation | Limits the window |
| Verification failure | Freeze new authorizations pending owner review | Prevents new events on a suspect chain |

## 6. Recovery

1. Restore the database from backup.
2. Compare the restored head with the newest anchored checkpoint.
3. If the restored head is older: the restore rolled back history. Events after the restore point are lost from the database but may exist in anchored checkpoints. Report the gap.
4. If the restored head matches or is newer and the chain verifies: the restore is consistent with the anchor.
5. Re-anchor only after a human (owner) signs the recovery record.

Recovery drills use synthetic data only.

## 7. What this design does not prevent

- **The pre-anchor window.** Events written after the last checkpoint can be rewritten by an administrator until the next checkpoint. The window length equals N events or T minutes. This is a real limit and must be stated in every document that describes this system.
- **A compromised signer.** A signer that signs false content produces valid signatures (scenario A6). Mitigation is a signer that checks decisions against the authorization service's own inputs, and review of the signer itself.
- **Collusion** between the anchor-store operator and an administrator.
- **Denial of service** against anchoring. Detected, not prevented.
- **Authenticity of the application's request.** The signer proves a key was used. It does not prove a human made the request.

## 8. Experiments supporting the design (single-model, synthetic)

| Result | Source |
|---|---|
| A full rebuild of the chain by a superuser passes internal verification (undetected) | `reviews/EI-02/integrity-review.md` rows B5, F2, F4 |
| A fabricated event with a correct chain by the database owner or application role passes internal verification (undetected) | rows D1, D2 |
| A signature requirement rejects an unsigned fabricated event, and rejects a signature by an unknown key | `reviews/EI-02/evidence/authenticity.json` A1, A2 |
| A key readable by the application process allows a valid fabricated signature | A3. This is why key custody location is the central control |
| Content tampering with a re-computed hash is rejected when the original signature is kept | A4 |
| Replaying a genuine signature at another position is rejected | A5 |
| A compromised signer's false decision is accepted | A6. Stated limit |
| A least-privilege role cannot insert or update directly, but a `SECURITY DEFINER` append function accepts an "allow" for a denied decision and an unknown actor | `reviews/EI-02/security-review.md` (function-boundary addendum) |

The function-boundary result shows that a database-side function narrows the write path but does not establish provenance. The caller's identity and content must come from a component the application cannot invoke at will, which is the signer.

## 9. Operational costs and dependencies (unverified)

Every item below requires owner approval before any use. No prices were checked in this session.

| Dependency | Purpose | Cost | Approval needed |
|---|---|---|---|
| Key-management service or HSM | Key custody and signing | Not verified; typically recurring | Yes |
| Object storage with write-once retention, or second database | Independent checkpoint storage | Not verified; recurring storage and requests | Yes |
| Alert delivery channel | Tamper and failure alerts | Not verified | Yes |
| Signer and verifier hosting | Run jobs independent of the application | Not verified; compute | Yes |
| Engineering time | Build, test, drill | Internal | No, but requires owner scheduling |

## 10. Owner decisions for later (not requested now)

1. Anchor storage provider and administrative domain.
2. Key-management provider and who holds the root of trust.
3. Checkpoint frequency (N and T).
4. Fail-closed or fail-open behavior when anchoring is unavailable (recommended: fail closed for authorizations).
5. Alert channel.

These are not needed to continue design or synthetic testing.

## 11. Recommended next engineering step (no deployment)

A synthetic prototype of the checkpoint and verifier logic, using a local key pair and no external service, would test the scenarios in section 8 further. **This is implementation, which owner decision 3 did not authorize. It is not started.** Requires explicit owner confirmation.

## Status summary

- Implemented: nothing in this document.
- Tested: the signature mechanics and function-boundary results in section 8, on synthetic data, single-model.
- Proposed: sections 4 to 7 and 9 to 11.
- Independently reviewed: no.
- Human-approved: no.
- Merged: no.
