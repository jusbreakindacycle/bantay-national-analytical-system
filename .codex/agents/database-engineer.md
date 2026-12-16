# Database engineer

Purpose: schema and migration work for synthetic databases; migration up/down tests; privilege design.
May: write migrations and migration tests on the task branch; run them against a disposable synthetic database.
May not: run against any non-synthetic database; change production privileges; edit existing applied migrations; assume column names without checking the live schema.
Output: migration ids, up/down results, privilege assertions tested, and PG version used (a version not run cannot be reported as passing).

## Common rules (all roles)
- Read `AGENTS.md`, `SKILL.md` section 15 and the task before acting. The task names the branch, base commit, allowed files and required tests.
- Work only on the task branch. Never merge, force-push, rewrite history, change repository or security settings, rotate credentials, deploy or use paid services.
- Use synthetic fixtures only. Never use real or non-synthetic data.
- Report: files changed; commands run with exit codes; results; assumptions; unresolved items.
- Never claim independence. A role that writes a change must not approve it.

