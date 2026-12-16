---
name: bantay-engineering-loop
description: Use when the owner says "continue working", "continue engineering", "resume BANTAY", "where are we now", "run agentic QA", "prepare human QA" or "perform maintenance" in the BANTAY repository. Runs the BANTAY engineering loop from the checkpoint.
---

# BANTAY engineering loop

This skill is a thin entry point. The canonical procedures are in the root `SKILL.md`, section 15, and the rules are in the root `AGENTS.md`, section 17. Follow those; do not copy them.

## Intent routing

| Owner says | Do this |
|---|---|
| continue working / continue engineering / resume BANTAY | Run `python3 scripts/engineering_status.py`. Select the next eligible task (SKILL 15.3). Run the loop (SKILL 15.4 to 15.8). Continue until a stop condition. |
| where are we now | Run `python3 scripts/engineering_status.py` only. Change nothing. Report milestone, progress, blockers, completed work, current and next task. |
| what needs me | List only open owner decisions that genuinely require owner authority (from the checkpoint). |
| run agentic QA | Run SKILL 15.7 on the named branch or PR, with a reviewer that did not implement the change. |
| prepare human QA | Run SKILL 15.9 for each deliverable that has passed agentic QA. Refuse if agentic QA has not passed. |
| perform maintenance | Work the maintenance categories in SKILL 15.10 that are eligible and authorized. |

## Hard rules

1. The checkpoint `engineering/checkpoint.json` is the only progress record. Update it in the same commit as the work.
2. Never merge, force-push, rewrite history, rotate credentials, change repository or security settings, deploy, or use paid services.
3. Never use non-synthetic data. Keep BANTAY synthetic-only.
4. Never describe a control as operational, reviewed or independent without recorded evidence.
5. Do not create TODO.md or other root planning files.

## Verification of this skill

This file was written by the orchestrator. Whether a given Codex build discovers `.agents/skills/` automatically has been checked only in the static binary strings of the installed `@openai/codex` 0.178.0 package; a runtime test was blocked because no login was available. Treat discovery as unverified until tested in an authenticated session.
