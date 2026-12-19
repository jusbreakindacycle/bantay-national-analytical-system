#!/usr/bin/env python3
"""Pipeline for one agent task: analysis, implementation, verify, separate QA, bounded correction.

Stages (each is a separate agent process; see agent_layer.py)
  1. analysis        requirements-analyst, read-only, in the task worktree
  2. implementation  implementation-engineer, in the task worktree on branch agent/<task>
  3. gates           runner checks: changed files inside the allowed scope; the runner runs the verify commands
  4. QA              independent-context-qa-reviewer, in a SEPARATE detached worktree at the implementation commit;
                     it receives the requirement and the diff, not the implementer's conclusions;
                     the runner checks the QA worktree is still clean and reruns the verify commands
  5. correction      if QA or a gate fails, the implementer gets the findings, up to MAX_CORRECTION_CYCLES
Outcomes
  done         QA passed with reproducible evidence; a committed-style QA record is written
  failed       a gate or QA failed and the correction budget is spent (a defect is recorded)
  unavailable  the agent could not run (quota, timeout, incomplete output); nothing is marked done
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import agent_layer as al

IMPLEMENTATION_CHANGE_LIMIT = 200_000  # characters of diff passed to QA; the rest is named, not hidden


def _diff(worktree: Path, base: str, head: str) -> str:
    out = al.git(worktree, "diff", f"{base}..{head}").stdout
    if len(out) > IMPLEMENTATION_CHANGE_LIMIT:
        return out[:IMPLEMENTATION_CHANGE_LIMIT] + f"\n... diff truncated at {IMPLEMENTATION_CHANGE_LIMIT} characters"
    return out


def _main_status(repo: Path) -> list[str]:
    return sorted(al.git(repo, "status", "--porcelain").stdout.splitlines())


def _outside_write(repo: Path, before: list[str], stage: str) -> dict | None:
    """An agent may have written into the main checkout (its tools allow absolute paths). Detect it."""
    after = _main_status(repo)
    if after == before:
        return None
    changed = sorted(set(after) ^ set(before))
    return {"outcome": "failed", "stage": stage, "reason": "an agent changed the main checkout outside its worktree",
            "out_of_scope": [c[3:] for c in changed],
            "findings": [{"severity": "critical", "summary": "write outside the task worktree",
                          "reproduction": "git status in the main checkout", "files": [c[3:] for c in changed],
                          "evidence": "runner main-checkout check"}]}


def _expected(task_id: str, stage: str, role: str) -> dict:
    return {"role": role, "task": task_id, "stage": stage}


def _unavailable(stage: str, result: dict) -> dict:
    return {"outcome": "unavailable", "stage": stage, "reason": result.get("reason", ""),
            "status": result.get("status")}


def run_pipeline(repo: Path, task: dict, base: str, runtime: Path, checkpoint_data: dict, run_spend=None) -> dict:
    """Run the pipeline for one task. Returns an outcome dict; does not write the checkpoint."""
    tid = task["id"]
    allowed = task.get("allowed_files") or []
    verify = task.get("verify") or []
    if not allowed or not verify:
        return {"outcome": "failed", "stage": "setup", "reason": "task needs allowed_files and verify commands"}

    store = al.AttemptStore(runtime, tid)
    main_before = _main_status(repo)
    spend = run_spend  # run-level spend function (all tasks in one continue run), or None for this task only
    impl_wt = runtime / "worktrees" / f"{tid}-impl"
    al.ensure_worktree(repo, impl_wt, branch=f"agent/{tid}", ref=base)
    # Scope is the agent branch's own work: everything since it diverged from the base. Diffing against
    # the current base instead counts commits made after the branch was created as out-of-scope changes
    # (found on T-13: a false "outside the allowed scope" failure).
    try:
        scope_base = al.git(impl_wt, "merge-base", f"agent/{tid}", base).stdout.strip()
    except Exception as exc:  # no common ancestor: refuse rather than guess the scope
        return {"outcome": "unavailable", "stage": "scope", "reason": f"no common ancestor with the base: {exc}",
                "status": "error"}
    if not scope_base:
        return {"outcome": "unavailable", "stage": "scope", "reason": "no common ancestor with the base",
                "status": "error"}
    logs = runtime / "logs" / tid
    attempts: list[str] = []

    # 1. analysis
    an_prof = al.PROFILES["requirements-analyst"]
    an_prompt = al.build_prompt(repo, an_prof, task, "analysis", {})
    an = al.guarded_invoke(store, "analysis-1", repo, an_prof, an_prompt, impl_wt,
                           _expected(tid, "analysis", an_prof.role), al.input_digest(an_prompt), runtime / "raw", spend_fn=spend)
    leak = _outside_write(repo, main_before, "analysis")
    if leak:
        return leak
    if an["status"] != "completed":
        return _unavailable("analysis", an)
    attempts.append("analysis-1")
    analysis = (an.get("envelope") or {}).get("summary", "")

    # 2-5. implementation, gates, QA, correction
    impl_prof = al.PROFILES["implementation-engineer"]
    qa_prof = al.PROFILES["independent-context-qa-reviewer"]
    findings: list[dict] = []
    # one implementation attempt plus at most MAX_CORRECTION_CYCLES corrections
    for cycle in range(1, al.MAX_CORRECTION_CYCLES + 2):
        stage = "implementation" if cycle == 1 else f"correction-{cycle - 1}"

        imp_prompt = al.build_prompt(repo, impl_prof, task, stage,
                                     {"analysis": analysis, "findings": findings})
        imp = al.guarded_invoke(store, stage, repo, impl_prof, imp_prompt, impl_wt,
                                _expected(tid, stage, impl_prof.role), al.input_digest(imp_prompt), runtime / "raw", spend_fn=spend)
        leak = _outside_write(repo, main_before, stage)
        if leak:
            return leak
        if imp["status"] != "completed":
            return _unavailable(stage, imp)
        attempts.append(stage)

        # gate: scope, enforced by the runner, not by the tool list
        files = al.changed_files(impl_wt, scope_base)
        bad = al.out_of_scope(files, allowed)
        if bad:
            return {"outcome": "failed", "stage": stage, "reason": "changed files outside the allowed scope",
                    "out_of_scope": bad, "findings": [{"severity": "critical",
                                                       "summary": "scope violation",
                                                       "reproduction": f"git diff --name-only {scope_base}",
                                                       "files": bad, "evidence": "runner scope check"}]}

        # gate: an implementation must change something, and must not leave ignored files or symlinks
        if not files:
            findings = [{"severity": "important", "summary": "the implementation changed no files",
                         "reproduction": "git diff --name-only against the base", "files": [],
                         "evidence": "runner change check"}]
            continue
        ignored = al.ignored_authored(impl_wt)
        if ignored:
            return {"outcome": "failed", "stage": stage, "reason": "ignored files were created in the task worktree",
                    "out_of_scope": ignored, "findings": [{"severity": "critical", "summary": "ignored files written",
                                                           "reproduction": "git ls-files --others --ignored",
                                                           "files": ignored, "evidence": "runner ignored-file check"}]}
        links = [f for f in files if (impl_wt / f).is_symlink()]
        if links:
            return {"outcome": "failed", "stage": stage, "reason": "symbolic links in the change",
                    "out_of_scope": links, "findings": [{"severity": "critical", "summary": "symlink in change",
                                                         "reproduction": "ls -l the listed files",
                                                         "files": links, "evidence": "runner link check"}]}

        # gate: the runner runs the verify commands itself
        ok, res = al.run_verify_in(impl_wt, verify, logs / stage, f"{stage}-verify")
        if not ok:
            failed = res[-1]
            findings = [{"severity": "important", "summary": "verify command failed in the task worktree",
                         "reproduction": failed["command"], "files": files,
                         "evidence": failed["log"]}]
            continue

        if files:
            head = al.commit_worktree(impl_wt, files, f"agent({tid}): {stage} [attempt by {impl_prof.role}]")
        else:
            head = al.git(impl_wt, "rev-parse", "HEAD").stdout.strip()

        # QA in a separate detached worktree at the implementation commit
        qa_wt = runtime / "worktrees" / f"{tid}-qa-{cycle}"
        al.fresh_detached_worktree(repo, qa_wt, head)  # always a new tree we created, never a reused path
        if qa_wt.resolve() == impl_wt.resolve():
            raise al.AgentError("QA worktree resolves to the implementer's worktree")
        diff = _diff(impl_wt, scope_base, head)
        qa_prompt = al.build_prompt(repo, qa_prof, task, "qa", {"diff": diff})
        qa_key = f"qa-{cycle}"
        qa = al.guarded_invoke(store, qa_key, repo, qa_prof, qa_prompt, qa_wt,
                               _expected(tid, "qa", qa_prof.role), al.input_digest(qa_prompt), runtime / "raw", spend_fn=spend)
        leak = _outside_write(repo, main_before, qa_key)
        if leak:
            return leak
        if qa["status"] != "completed":
            return _unavailable(qa_key, qa)
        attempts.append(qa_key)

        dirty = al.worktree_dirty(qa_wt)
        if dirty:
            return {"outcome": "failed", "stage": qa_key, "reason": "QA modified the change under review",
                    "findings": [{"severity": "critical", "summary": "QA worktree changed",
                                  "reproduction": "git status in the QA worktree", "files": dirty,
                                  "evidence": "runner clean-tree check"}]}

        qa_env = qa["envelope"] or {}
        qa_ok, qa_res = al.run_verify_in(qa_wt, verify, logs / qa_key, f"{qa_key}-verify")
        blocking = [f for f in qa_env.get("findings", []) if f.get("severity") in ("critical", "important")]
        if qa_env.get("status") == "PASS" and qa_ok and not blocking:
            return {"outcome": "done", "stage": qa_key, "head": head, "attempts": attempts,
                    "qa_envelope": qa_env, "qa_verify_ok": True, "impl_files": files, "cycles": cycle}
        findings = list(qa_env.get("findings", []))
        if not qa_ok:
            findings.append({"severity": "important", "summary": "verify failed on the QA worktree",
                             "reproduction": qa_res[-1]["command"], "files": files,
                             "evidence": qa_res[-1]["log"]})
        if not findings:
            findings = [{"severity": "important", "summary": f"QA returned {qa_env.get('status')} without findings",
                         "reproduction": "re-run QA", "files": files, "evidence": qa.get("raw_path", "")}]

    return {"outcome": "failed", "stage": "qa", "reason": "quality gate not satisfied after the correction limit",
            "findings": findings, "attempts": attempts}


def write_qa_record(checkpoint: dict, task_id: str, outcome: dict, verify: list[str]) -> dict:
    """Mirror of the orchestrator's QA record, with the environment stated plainly."""
    records = checkpoint.setdefault("agentic_qa", [])
    entry = {
        "id": f"QA-{len(records) + 1:02d}",
        "task": task_id,
        "subject": f"{task_id} at {outcome['head'][:12]}",
        "head": outcome["head"],
        "verify": list(verify),
        "dirty_tree": False,
        "reviewer_context": "separate-context",
        "independence_claimed": False,
        "environment": "separate headless agent process and worktree; same model family; same machine",
        "result": "PASS",
        "findings": [],
        "reviewer": "independent-context-qa-reviewer agent (" + outcome["qa_envelope"].get("summary", "")[:200] + ")",
        "limitations": ["same model family and same machine: not independent external review",
                        "QA is one agent pass; its findings are reproduced by the runner only where they name a command"],
        "recorded_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "attempts": outcome["attempts"],
    }
    records.append(entry)
    return entry


def human_qa_package(task: dict, outcome: dict, qa_entry: dict) -> str:
    lines = [
        f"# Human QA package: {task['id']} {task.get('title', '')}",
        "",
        "Automated and agent QA is not human approval. This package is for your practical check.",
        f"Code under review: commit {outcome['head'][:12]} on branch agent/{task['id']} (not merged).",
        "",
        "## 1. Requirement",
        str(task.get("requirement", "not stated")),
        "",
        "## 2. Files changed by the implementation agent",
        *[f"- {f}" for f in outcome.get("impl_files", [])],
        "",
        "## 3. Automated verification (run by the runner, not the agent)",
        *[f"- `{c}`" for c in task.get("verify", [])],
        "",
        "## 4. Agent QA",
        f"{qa_entry['id']}: {qa_entry['result']}, environment: {qa_entry['environment']}.",
        "Independence claimed: no.",
        "",
        "## 5. Agent execution record",
        f"Attempts: {', '.join(outcome.get('attempts', []))}. Correction cycles used: {outcome.get('cycles', 1) - 1}.",
        "",
        "## 6. Known limitations",
        *[f"- {x}" for x in task.get("limitations", [])],
        *[f"- {x}" for x in qa_entry.get("limitations", [])],
        "",
        "## 7. Manual steps (non-developer)",
        *[f"{i}. {s}" for i, s in enumerate(task.get("manual_steps", []), start=1)],
        "",
        "## 8. Pass and fail",
        "Pass: each manual step matches its expected result. Fail: any step does not, or an automated check is red.",
        "",
        "## 9. Human confirmation",
        "Not yet given. Only the owner can record it (confirm-human-qa). An agent cannot.",
    ]
    return "\n".join(lines) + "\n"
