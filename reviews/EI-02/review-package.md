# EI-02 Independent Review Package

**PR:** #2 — Synthetic authorization and audit vertical slice  
**Reviewed implementation SHA (baseline):** `dc7efa38361e076c4129d23672514da070d946408cf38889afa4839b9e43c6f2`  
**Base:** `main` at the time of package preparation; verify current base SHA before each review.  
**Risk tier:** Tier 3 — authorization and audit trust foundation  
**Status:** Package prepared; four independent first-pass reviews not yet completed.

## 1. Scope
Review deterministic deny-by-default authorization, actor/matter/purpose/legal-basis/action/resource checks, policy-decision persistence, audit-event persistence, transaction atomicity, append-only database controls, hash-chain verification, migration behavior, API boundary, synthetic fixtures and failure handling.

## 2. Safety boundary
Synthetic-only. The synthetic actor header is not production authentication. Synthetic legal-basis values confer no authority. No live source connector, real operational personal data, government credential or production deployment is in scope.

## 3. Existing evidence already reported
A prior GitHub technical review comment records that the reviewer inspected the PR diff, backend policy/service/audit modules, initial migration, API route, Docker configuration and CI workflow. It reports no blocking defect within the declared synthetic vertical-slice scope and explicitly states that it is not production/security certification. The PR #2 screenshot and recorded workflow run 49458565385 indicated three successful jobs: backend/PostgreSQL, frontend/browser tests and secret scanning. Re-fetch current run status and artifacts before relying on this evidence.

This prior review is not one of the new independent reviewer reports and must not be represented as independent human approval.

## 4. Required artifacts
- Exact diff and current head/base SHAs.
- Linked issue and acceptance criteria.
- Architecture report.
- Application-security report.
- Database/audit-integrity report.
- Adversarial-verification report.
- Seven-question Evidence-Based Assurance Assessment.
- Consolidated adjudication with preserved dissent.
- Owner decision.
- Qualified human review evidence or a separately approved, bounded exception proposal.

## 5. Required test themes
- Allow and deny decisions; missing, expired, wrong actor, wrong matter, wrong purpose, wrong legal-basis reference, wrong action and out-of-scope resource.
- Client-controlled role/permission escalation attempts.
- Atomicity when audit persistence fails.
- Direct application-role UPDATE/DELETE attempts against audit records.
- Event modification, deletion, reorder, replacement and chain metadata manipulation.
- Trigger disable/alter attempts under each explicitly modelled database privilege.
- Backup/restore, privileged ownership and host-level residual risks.
- Migration from prior synthetic state and idempotent fixture behavior.
- Browser/API boundary and error/fail-closed behavior.

## 6. Safety of testing
All destructive DBA tests must run only against disposable synthetic databases or snapshots. No shared, production or live data. Record privilege assumptions and distinguish application role, database owner, superuser, host administrator and cloud administrator.

## 7. Acceptance rule
No merge recommendation until all four reports and adjudication exist, Critical/High findings are resolved, Medium findings are remediated or explicitly accepted by the owner, the seven questions are answered, and required human review is satisfied. CI passing alone is insufficient.

## Addendum: evidence-preservation record (single-model, not independent)

- Reviewed commit: dc7efa38361e076c4129d23672514da070d946408cf38889afa4839b9e43c6f2 (EI-02 branch, PR #2 head).
- Reviewer: one AI model instance (Claude Haiku 5.5). **Not independent.** Not human review. Not owner approval.
- CI on the reviewed commit (verified): Backend quality and PostgreSQL migration: success; Frontend quality and browser boundary tests: success; Secret scanning: success.
- Migration verified on a fresh PostgreSQL 16.15 database with `alembic upgrade head` (revision `0001_synthetic_auth`). Verified objects: 7 tables; triggers `policy_decisions_append_only` and `audit_events_append_only` (BEFORE UPDATE OR DELETE); function `bantay_reject_immutable_change()`; UNIQUE(sequence); foreign key from audit_events to policy_decisions; CHECK constraints requiring `is_synthetic = true`; `audit_chain_head` seeded with GENESIS hash.
- Source of the full seven-question answers: scratchpad `EI02_single_model_assessment.md` (copied into `EI-02/*` review files as labeled sections).
- Experiment data: scratchpad `exp2_results.json` (28 scenario rows, migrated schema, through the real application code path on a patched copy) and `dba_results.json` (20 rows, reconstructed schema).
- Not included in the package: the candidate FK fix (not committed to the EI-02 branch).

## Addendum 2 (2026-12-16): package status

- Candidate validation results, authenticity findings and the anchoring proposal are recorded in the review files listed in `reviews/review-register.md` (Addendum 2).
- Evidence files and checksums: `reviews/EI-02/evidence/` with `SHA256SUMS`.
- PR #2 technical review (owner's account, commit `dc7efa3`) did not test the production PostgreSQL path. Its provider is not recorded. It is not counted as an AI seat (see `governance/ai-review-board-roster.md`).
