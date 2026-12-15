# BANTAY Engineering Review Policy

**Status:** Proposed for owner approval through PR; subordinate to the Machine Capability Specification and AGENTS.md.  
**Scope:** Engineering changes in the synthetic-only demonstrator and any later phase only after separately authorized.

## 1. Purpose
Establish proportionate, evidence-based review for software quality, security, authorization, privacy/rights boundaries, evidence integrity and AI-agent governance. The policy supplements rather than replaces the three authoritative root documents.

## 2. Review tiers
- **Tier 1 — Ordinary:** implementation-agent self-check, automated CI, peer/AI review as risk warrants.
- **Tier 2 — Security-sensitive:** independent application-security and architecture review, negative tests and threat-model update.
- **Tier 3 — Critical trust foundations:** authorization, identity, evidence, provenance, audit, agent permissions, model governance, export and retention. Require all four independent AI reviewer seats, adjudication, owner decision and the qualified human review required by AGENTS.md.

EI-02 is Tier 3.

## 3. Six functional seats
1. Implementation agent.
2. Architecture reviewer.
3. Application-security reviewer.
4. Database/audit/evidence-integrity reviewer.
5. Adversarial verification reviewer.
6. Review adjudicator.

The owner is the decision authority, not an AI seat. The implementation agent cannot review or adjudicate its own work. The adjudicator cannot be a first-pass reviewer on the same case.

## 4. Required review package
Freeze exact head/base SHAs, diff, requirements, acceptance criteria, threat model, tests, CI run/job IDs, environment, dependency changes, known limitations and synthetic fixtures. Reviewers use least-privilege read-only access and receive no secrets or operational data.

## 5. Independence
Conduct first-pass reviews separately before sharing reports. Prefer distinct providers/model families. Record provider/product/model version where available, prompt version, tools, date and limitations. Different names or sessions alone do not prove independence. Preserve original reports and dissent.

## 6. Required methods
Use architecture review, threat modeling, attack-path analysis, security-control validation, adversarial/abuse-case testing, database/audit-integrity testing, independent reproduction, AI evaluation where relevant and an Evidence-Based Assurance Assessment.

## 7. Seven-question Evidence-Based Assurance Assessment
The adjudicator must answer, with evidence and plain-language explanations:
1. What actually changed?
2. Where is the proof?
3. What did not get tested?
4. Do reviewers disagree?
5. What is the worst plausible failure?
6. What happens if we do nothing?
7. Why is this the recommended decision?

Each answer states evidence references, facts versus inference, unknowns and confidence. An unanswered checklist is not an acceptable deliverable.

## 8. Findings and decision
Use Critical, High, Medium, Low and Informational classifications. Critical/High unresolved findings block acceptance. Medium findings require remediation or explicit owner risk acceptance. AI cannot accept risk for the owner. Unknown is not pass. Dispositions: accept for next gate; accept with bounded conditions; remediate/resubmit; reject/redesign; defer/blocked.

## 9. Human approval and exceptions
AI review is supplemental and never represented as independent human approval. Existing human-review requirements remain. If a qualified reviewer is unavailable, block the affected change or submit a narrowly scoped, time-limited exception proposal. No AI or coding agent may authorize its own exception. Legal, statutory, institutional and rights approvals cannot be waived through this policy.

## 10. Audit attack validation
For audit changes, threat-model DBA and infrastructure-administrator capabilities. Test direct UPDATE, DELETE, reorder, replacement, hash/chain tampering, trigger disabling, role/ownership escalation, direct writes, backup/restore substitution and host/key-custody attacks where applicable. Use disposable synthetic databases only. Record attacker privilege, preconditions, exact steps, expected and observed results, evidence, detection, recovery and residual risk. Never infer protection against superusers or host administrators from tests run under an ordinary application role.

## 11. Product/provider selection
The six seats are functional roles, not six mandatory subscriptions. Evaluate candidates for seeded-defect detection, false negatives, reproducibility, evidence citation, privacy, data retention, auditability, least-privilege tooling, cost and availability. Keep providers replaceable. Record actual model/provider assignments per review; do not claim independence without evidence.

## 12. Records
Preserve review package, initial reports, findings, disagreements, adjudication, owner decision, human-review evidence, remediation links and exact reviewed SHA. A material change to the diff requires review against the new SHA.


## 13. Reviewer performance evaluation
Reviewer reliability must be measured, not assumed. Apply `governance/reviewer-performance-evaluation.md` to qualify and monitor reviewer seats using versioned synthetic benchmark cases. Track seeded-defect recall/false negatives, precision/false positives, severity calibration, evidence validity, reproducibility, abstention, coverage, stability and correlated misses. Preserve case-level evidence and exact model/configuration metadata. Do not collapse results into a single score or treat benchmark qualification as a substitute for case-specific review or required human approval.
