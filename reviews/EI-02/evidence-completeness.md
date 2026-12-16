# Evidence Completeness: What BANTAY Can Detect, Prevent, or Only Partly Mitigate

Status: **Proposed assessment with scratch experiments.** Single-model, synthetic data, disposable PostgreSQL 16.15. Not independently reviewed. No completeness guarantee is claimed.

Evidence: `reviews/EI-02/evidence-v1.3/completeness/` (`build_baseline.py`, `run_scenarios.py`, `receipts.json`, `checkpoint_seq7.json`, `scenario_results.json`, `scenarios.log`). Baseline: 10 real events created through the candidate authorization service, 10 independent receipts, and a signed checkpoint at sequence 7. Each attack was applied as the database superuser with trigger replication mode enabled to a copy of the baseline.

Maps to **IIRI-C03** (reconciliation of sequence numbers, receipts, and event counts; missing, reordered, or unexplained events become integrity exceptions) and **IIRI-C04** (suppression detection).

## 1. Detection signals used

| Signal | Source | Independent of the database? |
|---|---|---|
| Internal chain verification (`verify_audit_chain`) | Recomputed from the database | No |
| Checkpoint comparison (sequence 7 hash, signed by a key generated outside the database) | Checkpoint record | Yes, if the checkpoint is stored and the key is held outside the database. Simulated here |
| Receipt reconciliation (one receipt per authorization request, recorded outside the database) | Receipt log | Yes, if the collector is in a separate trust domain. Simulated here by a file written by the experiment script |

## 2. Scenario results

Source: `scenario_results.json`. "Receipts missing" = receipts with no matching decision in the database. "Events without receipt" = events whose decision has no receipt.

| ID | Attack (superuser, triggers bypassed) | Internal verify | Checkpoint 7 matches | Receipts missing | Events without receipt | Detected by |
|---|---|---|---|---|---|---|
| C00 | Control: untouched baseline | pass | yes | 0 | 0 | — (clean control) |
| C01 | Modify event 5 content, no rehash | **fail** | yes | 0 | 0 | Internal chain |
| C02 | Delete middle event 5, head unchanged | **fail** | yes | 1 | 0 | Internal chain and receipts |
| C03 | Delete last event 10, reset head to 9 | pass | yes | 1 | 0 | **Receipts only** |
| C04 | Swap sequences 3 and 4, no rehash | **fail** | yes | 0 | 0 | Internal chain |
| C05 | Fabricated event via the real ledger code, valid chain, no receipt | pass | yes | 0 | **1** | **Receipts only** |
| C06 | Rewrite event 5 and rebuild suffix and head (consistent chain) | pass | **no** | 0 | 0 | **Checkpoint only** |
| C07 | Omit events 8–10 after checkpoint 7, reset head to 7 | pass | yes | **3** | 0 | **Receipts only** |
| C08 | Delete last event 10, head left at 10 | **fail** | yes | 1 | 0 | Internal chain and receipts |
| C09 | Raw INSERT of event 11 with a made-up hash, head updated | **fail** | yes | 0 | 0 | Internal chain. Receipts did **not** detect it (see 4) |

## 3. Threat-by-threat assessment (the eight threats in the brief)

| Threat | Detection | Prevention | Status | Evidence |
|---|---|---|---|---|
| **Fabricated events** (no authorization) | Receipts (C05). Internal chain only if the forger does not compute valid hashes (C09) | Only with an authenticated signer whose signatures the forger cannot make (authenticity document). Currently **not prevented** | Partially mitigated | C05, C09; authenticity X1 |
| **Modified events** | Internal chain (C01); checkpoint if the suffix is rebuilt (C06) | Append-only triggers (blocks ordinary paths, not superusers) | Detected, not prevented against superuser | C01, C06 |
| **Events inserted outside authorized operations** | Receipts for insertions without a request; internal chain for raw inserts with bad hashes (C09) | Privilege separation so runtime cannot INSERT directly (privilege document) | Partially mitigated. Insertion through the append function is not prevented | C05, C09; privilege R01 |
| **Missing events** | Receipts (C03, C07, C08). Internal chain only for mid-chain or head-mismatch removal (C02, C08) | None in the database. Receipts are the only control | Detected only with independent receipts | C02, C03, C07, C08 |
| **Sequence gaps** | Internal chain (C02) and receipts | Unique sequence constraint (`uq_audit_event_sequence`) prevents duplicates, not gaps | Detected | C02; migration constraint verified |
| **Reordered events** | Internal chain (C04) | None | Detected | C04 |
| **Events created during a compromised application session** | Receipts detect events without a request. A compromised session making **its own** real-looking requests is recorded as legitimate activity | Authenticated per-request identity and the policy-checking signer limit forged decisions (authenticity document). Not implemented | Partially mitigated. Legitimate-looking abuse by a compromised session is **not** detectable from the ledger alone; it requires behavioral analysis outside the scope of this assessment | C05 (for fabricated); none for legitimate-looking abuse |
| **Events omitted before an external checkpoint** | Checkpoint detects omission **at or below** the checkpoint (a head that no longer reaches the checkpoint hash). Omission **after** the last checkpoint is not detected by the checkpoint (C07 passes the checkpoint) | None | Detected for omission below the checkpoint. **Not detected** for omission after the last checkpoint except by receipts | C07; C06 |

## 4. Limits found in the experiments

1. **Receipt reconciliation keyed on `policy_decision_id` is blind to events that reuse an existing decision.** C09 inserted an event that reused decision 10's id; decision-level reconciliation showed zero mismatches. Reconciliation must key on `event_id` and on receipt identity, and must treat each receipt as one-to-one with one event.
2. **The checkpoint covers only the prefix.** C05 (appended after the checkpoint) passes the checkpoint check, because the prefix is unchanged. Detection of post-checkpoint fabrication depends entirely on receipts.
3. **Internal verification is not a completeness check.** C03, C05, C06, C07 pass it. Any claim that "the chain verifies" must not be read as "the record is complete".
4. **A superuser can also tamper with receipts** if the collector shares the database or host. The receipt scenario here assumes the collector is outside the database; this is a design requirement, not a tested property.

## 5. Required design for completeness (proposed)

- **Independent collector** at the API boundary (gateway or proxy the application cannot bypass), writing one record per request to an append-only store in a separate trust domain. Each record includes request id, actor claim, matter, resource, time, and the decision returned.
- **One-to-one reconciliation** on `event_id` and receipt id, run on a schedule and after every restore. Every mismatch is an explicit integrity exception (IIRI-C03). Missing, duplicated, reordered, or extra events each have a distinct exception type.
- **Checkpoints** signed by a key outside the database trust domain, at a fixed interval (for example every N events or T minutes; values to be chosen by the owner). Checkpoints record sequence, head hash, and previous checkpoint hash.
- **Head storage** outside the database (checkpoint store), so that head resets are visible.
- **Sequence and time monotonicity checks** in the verifier, with alerts on regressions.
- **Explicit residual statement** in every output: completeness is claimed only relative to the collector's boundary and the checkpoint schedule.

## 6. Residual risks (not mitigated by this design)

- A request that bypasses the collector is invisible to reconciliation.
- Events between two checkpoints can be omitted or rewritten by a superuser until the next checkpoint, unless receipts cover them.
- A compromised collector and a compromised database together defeat reconciliation.
- Legitimate-looking abuse by a compromised session is not detected by ledger reconciliation.
- Source-side completeness (events that never reached BANTAY from external sources) is outside this assessment; no source feed exists in EI-02.

## 7. Status

- Experiment C00–C09: **tested (scratch, single-model, synthetic).**
- Independent collector, checkpoint service, reconciliation job: **proposed, not implemented.**
- Completeness guarantee: **not claimed.**
- Independent review: **none.** Human approval: **none.** Merged: **no.**
