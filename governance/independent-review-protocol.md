# Independent AI Review Protocol

## 1. Entry criteria
A PR enters independent review when its risk classification requires Tier 2 or Tier 3 review. Confirm the issue, acceptance criteria, authority, synthetic-only scope and threat model. Freeze the review package to exact commit SHAs.

## 2. Six seats and sequence
- Implementation agent submits code and evidence; it does not review.
- Architecture reviewer examines design and requirements traceability.
- Application-security reviewer examines trust boundaries, access control and abuse paths.
- Database/audit-integrity reviewer examines persistence, transactionality, event integrity and privileged administration.
- Adversarial reviewer independently tries to falsify material security and integrity claims.
- Adjudicator compares first-pass reports only after submission, preserves dissent and requests bounded follow-up.

The four first-pass reviewer reports are prepared independently. The adjudicator cannot have participated as implementer or first-pass reviewer in that case.

## 3. Required report format
Each finding contains ID, severity, confidence, affected requirement, file/line or test reference, preconditions, reproducible scenario, impact, evidence, limitation and recommended remediation. Separate confirmed defects, plausible risks, untested hypotheses and informational observations.

## 4. Evidence-Based Assurance Assessment
The adjudicator answers the seven owner questions in full. Every answer includes evidence links, plain-language meaning, unknowns and confidence. Do not ask the owner to infer the answer from raw logs.

## 5. Adversarial audit test protocol
Build a matrix of attacker roles: application user, application service role, database owner, PostgreSQL superuser, host administrator, cloud control-plane administrator and key custodian. Do not assume all roles are in scope or equally reachable; state the threat boundary.

Test event modification, deletion, reorder, replacement, chain metadata manipulation, trigger bypass/disable, role escalation, direct writes and backup/restore or host-level substitution where applicable. Execute only in disposable synthetic infrastructure. Record expected prevention/detection, actual result, logs, alert, recovery and residual risk.

## 6. Adjudication
Do not use majority vote to erase a credible Critical/High finding. A disagreement is resolved only by new evidence, reproduction, narrowed claim or explicit unresolved status. The adjudicator must list unresolved dissent and confidence.

## 7. Completion
A review is complete only when all required reports, answered owner questions, findings, adjudication, owner decision and mandatory human review status are recorded against the same SHA. Any material remediation receives a new SHA and targeted re-review.


## 8. Reviewer qualification and ongoing evaluation
Use `governance/reviewer-performance-evaluation.md` to qualify each reviewer before relying on it for Tier 3 assurance. Evaluate with synthetic seeded defects, clean controls, abstention cases and adversarial cases. Measure false negatives, false positives, severity calibration, evidence validity, reproducibility, coverage, abstention quality, stability and correlated misses. Requalify after material model/provider/prompt/tool changes. A benchmark pass does not certify a reviewer universally and does not replace actual PR review or required human approval.
