# Independent Review Register

This register tracks formal independent engineering reviews. Each case is bound to an exact commit SHA and retains original reports.

| Case | Change | Risk tier | Status | Reviewed SHA | Disposition |
|---|---|---|---|---|---|
| EI-02 | Synthetic authorization and audit vertical slice (PR #2) | Tier 3 | Open — initial AI review package prepared; independent reviewer reports not yet completed | dc7efa38361e076c4129d23672514da070d946408cf38889afa4839b9e43c6f2 | Blocked pending independent AI review, owner decision and required human review |

Do not change a case to Accepted until all mandatory gates are evidenced. Add new rows rather than overwriting historical dispositions.

## Evidence-preservation addendum (single-model, not independent)

| Case | Change | Risk tier | Status | Reviewed SHA | Disposition |
|---|---|---|---|---|---|
| EI-02 — single-model record | Seven-question assessment plus DBA experiments on a migrated PostgreSQL 16 database | Tier 3 | Recorded: single-model assessment only. No independent reviewer, no owner decision, no human review | dc7efa38361e076c4129d23672514da070d946408cf38889afa4839b9e43c6f2 | Blocked. Found a PostgreSQL foreign-key ordering defect (HTTP 503 on the real API path). Candidate fix exists only in scratch, not committed to EI-02 |
| EI-02 — candidate fix (not committed) | `session.flush()` after `session.add(decision)` in `authorize_and_record` | Tier 3 | Scratch-only verification (SQLite suite 37 passed, 1 skipped; patched API on PostgreSQL returned HTTP 200). PostgreSQL pytest on the patched copy not yet run | Not applicable (not on any branch) | Requires owner decision and re-review against the new SHA before any commit |

Labels used in these records: **single-model evidence** (one AI model instance, not independent), **independent finding** (none exists yet), **unverified assumption**, **missing evidence**, **unresolved disagreement** (none recorded because only one reviewer exists; this is not consensus).

## Addendum 2 (2026-12-16): candidate validation, roster and proposal (single-model; not independent)

| Case | Change | Risk tier | Status | Reviewed SHA | Disposition |
|---|---|---|---|---|---|
| EI-02 candidate fix | `session.flush()` in `authorize_and_record` | Tier 3 | Validated on PostgreSQL 16.15 in scratch. Not committed. Independent review not done. CI on PostgreSQL 17 not run | Candidate on top of dc7efa3 (not a branch) | Blocked until owner decision and independent human review |
| EI-02 audit authenticity | Signatures and key custody | Tier 3 | Single-model experiment on signature mechanics. No signing in the repository | Not applicable | Recorded as a limit. Design proposed only |
| External audit anchoring | Checkpoints, signing, verification, failure handling | Tier 3 | Proposed (design only). Not implemented, not authorized for external services | Not applicable | Proposal awaiting owner decisions in section 10 of the proposal |
| AI Review Board roster | Six seats and integration assessment | Governance | Recorded: 0 of 6 independent seats operational. Codex, Gemini and Copilot not reachable in this session | `governance/ai-review-board-roster.md` | Vacancies stated; no independent findings claimed |

Earlier rows are unchanged. The EI-02 row above remains **Blocked**.

## Addendum 3 (2026-12-16, v1.3 continuation): single-model evidence, not independent

| Case | Change | Risk tier | Status (kept separate) | Reviewed SHA | Disposition |
|---|---|---|---|---|---|
| EI-02 reconciliation | Validation counts, CI parity, migration round trip | Tier 3 | Implemented: no. Tested: yes (PG 16.15 local; PG 17.12 CI for pristine `dc7efa3` only). Proposed: no. Independently reviewed: no. Human-approved: no. Merged: no | `dc7efa3` (pristine); candidate = `dc7efa3` + 1 line (uncommitted) | `reviews/EI-02/reconciliation-v1.3.md` |
| EI-02 candidate fix | `session.flush()` in `authorize_and_record` | Tier 3 | Implemented: no (scratch only). Tested: yes (CI-replica PG 16.15, 38 passed; scratch production-path 7/7; full with scratch 45 passed). PG 17 candidate: **not tested**. Independently reviewed: no. Human-approved: no. Merged: no | Candidate, uncommitted | Blocked. Owner decision required |
| Privilege separation | Inventory, proposed roles and GRANT/REVOKE, migration and rollback, threat model, test plan | Tier 3 | Implemented: no. Tested: dry run on scratch (R01–R18, M01–M05, G01–G05, S01). Proposed: yes. Independently reviewed: no. Human-approved: no. Merged: no | Not applicable | `reviews/EI-02/privilege-separation.md` |
| Authenticity architecture | Six properties, mechanism assessment, oracle vs policy signer | Tier 3 | Implemented: no. Tested: signer experiment on scratch (S0–X7). Proposed: yes. Independently reviewed: no. Human-approved: no. Merged: no | Not applicable | `reviews/EI-02/authenticity-architecture.md` |
| Evidence completeness | Threat-by-threat detection and receipt and checkpoint limits | Tier 3 | Implemented: no. Tested: scenarios C00–C09 on scratch. Proposed: yes. Independently reviewed: no. Human-approved: no. Merged: no | Not applicable | `reviews/EI-02/evidence-completeness.md` |
| IIRI-01 alignment | Mapping to C01–C09 with separate status columns | Governance | No IIRI control is operational. Recorded per control | Spec v1.3 merge `924d81b` on `main` | `reviews/EI-02/iiri-01-alignment.md` |
| EI-02 evidence v1.3 | 48 files: logs, scripts, results, checksums (`SHA256SUMS`) | Evidence | Recorded. Passwords scrubbed | Various (see manifest) | `reviews/EI-02/evidence-v1.3/` |

Earlier rows unchanged. The EI-02 row remains **Blocked**. PR #5 remains blocked. The AI review board remains **non-operational**.
