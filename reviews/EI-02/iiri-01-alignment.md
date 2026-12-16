# IIRI-01 Alignment of the EI-02 Audit Work (specification v1.3, §7.1–§7.6)

Status values are kept separate, as required. "Yes" means the stated evidence exists. Nothing here marks any IIRI control as operational. Per §7.6, no IIRI control may be described as operational until its tests and independent review are recorded.

Legend: **P** proposed (design text exists) · **I** implemented in the repository · **T** tested (scratch or CI, with recorded commands) · **R** independently reviewed · **H** human-approved · **M** merged to `main`.

| Control | Scope of EI-02 | P | I | T | R | H | M | Evidence and what is missing |
|---|---|---|---|---|---|---|---|---|
| **IIRI-C01** Separation of duties and privileged authority | Runtime must not own audit tables; runtime must not disable protections | Yes (privilege document §2–§3) | No | Partial: dry run R01–R18, M01–M05, G01–G05 on scratch. **The CI role `bantay` owns the audit tables and may be a superuser (unverified).** | No | No | No | Migration not implemented (not authorized). Multi-party approval, time-bounded privilege, and recertification are not designed. Identity administration, report release, deployment, and backup custody are not in EI-02 |
| **IIRI-C02** Evidence custody and non-destructive correction | Audit events are immutable against ordinary paths | Partial (events append-only design; no evidence originals exist in EI-02) | No | Partial: C01–C04 modification detection | No | No | No | No evidence originals, versioned corrections, or custody events exist. Hash is explicitly not treated as proof of truth (the authenticity document says so) |
| **IIRI-C03** Independent audit custody and verification | Chain verification, checkpoints, receipts, signer | Yes (anchoring proposal; authenticity; completeness) | No | Partial: checkpoint and receipt reconciliation in scratch (C00–C09); signer experiment (S0–X7) | No | No | No | No external custody exists. Checkpoint key is generated in the experiment, not held in a KMS/HSM. Collector is simulated. Restore testing from checkpoints not done |
| **IIRI-C04** Anti-suppression and notification integrity | Not in EI-02 scope | No | No | No | No | No | No | No alert generation, delivery, or receipt exists. Refusal logging of the signer is proposed only |
| **IIRI-C05** Case continuity, disposition, conflicts | Not in EI-02 scope (no matters beyond synthetic fixtures) | No | No | No | No | No | No | No case lifecycle, reassignment, or disposition records exist |
| **IIRI-C06** Model, agent, rule, and knowledge integrity | Signing operations typed and budgeted; no agent can sign arbitrary content | Yes (authenticity §2.3 requirements) | No | Partial: oracle vs policy-checking signer (X1–X7) | No | No | No | No signing service exists. No model, rule, or evaluation-set versioning in EI-02 beyond `POLICY_VERSION`. Prompt-injection and poisoning controls not in scope |
| **IIRI-C07** Developer, supply-chain, deployment integrity | CI parity, dependency audit, migration reproducibility | Partial | Partial: CI workflow exists on the EI-02 branch | Yes: CI-replica steps and exit codes (`reconciliation-v1.3.md` §5); GitHub CI run `49458565385` (PostgreSQL 17.12) for the pristine tree | No | No | No | **Branch protection on `main` could not be read (HTTP 403, earlier session).** `main` has no workflows. `pip-audit` skipped the project itself. Build provenance, release attestations, and production-secret separation not present. CI role may be a superuser |
| **IIRI-C08** Independent oversight, protected reporting | Not in EI-02 scope | No | No | No | No | No | No | No reporting channel. No independent oversight function exists. **The AI review board is non-operational** (see roster) |
| **IIRI-C09** Recovery and continuity under compromise | Migration downgrade and upgrade only | Partial (rollback strategy in privilege document §6) | No | Partial: migration round trip (exit 0 each step, schema restored) | No | No | No | No backup or restore test. No restore reconciliation against checkpoints. No protected backups. Fail-closed behavior verified only for the audit write path (injected failure tests) |

## Specific requirement coverage requested in the brief

- **Database privilege separation → IIRI-C01:** proposed and dry-run tested on scratch. Not implemented.
- **Event authenticity and evidence custody → IIRI-C02:** authenticity architecture proposed; signer oracle vs policy-checking tested on scratch. Custody of originals does not exist in EI-02.
- **Independent audit custody and verification → IIRI-C03:** checkpoint anchoring and receipt reconciliation proposed; tested on scratch with simulated custody. Not implemented.
- **Event omission, alert suppression, notification integrity → IIRI-C04:** omission detection tested (C02, C03, C07, C08) on scratch. Alert suppression and notification integrity are **not addressed** by any experiment.
- **Case continuity and disposition → IIRI-C05:** not addressed. Out of EI-02 scope.
- **Signing, agent, and model integrity → IIRI-C06:** signer design tested on scratch. Agent and model integrity not addressed.
- **Developer and deployment trust → IIRI-C07:** CI parity reproduced locally on PostgreSQL 16 and recorded from GitHub on PostgreSQL 17 (pristine tree). Branch protection not verified.
- **Independent review → IIRI-C08:** not addressed. No independent reviewer exists (see roster).
- **Recovery and continuity → IIRI-C09:** migration round trip only.

## Authenticity requirement (brief §7): the six distinctions

Each is demonstrated, not just described, in `authenticity-architecture.md` §1 and `authenticity-architecture.md` §3:

1. Valid hash: demonstrated (scenario C05 passes internal verification after a fabricated insert).
2. Signed by an authorized key: demonstrated (signer case X1; verifier accepts).
3. Signing service authenticated a legitimate key operation: demonstrated (the oracle authenticates the application and signs; the policy signer checks the operation allowlist and budget).
4. Underlying authorization decision is valid: demonstrated (policy signer refuses X1 and X2; accepts only after fact-source compromise in X3).
5. Event complete and correctly sequenced: demonstrated by scenarios C02–C09 (`evidence-completeness.md`).
6. Event independently verified: partially demonstrated. The verifier holds only a public key and cannot establish property 4 without facts.

**Answer to whether a compromised application can use a legitimate signing service to authenticate fabricated decisions:** yes, against an oracle signing service (X1, X2, X4). No, against a policy-checking signer while its fact source is intact (X1b, X2b). Yes, against a policy-checking signer whose fact source is compromised (X3). The oracle design is therefore prohibited.

## Overall status

- IIRI-01 is **specified** (v1.3). **Nothing in IIRI-01 is implemented, independently reviewed, human-approved, or merged** as a result of this work.
- Tested items above are scratch or CI evidence from a single-model session.
