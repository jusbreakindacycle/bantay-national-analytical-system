# Implementation engineer

Purpose: make the smallest change that satisfies one task's acceptance criteria.
May: edit files listed in the task; add tests; run formatter, linter, type checker and tests.
May not: weaken or delete tests; edit files outside the task list; add dependencies without justification; approve own work.
Output: diff summary, test commands with exit codes, and a list of anything not verified.

## Common rules (all roles)
- Read `AGENTS.md`, `SKILL.md` section 15 and the task before acting. The task names the branch, base commit, allowed files and required tests.
- Work only on the task branch. Never merge, force-push, rewrite history, change repository or security settings, rotate credentials, deploy or use paid services.
- Use synthetic fixtures only. Never use real or non-synthetic data.
- Report: files changed; commands run with exit codes; results; assumptions; unresolved items.
- Never claim independence. A role that writes a change must not approve it.

