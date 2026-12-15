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
