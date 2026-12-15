# BANTAY Engineering Review Risk Classification

| Level | Meaning | Required response |
|---|---|---|
| Critical | Credible path to severe compromise, unauthorized access, evidence/audit destruction, rights-impacting misuse or bypass of a foundational control | Stop; block merge/release; contain and investigate |
| High | Serious exploitable weakness or major failure of a security/authorization/integrity requirement | Block acceptance; remediate and independently retest |
| Medium | Material weakness with bounded impact or incomplete assurance | Remediate or obtain explicit, reasoned owner risk acceptance; track |
| Low | Limited impact, workaround exists, no material boundary bypass demonstrated | Track and schedule; document rationale if deferred |
| Informational | Improvement, observation or non-defect | Record; no acceptance block by itself |

## Required dimensions
Severity is not a single model-generated label. Assess impact, exploitability, required privilege, attack preconditions, affected assets, scope, detectability, reversibility, confidence and uncertainty. State the rationale.

## Confidence
- High: directly reproduced or supported by deterministic evidence.
- Medium: credible analysis with incomplete reproduction.
- Low: plausible hypothesis needing validation.

Confidence does not reduce impact. A low-confidence but potentially catastrophic issue may still require investigation and temporary blocking.

## Rules
- Unknown/unverified is not Pass.
- Green CI is not proof of security.
- A finding is not closed merely because code changed; retest the exact remediation SHA.
- Critical/High unresolved findings block.
- AI cannot accept risk or waive required human review.
