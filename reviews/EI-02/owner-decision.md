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
3. Name a qualified human reviewer, or approve a time-limited exception (see the exception options in `owner-decision.md` of PR #5 scope and this file's conditions).

**Owner decision (to be filled by owner only):** ______ Date: ______
