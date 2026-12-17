#!/usr/bin/env python3
"""BANTAY engineering orchestrator: a local, file-based, resumable task runner.

What it does
- Reads engineering/checkpoint.json (the task list, dependencies, status).
- Selects the next eligible task: status "ready", authority "executable", and
  every task in "requires" is "done". Tasks are considered in list order.
- Runs a task's "verify" commands (completion "verify") and records the result.
  A passing run marks the task done; a failing run marks it failed and records
  a defect with the log path. The run then continues with independent tasks.
- For completion "agent" tasks it writes a task specification for a delegated
  agent and marks the task "awaiting_agent". It does not do the work itself.
- Records every action in engineering/runtime/journal.jsonl (append-only).
- Supports pause and stop (a control file checked before each task), and
  recovers from an interrupted run (a stale lock file whose process is gone).

What it does NOT do
- It does not write product code, call a language model, or delegate to Codex.
- It does not schedule itself. Run it by hand or from a future scheduler.
- Verify commands come from the checkpoint and run as shell commands in the
  repository. Treat checkpoint edits as code changes (review them in a PR).

Commands
  status                              read-only snapshot
  next                                read-only: next eligible task and why others are not
  continue                            run eligible tasks until none remain, paused, or the run limit
  resume                              clear pause/stop, then continue
  pause | stop                        stop new tasks from starting
  run-agentic-qa TASK [--reviewer-context same-environment|separate-context]
                                      reproduce verify commands from a clean copy of HEAD; record PASS/FAIL
  prepare-human-qa TASK               write the human QA package; refused without a PASS QA record

Exit codes: 0 ok; 1 a verify/QA check failed or a request was invalid; 2 checkpoint unreadable;
3 refused because of pause/stop or another active run.
"""
from __future__ import annotations

import argparse
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import engineering_status as status_mod  # noqa: E402

TASK_STATUSES = {"done", "ready", "awaiting_agent", "failed", "blocked"}
TASK_AUTHORITY = {"executable", "needs-authorization", "blocked"}
TASK_COMPLETION = {"verify", "agent", "none"}
MAX_TASKS_PER_RUN = 10
VERIFY_TIMEOUT_SECONDS = 900
EXIT_OK, EXIT_FAIL, EXIT_BAD_CHECKPOINT, EXIT_REFUSED = 0, 1, 2, 3


class Refused(Exception):
    """A request that must not run now (paused, stopped, or another run is active)."""


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------- checkpoint ----------

def checkpoint_path(repo: Path) -> Path:
    return repo / "engineering" / "checkpoint.json"


def load_checkpoint(repo: Path) -> dict:
    return json.loads(checkpoint_path(repo).read_text(encoding="utf-8"))


def save_checkpoint(repo: Path, data: dict) -> None:
    data["updated_utc"] = utc_now()
    path = checkpoint_path(repo)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".checkpoint-", suffix=".json")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2)
        fh.write("\n")
    os.replace(tmp, path)  # atomic on the same filesystem


def validate_tasks(tasks: object) -> list[str]:
    if not isinstance(tasks, list):
        return ["tasks must be a list"]
    errors: list[str] = []
    ids = [t.get("id") for t in tasks if isinstance(t, dict)]
    if len(ids) != len(set(ids)):
        errors.append("task ids must be unique")
    known = set(ids)
    for t in tasks:
        if not isinstance(t, dict):
            errors.append("each task must be an object")
            continue
        tid = t.get("id", "?")
        if t.get("status") not in TASK_STATUSES:
            errors.append(f"{tid}: status must be one of {sorted(TASK_STATUSES)}")
        if t.get("authority") not in TASK_AUTHORITY:
            errors.append(f"{tid}: authority must be one of {sorted(TASK_AUTHORITY)}")
        if t.get("completion") not in TASK_COMPLETION:
            errors.append(f"{tid}: completion must be one of {sorted(TASK_COMPLETION)}")
        if not isinstance(t.get("requires", []), list):
            errors.append(f"{tid}: requires must be a list")
        for dep in t.get("requires", []) if isinstance(t.get("requires"), list) else []:
            if dep not in known:
                errors.append(f"{tid}: requires unknown task {dep}")
        if t.get("completion") == "verify" and not t.get("verify"):
            errors.append(f"{tid}: completion 'verify' needs at least one verify command")
        if t.get("status") == "blocked" and not t.get("blocker_ref"):
            errors.append(f"{tid}: blocked task needs blocker_ref")
    return errors


def by_id(tasks: list[dict]) -> dict[str, dict]:
    return {t["id"]: t for t in tasks}


def next_task(tasks: list[dict]) -> tuple[dict | None, list[str]]:
    """Return (eligible task or None, one reason line per task that was not chosen)."""
    index = by_id(tasks)
    reasons: list[str] = []
    chosen: dict | None = None
    for t in tasks:
        missing = [d for d in t.get("requires", []) if index.get(d, {}).get("status") != "done"]
        if t.get("status") == "done":
            continue
        if chosen is None and t["status"] == "ready" and t["authority"] == "executable" and not missing:
            chosen = t
            continue
        if t["status"] == "blocked" or t["authority"] != "executable":
            reasons.append(f"{t['id']}: {t['status']} ({t['authority']}; blocker {t.get('blocker_ref', 'none')})")
        elif t["status"] == "awaiting_agent":
            reasons.append(f"{t['id']}: awaiting agent work")
        elif t["status"] == "failed":
            reasons.append(f"{t['id']}: failed; needs an engineering fix before it can be set back to ready")
        elif missing:
            reasons.append(f"{t['id']}: waiting for {', '.join(missing)}")
        elif chosen is not None:
            reasons.append(f"{t['id']}: ready, after {chosen['id']}")
    return chosen, reasons


# ---------- runtime state: control, lock, journal ----------

def runtime_dir(repo: Path) -> Path:
    d = repo / "engineering" / "runtime"
    d.mkdir(parents=True, exist_ok=True)
    return d


def read_control(repo: Path) -> str:
    path = repo / "engineering" / "runtime" / "control.json"  # reads never create directories
    if not path.exists():
        return "running"
    try:
        return json.loads(path.read_text(encoding="utf-8")).get("state", "running")
    except (OSError, json.JSONDecodeError):
        return "paused"  # an unreadable control file fails safe: do not start work


def write_control(repo: Path, state: str) -> None:
    path = runtime_dir(repo) / "control.json"
    path.write_text(json.dumps({"state": state, "changed_utc": utc_now()}, indent=2) + "\n", encoding="utf-8")


def journal(repo: Path, event: dict) -> None:
    event = {"utc": utc_now(), **event}
    with (runtime_dir(repo) / "journal.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(event, sort_keys=True) + "\n")


def read_journal(repo: Path, limit: int = 5) -> list[dict]:
    path = repo / "engineering" / "runtime" / "journal.jsonl"  # reads never create directories
    if not path.exists():
        return []
    lines = path.read_text(encoding="utf-8").splitlines()
    out = []
    for line in lines[-limit:]:
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            out.append({"event": "unreadable_journal_line"})
    return out


def pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


class RunLock:
    """A lock file holding the pid of the active run. A lock whose pid is gone is recovered."""

    def __init__(self, repo: Path, command: str):
        self.path = runtime_dir(repo) / "run.lock"
        self.repo = repo
        self.command = command

    def __enter__(self) -> "RunLock":
        if self.path.exists():
            try:
                old = json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                old = {}
            pid = int(old.get("pid", 0) or 0)
            if pid and pid != os.getpid() and pid_alive(pid):
                raise Refused(f"another run is active (pid {pid}, command '{old.get('command')}')")
            journal(self.repo, {"event": "recovered_interrupted_run", "previous_pid": pid,
                                "previous_command": old.get("command"), "previous_started": old.get("started")})
        self.path.write_text(json.dumps({"pid": os.getpid(), "command": self.command, "started": utc_now()}) + "\n",
                             encoding="utf-8")
        return self

    def __exit__(self, *exc: object) -> None:
        try:
            self.path.unlink()
        except FileNotFoundError:
            pass


# ---------- verification ----------

def run_verify(cwd: Path, commands: list[str], log_dir: Path, label: str) -> tuple[bool, list[dict]]:
    """Run commands in order, stop at the first failure. Each command's output goes to a log file."""
    log_dir.mkdir(parents=True, exist_ok=True)
    results: list[dict] = []
    for i, cmd in enumerate(commands, start=1):
        try:
            proc = subprocess.run(cmd, shell=True, cwd=str(cwd), capture_output=True, text=True,
                                  timeout=VERIFY_TIMEOUT_SECONDS)
            code, output = proc.returncode, proc.stdout + proc.stderr
        except subprocess.TimeoutExpired as exc:
            code, output = 124, f"timed out after {VERIFY_TIMEOUT_SECONDS}s\n{exc.stdout or ''}"
        log = log_dir / f"{label}-{i}.log"
        log.write_text(f"$ {cmd}\nexit={code}\n\n{output}", encoding="utf-8")
        results.append({"command": cmd, "exit": code, "log": str(log)})
        if code != 0:
            break
    return all(r["exit"] == 0 for r in results) and len(results) == len(commands), results


def write_agent_spec(repo: Path, task: dict) -> Path:
    spec_dir = runtime_dir(repo) / "specs"
    spec_dir.mkdir(parents=True, exist_ok=True)
    path = spec_dir / f"{task['id']}.md"
    lines = [
        f"# Task specification: {task['id']} {task['title']}",
        "",
        f"Requirement: {task.get('requirement', 'not stated')}",
        f"Requires done: {', '.join(task.get('requires', [])) or 'nothing'}",
        "",
        "Scope: implement only this task. Do not merge, force-push, change repository settings, rotate credentials,",
        "deploy, use paid services, or use non-synthetic data.",
        "Work on a dedicated branch and open or update a draft pull request.",
        "Report: files changed, commands run with exit codes, results, assumptions, unresolved items.",
        "The implementer must not approve its own work; agentic QA runs in a separate context afterwards.",
        "",
        "Known limitations recorded for this task:",
        *([f"- {x}" for x in task.get("limitations", [])] or ["- none recorded"]),
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


# ---------- commands ----------

def cmd_status(repo: Path, args: argparse.Namespace) -> int:
    data = load_checkpoint(repo)
    errors = status_mod.validate_checkpoint(data) + validate_tasks(data.get("tasks", []))
    tasks = data.get("tasks", [])
    counts: dict[str, int] = {}
    for t in tasks:
        counts[t.get("status", "?")] = counts.get(t.get("status", "?"), 0) + 1
    nxt, reasons = next_task(tasks)
    print("== Project status (read-only) ==")
    print(f"Milestone : {data.get('milestone')}")
    print(f"Control   : {read_control(repo)}")
    print(f"Tasks     : " + ", ".join(f"{k}={v}" for k, v in sorted(counts.items())))
    print(f"Next      : {nxt['id'] + ' ' + nxt['title'] if nxt else 'none eligible'}")
    print(f"Defects   : {len(data.get('defects', []))} recorded")
    open_dec = [d for d in data.get("owner_decisions", []) if d.get("status") == "open"]
    print(f"Owner decisions open: {len(open_dec)}")
    if errors:
        print("Checkpoint errors:")
        for e in errors:
            print(f"  - {e}")
    lock = repo / "engineering" / "runtime" / "run.lock"
    print(f"Active run: {'lock file present' if lock.exists() else 'none'}")
    recent = read_journal(repo)
    if recent:
        print("Last journal entries:")
        for e in recent:
            print(f"  {e.get('utc')} {e.get('event')} {e.get('task', '')}".rstrip())
    return EXIT_BAD_CHECKPOINT if errors else EXIT_OK


def cmd_next(repo: Path, args: argparse.Namespace) -> int:
    tasks = load_checkpoint(repo).get("tasks", [])
    nxt, reasons = next_task(tasks)
    print(f"Next eligible: {nxt['id'] + ' ' + nxt['title'] if nxt else 'none'}")
    for r in reasons:
        print(f"  not chosen - {r}")
    return EXIT_OK


def cmd_continue(repo: Path, args: argparse.Namespace) -> int:
    state = read_control(repo)
    if state != "running":
        print(f"Refused: control state is '{state}'. Use 'resume' to continue.")
        return EXIT_REFUSED
    with RunLock(repo, "continue"):
        journal(repo, {"event": "run_started"})
        data = load_checkpoint(repo)
        errors = validate_tasks(data.get("tasks", []))
        if errors:
            journal(repo, {"event": "run_refused_invalid_checkpoint", "errors": errors})
            print("Refused: invalid task list:", *errors, sep="\n  - ")
            return EXIT_BAD_CHECKPOINT
        exit_code = EXIT_OK
        processed = 0
        while processed < MAX_TASKS_PER_RUN:
            if read_control(repo) != "running":
                journal(repo, {"event": "run_stopped_by_control"})
                print("Stopped: control changed to pause or stop.")
                break
            data = load_checkpoint(repo)
            task, _ = next_task(data["tasks"])
            if task is None:
                journal(repo, {"event": "no_eligible_task"})
                print("No eligible task remains.")
                break
            processed += 1
            if task["completion"] == "agent":
                spec = write_agent_spec(repo, task)
                task["status"] = "awaiting_agent"
                save_checkpoint(repo, data)
                journal(repo, {"event": "delegation_required", "task": task["id"], "spec": str(spec)})
                print(f"{task['id']}: delegation required. Specification: {spec}")
                continue
            log_dir = runtime_dir(repo) / "logs" / f"{task['id']}-{utc_now().replace(':', '')}"
            ok, results = run_verify(repo, task["verify"], log_dir, task["id"])
            if ok:
                task["status"] = "done"
                evidence = "; ".join(f"{r['command']} -> exit {r['exit']}" for r in results)
                data.setdefault("completed", []).append(
                    {"id": task["id"], "summary": task["title"], "evidence": evidence,
                     "logs": str(log_dir.relative_to(repo))})
                save_checkpoint(repo, data)
                journal(repo, {"event": "task_done", "task": task["id"], "logs": str(log_dir.relative_to(repo))})
                print(f"{task['id']}: done. Logs: {log_dir}")
            else:
                failed = results[-1]
                task["status"] = "failed"
                data.setdefault("defects", []).append({
                    "task": task["id"], "command": failed["command"], "exit": failed["exit"],
                    "log": failed["log"], "detected_utc": utc_now()})
                save_checkpoint(repo, data)
                journal(repo, {"event": "task_failed", "task": task["id"], "command": failed["command"],
                               "exit": failed["exit"], "log": failed["log"]})
                print(f"{task['id']}: FAILED (exit {failed['exit']}). Log: {failed['log']}")
                exit_code = EXIT_FAIL
        else:
            journal(repo, {"event": "run_limit_reached", "limit": MAX_TASKS_PER_RUN})
            print(f"Run limit of {MAX_TASKS_PER_RUN} tasks reached; resume to continue.")
        journal(repo, {"event": "run_finished", "tasks_processed": processed, "exit": exit_code})
        return exit_code


def cmd_pause_stop(repo: Path, args: argparse.Namespace) -> int:
    state = "paused" if args.command == "pause" else "stopped"
    write_control(repo, state)
    journal(repo, {"event": f"control_{state}"})
    print(f"Control set to {state}. No new task will start; a running task finishes first.")
    return EXIT_OK


def cmd_resume(repo: Path, args: argparse.Namespace) -> int:
    write_control(repo, "running")
    journal(repo, {"event": "control_running"})
    return cmd_continue(repo, args)


def cmd_qa(repo: Path, args: argparse.Namespace) -> int:
    data = load_checkpoint(repo)
    task = by_id(data.get("tasks", [])).get(args.task)
    if task is None:
        print(f"Unknown task {args.task}")
        return EXIT_FAIL
    if task["completion"] != "verify":
        print(f"{args.task} has no verify commands; mechanical QA cannot check it.")
        return EXIT_FAIL
    head = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True,
                          check=False).stdout.strip()
    if not head:
        print("Cannot QA: repository has no commit.")
        return EXIT_FAIL
    dirty = subprocess.run(["git", "-C", str(repo), "status", "--porcelain"], capture_output=True, text=True,
                           check=False).stdout.strip() != ""
    extract = runtime_dir(repo) / "qa" / f"{args.task}-{head[:12]}"
    if extract.exists():
        shutil.rmtree(extract)
    extract.mkdir(parents=True)
    archive = subprocess.run(f"git -C {shlex.quote(str(repo))} archive HEAD | tar -x -C {shlex.quote(str(extract))}",
                             shell=True, capture_output=True, text=True, check=False)
    if archive.returncode != 0:
        print(f"Cannot extract HEAD for QA: {archive.stderr.strip()[:200]}")
        return EXIT_FAIL
    findings: list[str] = []
    ok, results = run_verify(extract, task["verify"], runtime_dir(repo) / "qa-logs" / args.task, f"qa-{args.task}")
    if not ok:
        failed = results[-1]
        findings.append(f"verify command failed on clean copy of HEAD: '{failed['command']}' exit {failed['exit']} ({failed['log']})")
    schema_errors = status_mod.validate_checkpoint(json.loads((extract / "engineering" / "checkpoint.json").read_text(encoding="utf-8")))
    if schema_errors:
        findings.append(f"committed checkpoint is invalid: {schema_errors[0]}")
    if task["status"] == "done" and not any(c.get("id") == task["id"] for c in data.get("completed", [])):
        findings.append("task is marked done but has no completed record with evidence")
    if dirty:
        findings.append("working tree has uncommitted changes; QA examined the committed HEAD only")
    result = "PASS" if not any(f for f in findings if "uncommitted" not in f) else "FAIL"
    qa_entries = data.setdefault("agentic_qa", [])
    entry = {
        "id": f"QA-{len(qa_entries) + 1:02d}",
        "subject": f"{args.task} at {head[:12]}",
        "reviewer_context": args.reviewer_context,
        "independence_claimed": False,
        "result": result,
        "findings": findings,
        "reviewer": "orchestrator mechanical QA (reproduces verify commands; no language-model judgment)",
        "limitations": ["does not assess design, semantics or security beyond the verify commands"],
        "recorded_utc": utc_now(),
    }
    qa_entries.append(entry)
    save_checkpoint(repo, data)
    journal(repo, {"event": "qa_recorded", "task": args.task, "result": result, "id": entry["id"]})
    print(f"{entry['id']} {args.task}: {result} ({args.reviewer_context})")
    for f in findings:
        print(f"  - {f}")
    return EXIT_OK if result == "PASS" else EXIT_FAIL


def cmd_human_qa(repo: Path, args: argparse.Namespace) -> int:
    data = load_checkpoint(repo)
    task = by_id(data.get("tasks", [])).get(args.task)
    if task is None:
        print(f"Unknown task {args.task}")
        return EXIT_FAIL
    if task["status"] != "done":
        print(f"Refused: {args.task} is '{task['status']}', not done.")
        return EXIT_FAIL
    qa = [q for q in data.get("agentic_qa", []) if str(q.get("subject", "")).startswith(args.task + " ")]
    if not qa or qa[-1].get("result") != "PASS":
        print(f"Refused: no PASS agentic QA record for {args.task}. Run run-agentic-qa first.")
        return EXIT_FAIL
    last = qa[-1]
    lines = [
        f"# Human QA package: {task['id']} {task['title']}",
        "",
        "Automated QA is not human approval. This package is for your practical check. It is not formal independent review.",
        "",
        "## 1. Requirement",
        f"{task.get('requirement', 'not stated')}",
        "",
        "## 2. Implemented capability",
        f"Status: {task['status']}. Completed record: " + next(
            (c.get("evidence", "") for c in data.get("completed", []) if c.get("id") == task["id"]), "none"),
        "",
        "## 3. Automated tests and results",
        *([f"- `{c}`" for c in task.get("verify", [])] or ["- none (no automated verification for this task)"]),
        "",
        "## 4. Agentic QA",
        f"{last['id']}: {last['result']} with reviewer context '{last['reviewer_context']}'. Independence claimed: no.",
        *([f"- finding: {f}" for f in last.get("findings", [])] or ["- no findings from mechanical QA"]),
        "",
        "## 5. Known limitations and residual risks",
        *([f"- {x}" for x in task.get("limitations", [])] or ["- none recorded"]),
        "",
        "## 6. Deployment readiness",
        "Not assessed. There is no deployment target; hosting is an open owner decision (D-08).",
        "",
        "## 7. Manual testing steps (non-developer)",
        *([f"{i}. {s}" for i, s in enumerate(task.get("manual_steps", []), start=1)] or ["No manual steps were defined for this task."]),
        "",
        "## 8. Pass and fail",
        "Pass: every manual step matches its expected result. Fail: any step does not, or an automated check is red.",
        "",
        "## 9. Unresolved owner decisions",
        *[f"- {d['id']}: {d['question']}" for d in data.get("owner_decisions", []) if d.get("status") == "open"],
        "",
        "## 10. Reporting a defect",
        "Give the task id, the step number, what you expected, what you saw, and a screenshot or the log path.",
    ]
    out = runtime_dir(repo) / "human-qa"
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"{task['id']}.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    journal(repo, {"event": "human_qa_prepared", "task": task["id"], "path": str(path)})
    print(f"Human QA package written: {path}")
    return EXIT_OK


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="BANTAY engineering orchestrator")
    p.add_argument("--repo", default=str(Path(__file__).resolve().parents[1]), help="repository root")
    sub = p.add_subparsers(dest="command", required=True)
    for name in ("status", "next", "continue", "resume", "pause", "stop"):
        sub.add_parser(name)
    qa = sub.add_parser("run-agentic-qa")
    qa.add_argument("task")
    qa.add_argument("--reviewer-context", default="same-environment",
                    choices=["same-environment", "separate-context"])
    hq = sub.add_parser("prepare-human-qa")
    hq.add_argument("task")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    repo = Path(args.repo).resolve()
    if not checkpoint_path(repo).exists():
        print(f"No checkpoint at {checkpoint_path(repo)}")
        return EXIT_BAD_CHECKPOINT
    handlers = {
        "status": cmd_status, "next": cmd_next, "continue": cmd_continue, "resume": cmd_resume,
        "pause": cmd_pause_stop, "stop": cmd_pause_stop,
        "run-agentic-qa": cmd_qa, "prepare-human-qa": cmd_human_qa,
    }
    try:
        if args.command in ("run-agentic-qa", "prepare-human-qa"):
            with RunLock(repo, args.command):
                return handlers[args.command](repo, args)
        return handlers[args.command](repo, args)
    except Refused as exc:
        print(f"Refused: {exc}")
        return EXIT_REFUSED
    except (json.JSONDecodeError, KeyError, OSError) as exc:
        print(f"Cannot read or write the checkpoint: {exc}")
        return EXIT_BAD_CHECKPOINT


if __name__ == "__main__":
    sys.exit(main())
