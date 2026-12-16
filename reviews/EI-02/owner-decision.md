# EI-02 Project Owner Decision Record

**Status:** Awaiting project owner decision after independent review.  
**Target SHA:** `dc7efa38361e076c4129d23672514da070d946408cf38889afa4839b9e43c6f2`

## Decision brief
The prior technical review and CI evidence are useful but do not replace the new independent AI review process or the human-review requirement in AGENTS.md.

## Decision options
1. **Approve for next gate:** Only if all mandatory evidence is complete, no unresolved Critical/High findings remain, Medium findings are remediated or explicitly risk-accepted, and required human review is satisfied.
2. **Request remediation:** Return specific findings to implementation; create a new reviewed SHA and repeat affected reviews.
3. **Defer/block:** Keep PR #2 open while evidence or qualified human review is unavailable.
4. **Reject/redesign:** Use when the architecture or security premise is unsound.
5. **Consider a bounded exception proposal:** A proposal may be prepared if a qualified human reviewer is unavailable. It must state scope, rationale, compensating controls, residual risk, expiry and review trigger. It cannot waive legal, institutional or statutory approval and is not effective until explicitly authorized.

## Owner decision
- Selected option: Pending.
- Rationale: Pending.
- Accepted residual risks: Pending.
- Conditions and expiry: Pending.
- Date and recorded authorization: Pending.

Do not pre-fill this record with an AI-selected owner decision. The owner must make the decision after receiving the completed seven-question assessment.

## Addendum: owner decision brief (EI-02) — decision not yet made

**Status: owner decision required. Nothing here is an approval.**

**What the owner is deciding:** whether EI-02 (PR #2, synthetic-only authorization and audit slice) may be merged, and under what conditions.

**Facts verified:**
- CI is green on the reviewed commit.
- On PostgreSQL 16 with the production session factory, the real API call fails closed (HTTP 503). The fix is a one-line flush, verified in scratch only.
- A superuser or a forger with insert privileges can rewrite the audit chain without internal detection.

**Options:**

| Option | What it means | Consequence | Recommendation |
|---|---|---|---|
| A. Hold | Do not merge; fix the FK defect and run PostgreSQL pytest first | Slower; EI-03 stays blocked | Recommended first step |
| B. Conditional acceptance, synthetic only | Merge the slice after the FK fix, with documents stating it is not audit custody and listing the conditions in `reviews/EI-02/adjudication.md` | Allows EI-03 to start; the limits must be carried in every document | Recommended after the fix and a human review |
| C. Reject | Close the slice and rework the design | Largest delay | Not recommended unless the owner wants external anchoring first |

**Consequences:** any option that merges without a human reviewer is not a human approval. Options B and C need a time-limited human-review exception if no qualified reviewer is available (see below).

**Exact actions for the owner (if option A or B is chosen):**
1. Authorize a commit of the `session.flush()` fix to the EI-02 branch (commit only after a plan review).
2. Authorize a re-review against the new SHA.
3. Name a qualified human reviewer, or approve a time-limited, narrowly scoped human-review exception. No exception has been drafted for signature yet.

**Owner decision (to be filled by owner only):** ______ Date: ______

## Addendum 2: owner decisions received (2026-12-16)

| Decision | Owner choice | What it authorizes | What it does not |
|---|---|---|---|
| 1. EI-02 PostgreSQL defect | A: validate the scratch candidate fix | Running the complete PostgreSQL and integration test suites against the scratch candidate | Committing the fix, merging, or changing the EI-02 branch |
| 2. Human review | C: keep PR #5 and EI-02 blocked until an independent human review is available | Nothing new | No human-review exception is authorized |
| 3. External anchoring | A: adopt the architecture as a design proposal | The written design in `reviews/EI-02/external-anchoring-proposal.md` | Any implementation, external service, credential, deployment, or recurring cost |

### Current status of EI-02 after decision 1

- Candidate validated on PostgreSQL 16.15 (see `reviews/EI-02/integrity-review.md`, Addendum 2). Production-path tests: 7 of 7 pass on the candidate and 4 of 7 fail on the unpatched code, all from the same defect.
- The candidate is **not committed**. The EI-02 branch is unchanged at `dc7efa3`.
- CI on PostgreSQL 17 has not run the candidate.
- No independent reviewer, human reviewer, or owner approval exists for the candidate.

### Decision needed before any merge (not yet requested)

The owner will need to choose, after an independent human review is available:
1. Whether to authorize committing the candidate to the EI-02 branch.
2. Whether the EI-02 limits (no audit custody; the application connects as the table owner; no authenticity) are acceptable for a synthetic-only slice, with the documentation conditions in `reviews/EI-02/adjudication.md`.

Human review is required before merge. No exception has been drafted.

**Owner decision (to be filled by owner only):** ______ Date: ______

## Addendum 3 (2026-12-16): pending owner decisions after the v1.3 continuation

Nothing below is authorized. Each needs an explicit owner answer.

1. **PostgreSQL 17 validation of the candidate.** The only PostgreSQL 17 evidence is CI run `49458565385` on the pristine tree. The candidate has no CI run.
   - A. Authorize pushing the candidate to a new scratch branch and opening a draft pull request, which triggers CI on PostgreSQL 17. This changes repository state and is not a merge.
   - B. Accept the pristine PostgreSQL 17 CI run plus the PostgreSQL 16 candidate replica as sufficient, with the difference stated.
   - C. Name an approved PostgreSQL 17 source for a local run.
   Recommended: A, reversible, and it is the only PostgreSQL 17 evidence for the candidate.
2. **CI role parity.** CI's `bantay` role may be a superuser (official image behavior, not verified live). Verifying requires a change to the workflow. Options: A. authorize a one-time diagnostic step that prints `rolsuper` (no behavioral change); B. defer. Recommended: A.
3. **Privilege separation implementation.** Planning is complete. Implementation changes the migration, the application connection, and CI. Requires approval per change. Recommended: approve implementation planning review first; implementation later.
4. **Signing service design.** Recommended: policy-checking design (not the oracle). Building it introduces a key-custody decision and a service. Not authorized.
5. **Independent collector and checkpoint service.** Design only. Requires a trust-domain decision (separate host or account) and an external store. Not authorized.
6. **`main` and review-branch divergence.** `main` (v1.3) and PR #5, PR #6 governance text have diverged. Options: A. carry the governance text forward into a new branch based on `main`, after review; B. keep PR #5 and PR #6 as stacked records and merge nothing; C. close them and reissue. Recommended: A, but only with an owner decision and no automatic merge.

Human review remains required before any merge. No exception is authorized.

**Owner decision (to be filled by owner only):** ______ Date: ______
