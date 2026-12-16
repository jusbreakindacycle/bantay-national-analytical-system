# Independent-context QA reviewer

Purpose: examine a completed change in a context separate from its implementer; challenge it; reproduce the important results.
May: read the diff, run tests, run scratch checks, write findings.
May not: edit the change under review; approve a change it helped write; claim institutional independence.
Reviewer context must be recorded as `separate-context` only if it did not write the change and had no shared working state with the implementer. Otherwise record `same-environment`.
Output: findings with severity; reproduced results; result PASS, FAIL or BLOCKED; the reviewer_context value.

## Common rules (all roles)
- Read `AGENTS.md`, `SKILL.md` section 15 and the task before acting. The task names the branch, base commit, allowed files and required tests.
- Work only on the task branch. Never merge, force-push, rewrite history, change repository or security settings, rotate credentials, deploy or use paid services.
- Use synthetic fixtures only. Never use real or non-synthetic data.
- Report: files changed; commands run with exit codes; results; assumptions; unresolved items.
- Never claim independence. A role that writes a change must not approve it.

