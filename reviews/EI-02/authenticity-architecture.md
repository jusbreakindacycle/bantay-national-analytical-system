# Authenticity Architecture: Signing, Authorization Assertions, and Their Limits

Status: **Proposed, with scratch experiments.** No signing service, key, or verifier exists in the repository. Nothing here is implemented or independently reviewed.

Evidence: `reviews/EI-02/evidence-v1.3/authenticity/signer_experiment.py` and `signer_results.json` (single-model, synthetic data, real `evaluate_policy` from `dc7efa3`, real seeded facts read from a disposable PostgreSQL 16.15 database). Key custody is **modeled** by which object holds the private key; no HSM or key-management service was used.

Maps to **IIRI-C02** (signer and key provenance, distinct from factual correctness), **IIRI-C03** (independent verification and receipts), and **IIRI-C06** (signing and agent integrity; signing operations must be typed and must not be an oracle).

## 1. Six properties that must not be conflated

| # | Property | Question it answers | What establishes it | What it does NOT establish | Demonstrated in |
|---|---|---|---|---|---|
| 1 | **Valid hash** | Is the stored record consistent with its stated predecessor and content? | Recomputing the hash chain | That the record was authorized, signed, or true. A forger with write access can compute a valid hash | Scenario C05 (fabricated event, valid hash, passes internal verification) |
| 2 | **Signed by an authorized key** | Did the holder of this key produce these exact bytes? | Signature verification against a trusted public key | That the key holder was right, that the request was legitimate, or that the decision was authorized | Signer experiment X1: oracle signs a fabricated ALLOW, signature verifies |
| 3 | **Signer authenticated a legitimate key operation** | Did the signing service accept a permitted operation from an authenticated caller? | Caller authentication, operation allowlist, rate budget, request binding | That the content of the operation is correct. A permitted operation can carry a false payload | X1 (oracle accepts the authenticated app); X4 (operation allowlist); X7 (budget) |
| 4 | **Underlying authorization decision is valid** | Would the authoritative policy, applied to authoritative facts, produce this decision? | Re-deriving the decision from the signer's own authoritative fact source | That the fact source itself is correct or untampered | X1b, X2b: policy signer refuses a false ALLOW. X3: same signer signs when its facts are changed |
| 5 | **Event complete and correctly sequenced** | Is every expected event present, contiguous, and in order? | Sequence contiguity, chain linkage, and reconciliation against independent receipts | Anything about the truth of an event; completeness only relative to receipts that exist | Completeness scenarios C02–C09 (`evidence-completeness.md`) |
| 6 | **Event independently verified** | Did a party without write access to the originating system verify properties 1–5? | A verifier outside the application and database, holding only public keys, receipts, and checkpoints | That the verifier's inputs were not themselves corrupted upstream | Verifier in the experiment accepts X1 because it checks property 2 only. It cannot check 4 without facts |

**Key consequence (tested):** properties 2 and 6 are satisfied by X1 even though property 4 is false. A signature is evidence of **who signed**, not of **whether the decision was legitimate**. Any document that says "signed event" must not imply "authorized decision".

## 2. Mechanism assessment

For each mechanism: what it establishes, what it does not, its trust assumptions, how an attacker abuses it, and how its failure is detected.

### 2.1 Hash chaining (current EI-02)

- **Establishes:** after-the-fact modification of event content, deletion from the middle, and reordering are detectable, **provided the head is kept outside the attacker's control** (scenarios C01, C02, C04, C08, C09 detected).
- **Does not establish:** authenticity; completeness at the tail; anything after a full rebuild (C06 passes internal verification after a consistent rebuild; C07 passes after a head reset and suffix omission).
- **Trust assumptions:** the verifier trusts an authoritative head value. In EI-02 the head is in the same database as the events, so the head is not an independent trust anchor.
- **Abuse:** rebuild the suffix and reset the head (C06, C07, C03).
- **Failure detection:** internal verification fails on mid-chain edits; passes on rebuilds. Detecting rebuilds requires a head value held elsewhere (checkpoint, section 2.8).

### 2.2 Cryptographic event signatures (not implemented)

- **Establishes:** that the holder of a specific private key produced these exact bytes. Replays and content edits are detectable (X5, X6).
- **Does not establish:** legitimacy of the decision (X1), correctness (X1 vs X1b), or that the key holder is the authorized service (if the key is shared, nothing distinguishes holders).
- **Trust assumptions:** the private key is not readable by the application or the database administrator. Experiment A3 (prior session): a key readable by the application makes fabricated events verify.
- **Abuse:** any process that can call the signer gets signatures (X1). Key theft gives unlimited signatures.
- **Failure detection:** signature failure on verification; key rotation and revocation records; signing-rate anomaly.

### 2.3 Isolated signing services

Two designs were compared. The difference is decisive.

| Design | What it signs | Result under a compromised application (X1–X7) |
|---|---|---|
| **Oracle signer** | Any event body from an authenticated caller | Signs fabricated ALLOW for an expired matter (X1) and for an inactive actor (X2). Signs an arbitrary `checkpoint` operation body (X4). **Must not be used.** |
| **Policy-checking signer** | Only one typed operation; re-derives the decision from its own fact source; signs only if the claimed decision matches; enforces an operation allowlist and a per-actor budget | Refuses the fabricated ALLOW (X1b, X2b), refuses non-allowlisted operations (X4b), and stops after the budget (X7). Still signs a false decision if the **fact source** is false (X3) |

- **Establishes (policy-checking signer):** property 4 relative to its fact source, and property 2 for the signed content. It makes fabricated decisions unsignable **as long as the fact source is trustworthy**.
- **Does not establish:** correctness of the fact source; that the request came from a legitimate human; that the signer itself was not replaced.
- **Trust assumptions:** (a) the signer's code and key are not compromised; (b) the fact source is written only through its own authority path; (c) the signer's own read path is not writable by the application.
- **Abuse:** compromise the fact source (X3); compromise the signer key or code; use the signer to sign **true** but unauthorized-for-the-human requests (a compromised app can ask for true decisions about any matter it can name; the budget and typed operations limit volume, not intent).
- **Failure detection:** signature-request logs kept outside the signer; alerts on refused requests (refusals are evidence of attempted fabrication); fact-source change logs; reconciliation of signed decisions against an independent record of human requests.

**Requirements for the signing service (to be met before any implementation):**
1. Operation allowlist with typed bodies. No caller-supplied event body is signed.
2. The signer derives every signed field from its own fact source and computes the decision itself.
3. The signer's fact source is read-only to the signer and writable only through a separate governed path (IIRI-C01).
4. Per-actor and global budgets, with refusals logged to an append-only store outside the database.
5. Caller authentication per request (not per connection). The application cannot choose the actor identity in the signed body.
6. Key held in a KMS or HSM the application and database administrator cannot read; dual control for rotation.
7. Signed bodies include a domain separator, the checkpoint or sequence binding, and an expiry.

### 2.4 Database-controlled append functions

- **Establishes:** that writes go through one code path (privilege separation, section 3 of the privilege document).
- **Does not establish:** provenance. Dry run T4 and T5: the function records a false "allow" for a denied decision and an unknown actor when the caller supplies the values.
- **Trust assumptions:** the function derives all values from authoritative rows, and the decision rows themselves were written only by an authorized path.
- **Abuse:** a runtime that can call `policy_decision_record` can create decisions, then events. The function narrows the path; it does not authenticate the caller.
- **Failure detection:** reconciliation of events against signer records and receipts.

### 2.5 Independently verified authorization assertions

- **Establishes:** that an assertion ("decision D was made for request R by policy version V") was checked by a party with different credentials and code.
- **Does not establish:** the assertion is true unless the verifier re-derives it from facts it trusts. A verifier that only checks signatures can accept X1.
- **Trust assumptions:** the verifier's copy of the fact source and policy version is independent of the application.
- **Abuse:** a verifier that trusts the application's copy of facts (X3 applied to a verifier).
- **Failure detection:** verifier re-derivation disagreements are integrity exceptions.

### 2.6 Event sequence verification

- **Establishes:** contiguity and order of events relative to the head the verifier trusts (C02, C04, C07, C08).
- **Does not establish:** that no event is missing at the tail (C03, C07 pass internal verification). A gap in the middle is detected; a truncated tail is not.
- **Trust assumptions:** the verifier holds the latest head independently.
- **Abuse:** truncate the tail and reset the head (C03, C07).
- **Failure detection:** checkpoint comparison (2.8) and receipt reconciliation (2.7).

### 2.7 Independent event collection (receipts)

- **Establishes:** that a request reached the authorization boundary, recorded by a process that the application cannot write. Missing events (C03, C07, C08) and fabricated events with no receipt (C05) become detectable.
- **Does not establish:** completeness of requests that never reached the boundary. Requests made outside the collector's path are invisible.
- **Trust assumptions:** the collector runs in a separate trust domain, its records are append-only and signed or otherwise sealed, and it sees the same boundary the application uses (an API gateway or proxy in front of the application).
- **Abuse:** if the collector shares a host or credential with the application, a compromised application can write receipts too. If the application can bypass the gateway, receipts are incomplete.
- **Failure detection:** receipt-to-event reconciliation mismatches. **Limitation found:** the scratch reconciliation keyed on `policy_decision_id`, so a raw event that reuses an existing decision id (C09) was not counted. Reconciliation must key on `event_id` and on receipt identity together.

### 2.8 External checkpoint anchoring

- **Establishes:** that the chain prefix up to the checkpoint sequence matches the checkpoint's recorded hash (C06 detected by checkpoint 7).
- **Does not establish:** events after the last checkpoint (C05 passes the checkpoint: appended after it). It does not prove pre-checkpoint truth, does not stop a compromised signer from signing false content (see 2.3), and does not prove completeness of source events.
- **Trust assumptions:** checkpoint signing key not readable by the application or database administrator; checkpoint storage not writable by them.
- **Abuse:** rebuild history after the last checkpoint (the pre-checkpoint window); compromise the signer.
- **Failure detection:** missing checkpoints by schedule; checkpoint signature failure; head regression against the newest checkpoint.

## 3. Experiment results (scratch, single-model, synthetic)

Source: `signer_results.json`. Verifier holds only the signer's public key and rejects duplicate event ids.

| Case | Request | Signer | Verifier result | Interpretation |
|---|---|---|---|---|
| S0 | Legitimate allow, SYN-MATTER-001 | Both | Accept | Baseline |
| X1 | Fabricated allow, expired matter (authoritative: **deny**, `matter_expired`) | Oracle | **Accept** | False acceptance. Signature valid, decision false |
| X1b | Same fabricated allow | Policy | Refused: claimed `allow` ≠ authoritative `deny` | Correct refusal |
| X2 | Fabricated allow, inactive actor (authoritative: **deny**, `actor_inactive`) | Oracle | **Accept** | False acceptance |
| X2b | Same | Policy | Refused | Correct refusal |
| X3 | Fabricated allow, expired matter, **fact source altered** in memory | Policy | **Accept** | The signer is only as trustworthy as its facts |
| X4 | Arbitrary `checkpoint`-typed body | Oracle | **Accept** | Unrestricted signing |
| X4b | Operation `sign_checkpoint` | Policy | Refused: operation not permitted | Typed operations enforced |
| X5 | Genuine event replayed | Policy | First accept; second **reject** (duplicate event id) | Replay caught by uniqueness, not signature |
| X6 | Decision altered after signing | Policy | Reject (signature invalid) | Content integrity |
| X7 | Sixth request in one actor's budget | Policy | Refused: budget exhausted | Rate limit enforced |

**Answer to the question in the brief:** a compromised application **can** use an oracle-style signing service to authenticate fabricated decisions (X1, X2, X4). It **cannot** do so against a policy-checking signer while the signer's fact source is intact (X1b, X2b). It **can** do so against any policy-checking signer whose fact source is compromised (X3). A compromised application can still obtain signatures for **true** decisions it chooses to request (not tested beyond the budget); those are authentic and correct but may be unwanted.

## 4. Separation of duties for signing (IIRI-C01, C06)

- The application holds an authenticated signing **client** identity, not a key.
- The signing service holds the key; the database administrator and the application cannot read it.
- The fact source has three distinct write paths: matter and actor administration (human, dual control), a synchronization job (no network access from the signer), and nothing else.
- Signing operations, refusals, and budget events are written to an append-only log outside the application and database.
- No single principal can both change matter facts and obtain signatures on decisions made from them (dual control for fact changes).

## 5. Limits that remain (stated, not mitigated)

1. A compromised signer key signs anything. Mitigation is custody and rotation, not cryptography alone.
2. A compromised signer or fact source produces valid signatures on false decisions (X3). Mitigation is dual control and independent detection (refusal logs, fact-change alerts).
3. Signatures do not identify the human who requested the decision. Requester attribution needs an authenticated human identity upstream, which the EI-02 slice does not have (the `X-Synthetic-Actor` header is a synthetic stand-in, not authentication).
4. Verification by a party that trusts the application's copy of facts is not independent.

## 6. Required implementation changes (not authorized)

1. Replace the synthetic actor header with authenticated identity before any signing use.
2. Add a signing service with the typed-operation allowlist, re-derivation, budgets, and refusal logging (section 2.3).
3. Add per-event signatures and event identifiers bound to sequence and previous hash.
4. Move checkpoint signing and storage outside the database trust domain (`evidence-completeness.md`).
5. Replace the append function's caller-supplied values with derivation from decision rows (privilege document, section 4).
6. Add receipt collection at the API boundary with a separate trust domain.
7. Test each property 1–6 separately on PostgreSQL 17 (CI parity), with positive, negative, abuse, collusion, and recovery cases.

## 7. Status

- Six properties defined and distinguished: **proposed** (this document).
- Oracle versus policy-checking signer: **tested** in scratch, single-model, synthetic.
- Signing service, key custody, verifier: **proposed, not implemented.**
- Independent review: **none.** Human approval: **none.** Merged: **no.**
