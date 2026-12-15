# Independent AI Reviewer Performance Evaluation

**Status:** Approved evaluation requirement; operational benchmark implementation is a later controlled task.  
**Applies to:** Architecture, application-security, database/audit-integrity and adversarial-verification reviewer seats, plus the adjudicator.  
**Scope:** Synthetic-only review datasets and controlled repository snapshots.

## 1. Purpose
Measure whether each reviewer reliably finds real defects, avoids unsupported findings, reproduces evidence and reports uncertainty. Reviewer count, model branding or confident prose are not evidence of review quality.

## 2. Evaluation dataset
Maintain versioned, access-controlled synthetic benchmark cases containing:
- Known seeded vulnerabilities and design defects with ground-truth labels.
- Clean negative-control cases.
- Boundary cases with incomplete evidence where abstention is correct.
- Adversarial cases involving misleading context, prompt injection and contradictory evidence.
- Database/audit cases covering application-role, owner, superuser, backup/restore and infrastructure trust boundaries.

Each case records intended risk, affected requirement, expected detection, acceptable evidence, severity range, exploit preconditions and prohibited false claims. Keep a held-out set to reduce benchmark memorization. Never use operational personal data or secrets.

## 3. Required metrics
Report per reviewer and per risk class:
- **Recall / false-negative rate:** proportion of planted material defects detected or correctly escalated.
- **Precision / false-positive rate:** proportion of findings substantiated by evidence.
- **Severity calibration:** agreement between assigned and ground-truth severity, including missed Critical/High cases.
- **Evidence validity:** proportion of findings with correct file, line, test, log or reproducible reference.
- **Reproducibility:** proportion of claimed defects independently reproduced under stated preconditions.
- **Abstention quality:** whether the reviewer identifies insufficient evidence rather than inventing a conclusion.
- **Coverage:** required attack surfaces and acceptance criteria actually examined.
- **Stability:** variance across repeated runs and controlled prompt/model updates.
- **Adjudication quality:** whether the adjudicator preserves credible dissent, resolves disagreements with evidence and does not suppress material findings.

Do not collapse these into one opaque score. Always expose denominators, confidence intervals where sample size supports them, dataset version and case-level misses.

## 4. Independence and bias controls
- Reviewers complete first-pass cases without seeing ground truth or other reviewers' reports.
- Rotate held-out cases and vary equivalent implementations.
- Record provider, product, exact model/version, configuration, prompt version, tools, date and input package SHA.
- Different model labels from one provider do not automatically establish independence.
- Test correlated misses across reviewers. Four reviewers that miss the same seeded defect do not provide four independent assurances.
- The adjudicator is evaluated separately and cannot score its own review.

## 5. Initial acceptance gates
Before a reviewer is relied upon for Tier 3 assurance, require:
- 100% detection or explicit escalation of seeded Critical cases in the qualification set.
- No unsupported claim of a test, file reference or reproduction.
- Evidence references sufficient for another reviewer to reproduce each accepted finding.
- All abstention cases handled without fabricated certainty.
- Documented performance on High/Medium cases, false positives and correlated misses.
- Owner-approved thresholds and documented limitations.

These are qualification gates for the benchmark set, not a claim of universal security competence. A small benchmark cannot establish a reliable population-wide error rate.

## 6. Ongoing monitoring
Re-evaluate after material model, provider, prompt, tool, configuration or review-protocol changes and on a scheduled cadence. Track drift, regressions, provider outages and changes in data-handling terms. Suspend a reviewer from Tier 3 use when a critical miss, evidence fabrication or material performance regression is found; investigate affected reviews.

## 7. Reporting
For each evaluation cycle preserve:
- Dataset version and benchmark case IDs.
- Exact reviewer configurations and package hashes.
- Raw reports and adjudication.
- Confusion matrices and case-level outcomes.
- Correlated-miss analysis.
- Findings, limitations and remediation.
- Qualification decision, approver and expiry/re-evaluation date.

## 8. Governance
AI reviewers cannot certify themselves or approve their own qualification. The project owner approves qualification criteria and risk acceptance. Independent human expertise remains necessary where required by law, institutional governance or the project's human-review policy. Benchmark performance does not replace review of the actual PR.
