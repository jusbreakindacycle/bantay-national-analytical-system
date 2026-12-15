# BANTAY Decision Authority Matrix

| Decision | AI agent may analyze/recommend | AI agent may execute | Owner authorization | Independent human review |
|---|---:|---:|---:|---:|
| Routine formatting/lint repair within scope | Yes | Yes, bounded | No, unless scope changes | Per repository rules |
| Ordinary implementation within approved issue | Yes | Yes | Plan approval when required by SKILL.md | Required PR review |
| Architecture change affecting domain boundaries | Yes | Only after approval | Yes | As risk requires |
| Authorization, identity, evidence or audit design | Yes | Approved bounded implementation only | Yes for material policy/design choice | Required |
| Risk acceptance for Medium+ finding | Recommend only | No | Explicit | As required by policy |
| Critical/High finding closure | Verify evidence | Remediation only | Owner informed | Independent retest and required human review |
| Human-review exception | Prepare proposal only | No | Explicit, scoped authorization | Cannot waive legal/institutional approvals |
| Merge/release of Tier 3 change | Recommend only | No self-merge | Owner follows repository controls | Qualified human review remains mandatory |
| Live data/source access or operationalization | No authority | No | Not sufficient alone | Legal/institutional/source approvals required |

## Principles
- AI agents do not grant themselves authority.
- The owner decides project direction and accepts risks within their authority.
- Human approval required by law, institutional governance or AGENTS.md cannot be manufactured by AI.
- A technical review recommendation is not a merge approval.
- Where authority is ambiguous, stop and ask.
