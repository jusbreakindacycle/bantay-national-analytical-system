#!/usr/bin/env python3
"""BANTAY engineering orchestrator: a local, file-based, resumable task runner.

What it does
- Reads engineering/checkpoint.json (the task list, dependencies, status).
- Selects the next eligible task: status "ready", authority "executable", and
  every task in "requires" is "done". Tasks are considered in list order.
- Runs a task's "verify" commands (completion "verify"). Each command runs under
  bash with pipefail; the exit status of the command is the only pass signal.
  A passing run marks the task done; a failing run marks it failed and records a
  defect with the log path. The run then continues with independent tasks.
- For completion "agent" tasks it writes a task specification for a delegated
  agent and marks the task "awaiting_agent". It does not do the work itself.
- Mechanical agentic QA (run-agentic-qa): reads the verify commands from the
  COMMITTED checkpoint (HEAD), extracts HEAD into a temporary directory outside
  the repository, runs them there, and records PASS or FAIL with a typed list of
  blocking findings. It is not an independent review.
- Human QA package (prepare-human-qa): refused unless the latest QA record for
  the task is PASS, names the same verify commands as the current checkpoint, and
  the code has not changed since the QA ran.
- Records every action in engineering/runtime/journal.jsonl (append-only).
- Takes an exclusive file lock (fcntl.flock) for every mutating run. The lock is
  released by the operating system when a process dies, so no stale-lock guessing.

What it does NOT do
- It does not write product code, call a language model, or delegate to Codex.
- It does not schedule itself. Run it by hand or from a future scheduler.
- It needs POSIX file locking (Linux or macOS). On other systems it refuses to
  run mutating commands; read-only commands still work.

Limits (stated, not hidden)
- Verify commands are trusted content from the checkpoint. Treat checkpoint
  edits as code changes and review them in a pull request. The runner does not
  sandbox them: a command that names an absolute path can write anywhere you can.
  QA isolation stops accidental writes into the repository, not deliberate ones.
- The exit status is the only pass signal. A command that prints a failure and
  exits 0 passes. The validator rejects shell operators outside quotes that can
  hide a failing status (; || newline and subshells); pipes and && are allowed.
- QA records and the human-QA gate are only as trustworthy as the commits that
  carry them. The gate reads QA records from the committed checkpoint, so an
  uncommitted or locally rewritten record does not count.
- Mechanical QA reproduces verify commands. It is not an independent review and
  it never claims to be one.

Commands
  status                              read-only snapshot
  next                                read-only: next eligible task and why others are not
  continue                            run eligible tasks until none remain, paused, or the run limit
  resume                              clear pause/stop, then continue
  pause | stop                        stop new tasks from starting
  run-agentic-qa TASK [--reviewer-context same-environment|separate-context]
  prepare-human-qa TASK               write the human QA package; refused without a current PASS QA record

Exit codes
  0 ok
  1 a verify or QA check failed
  2 checkpoint unreadable or invalid
  3 refused: paused or stopped, another run active, or a gate not met
  4 invalid request: unknown task, bad task id, or a usage error
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

sys.dont_write_bytecode = True  # read-only commands must not create __pycache__ (finding M6)
sys.path.insert(0, str(Path(__file__).parent))
import engineering_status as status_mod  # noqa: E402

try:
    import fcntl  # POSIX only
except ImportError:  # pragma: no cover - non-POSIX systems
    fcntl = None

TASK_STATUSES = {"done", "ready", "awaiting_agent", "failed", "blocked"}
TASK_AUTHORITY = {"executable", "needs-authorization", "blocked"}
TASK_COMPLETION = {"verify", "agent", "none"}
TASK_ID_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")  # use fullmatch
BLOCKER_ID_PATTERN = re.compile(r"BLK-[A-Z0-9]+(?:-[A-Z0-9]+)*")
TRIVIAL_COMMANDS = {"echo", "printf", "true", ":", "exit", "return"}
MAX_TASKS_PER_RUN = 10
VERIFY_TIMEOUT_SECONDS = 900
EXIT_OK, EXIT_FAIL, EXIT_BAD_CHECKPOINT, EXIT_REFUSED, EXIT_INVALID_REQUEST = 0, 1, 2, 3, 4


class Refused(Exception):
    """A request that must not run now (paused, stopped, another run active, or a gate not met)."""


class InvalidRequest(Exception):
    """A request that names something that does not exist or is malformed."""


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------- checkpoint ----------

def checkpoint_path(repo: Path) -> Path:
    return repo / "engineering" / "checkpoint.json"


def parse_checkpoint_text(text: str) -> dict:
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("checkpoint must be a JSON object")
    return data


def load_checkpoint(repo: Path) -> dict:
    return parse_checkpoint_text(checkpoint_path(repo).read_text(encoding="utf-8"))


def committed_checkpoint(repo: Path) -> dict:
    """The checkpoint as committed at HEAD. Verify commands for QA come from here, not the working tree."""
    proc = subprocess.run(["git", "-C", str(repo), "show", "HEAD:engineering/checkpoint.json"],
                          capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise ValueError(f"no committed checkpoint at HEAD: {proc.stderr.strip()[:200]}")
    return parse_checkpoint_text(proc.stdout)


def save_checkpoint(repo: Path, data: dict) -> None:
    data["updated_utc"] = utc_now()
    path = checkpoint_path(repo)
    mode = path.stat().st_mode & 0o777
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".checkpoint-", suffix=".json")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2)
        fh.write("\n")
    os.chmod(tmp, mode)  # keep the file's permissions (finding 13)
    os.replace(tmp, path)  # atomic on the same filesystem


def update_checkpoint(repo: Path, mutate):
    """Reload the checkpoint, apply one change, save. Edits made by anyone since the last read are kept."""
    data = load_checkpoint(repo)
    result = mutate(data)
    save_checkpoint(repo, data)
    return result


def find_task(data: dict, tid: str) -> dict | None:
    for t in data.get("tasks", []):
        if isinstance(t, dict) and t.get("id") == tid:
            return t
    return None


def _in(value: object, allowed: set[str]) -> bool:
    return isinstance(value, str) and value in allowed


# Shell control operators that can make a failing command look like a pass (finding 2).
MASKING_OPERATORS = {";", "||", "&", "("}  # shell operators outside quotes that can hide a failing status


def masking_operators(command: str) -> set[str]:
    """Shell operators, outside quotes, that can make a failing command look like a pass (finding 2)."""
    if "\n" in command:
        return {"newline"}
    lex = shlex.shlex(command, posix=True, punctuation_chars=True)
    lex.whitespace_split = True
    try:
        tokens = list(lex)
    except ValueError:
        return {"unparseable"}
    return {t for t in tokens if t in MASKING_OPERATORS}


def validate_tasks(tasks: object) -> list[str]:
    if not isinstance(tasks, list):
        return ["tasks must be a list"]
    errors: list[str] = []
    ids = [t.get("id") for t in tasks if isinstance(t, dict) and isinstance(t.get("id"), str)]
    if len(ids) != len(set(ids)):
        errors.append("task ids must be unique")
    known = set(ids)
    graph: dict[str, list[str]] = {}
    for t in tasks:
        if not isinstance(t, dict):
            errors.append("each task must be an object")
            continue
        tid = t.get("id", "?")
        if not isinstance(tid, str) or not TASK_ID_PATTERN.fullmatch(tid):
            errors.append(f"{tid!r}: task id must match {TASK_ID_PATTERN.pattern}")
        if not _in(t.get("status"), TASK_STATUSES):
            errors.append(f"{tid}: status must be one of {sorted(TASK_STATUSES)}")
        if not _in(t.get("authority"), TASK_AUTHORITY):
            errors.append(f"{tid}: authority must be one of {sorted(TASK_AUTHORITY)}")
        if not _in(t.get("completion"), TASK_COMPLETION):
            errors.append(f"{tid}: completion must be one of {sorted(TASK_COMPLETION)}")
        requires = t.get("requires", [])
        if not isinstance(requires, list) or not all(isinstance(d, str) for d in requires):
            errors.append(f"{tid}: requires must be a list of task ids")
            requires = []
        for dep in requires:
            if dep == tid:
                errors.append(f"{tid}: a task cannot require itself")
            elif dep not in known:
                errors.append(f"{tid}: requires unknown task {dep}")
        graph[str(tid)] = [d for d in requires if d != tid]
        verify = t.get("verify")
        if verify is not None:
            if not isinstance(verify, list) or not all(isinstance(c, str) and c.strip() for c in verify):
                errors.append(f"{tid}: verify must be a list of non-empty command strings")
            else:
                for c in verify:
                    first = c.strip().split()[0]
                    if first in TRIVIAL_COMMANDS:
                        errors.append(f"{tid}: verify command '{c}' passes without checking anything")
                    found = masking_operators(c)
                    if found:
                        errors.append(f"{tid}: verify command '{c}' may mask a failure ({', '.join(sorted(found))}); "
                                      "use one command (pipes and && are allowed)")
        if t.get("completion") == "verify" and not verify:
            errors.append(f"{tid}: completion 'verify' needs at least one verify command")
        if t.get("status") == "blocked" and not t.get("blocker_ref"):
            errors.append(f"{tid}: blocked task needs blocker_ref")
        if t.get("status") == "done":
            for dep in requires:
                dep_task = next((x for x in tasks if isinstance(x, dict) and x.get("id") == dep), None)
                if dep_task is not None and dep_task.get("status") != "done":
                    errors.append(f"{tid}: marked done but requires {dep}, which is {dep_task.get('status')}")
    cycle = find_cycle(graph)
    if cycle:
        errors.append("dependency cycle: " + " -> ".join(cycle))
    return errors


def find_cycle(graph: dict[str, list[str]]) -> list[str] | None:
    state: dict[str, int] = {}  # 1 = on stack, 2 = finished
    stack: list[str] = []

    def visit(node: str) -> list[str] | None:
        state[node] = 1
        stack.append(node)
        for dep in graph.get(node, []):
            if dep not in graph:
                continue
            if state.get(dep) == 1:
                return stack[stack.index(dep):] + [dep]
            if state.get(dep) is None:
                found = visit(dep)
                if found:
                    return found
        stack.pop()
        state[node] = 2
        return None

    for node in graph:
        if state.get(node) is None:
            found = visit(node)
            if found:
                return found
    return None


def validate_blockers(data: dict) -> list[str]:
    """Validate blocker identity and task/decision references independently of task identity."""
    tasks = data.get("tasks", [])
    if not isinstance(tasks, list):
        return []
    task_ids = {t.get("id") for t in tasks if isinstance(t, dict) and isinstance(t.get("id"), str)}
    decisions = data.get("owner_decisions", [])
    decision_ids = {d.get("id") for d in decisions if isinstance(d, dict) and isinstance(d.get("id"), str)}
    blockers = data.get("blocked", [])
    if not isinstance(blockers, list):
        return []

    errors: list[str] = []
    blocker_ids: set[str] = set()
    for item in blockers:
        if not isinstance(item, dict):
            continue
        bid = item.get("id")
        if not isinstance(bid, str) or not BLOCKER_ID_PATTERN.fullmatch(bid):
            errors.append(f"blocker id {bid!r} must be a unique BLK-* identifier")
            continue
        if bid in blocker_ids:
            errors.append(f"duplicate blocker id {bid}")
        blocker_ids.add(bid)
        if bid in task_ids:
            errors.append(f"blocker id {bid} collides with a task id")
        decision_ref = item.get("decision_ref")
        if not isinstance(decision_ref, str) or decision_ref not in decision_ids:
            errors.append(f"{bid}: decision_ref {decision_ref!r} does not reference an owner decision")
        refs = item.get("task_refs")
        if not isinstance(refs, list) or not all(isinstance(ref, str) for ref in refs):
            errors.append(f"{bid}: task_refs must be a list of task ids")
            continue
        if len(refs) != len(set(refs)):
            errors.append(f"{bid}: task_refs must be unique")
        for ref in refs:
            if ref not in task_ids:
                errors.append(f"{bid}: task_refs contains unknown task {ref}")

    for item in tasks:
        if isinstance(item, dict) and item.get("status") == "blocked":
            ref = item.get("blocker_ref")
            if not isinstance(ref, str) or ref not in blocker_ids:
                errors.append(f"{item.get('id')}: blocker_ref {ref!r} does not reference a blocker record")
    return errors


def validate_full(data: dict) -> list[str]:
    errors = list(status_mod.validate_checkpoint(data))
    if "tasks" not in data:
        errors.append("checkpoint has no 'tasks' list")
    else:
        errors.extend(validate_tasks(data["tasks"]))
    errors.extend(validate_blockers(data))
    return errors


def next_task(tasks: list[dict]) -> tuple[dict | None, list[str]]:
    """Return (eligible task or None, one reason line per task that was not chosen)."""
    index = {t["id"]: t for t in tasks}
    reasons: list[str] = []
    chosen: dict | None = None
    for t in tasks:
        missing = [d for d in t.get("requires", []) if index.get(d, {}).get("status") != "done"]
        if t.get("status") == "done":
            continue
        automatic = t.get("completion") in {"verify", "agent"}
        if chosen is None and t["status"] == "ready" and t["authority"] == "executable" and not missing and automatic:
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
        elif not automatic:
            reasons.append(f"{t['id']}: no automatic completion (completion '{t.get('completion')}')")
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
        data = json.loads(path.read_text(encoding="utf-8"))
        state = data.get("state") if isinstance(data, dict) else None
        if state in {"running", "paused", "stopped"}:
            return state
        return "paused"  # anything else fails safe (finding 3)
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
    out = []
    for line in path.read_text(encoding="utf-8").splitlines()[-limit:]:
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            out.append({"event": "unreadable_journal_line"})
    return out


def lock_held(repo: Path) -> bool:
    """True if another process holds the run lock. Probing never leaves the lock held."""
    path = repo / "engineering" / "runtime" / "run.lock"
    if fcntl is None or not path.exists():
        return False
    with path.open("r") as fh:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        fcntl.flock(fh, fcntl.LOCK_UN)
    return False


class RunLock:
    """Exclusive, non-blocking lock. The OS drops it when the holding process exits, so a crash never
    leaves a lock that blocks later runs. If the previous record shows an active run, the interruption is
    journaled as a recovery."""

    def __init__(self, repo: Path, command: str):
        self.repo = repo
        self.command = command
        self.path = runtime_dir(repo) / "run.lock"
        self.fh = None

    def __enter__(self) -> "RunLock":
        if fcntl is None:
            raise Refused("this runner needs POSIX file locking (Linux or macOS); it will not run mutating commands here")
        fh = self.path.open("a+", encoding="utf-8")
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            fh.close()
            raise Refused("another run is active (lock held)")
        fh.seek(0)
        previous = fh.read().strip()
        if previous:
            try:
                prev = json.loads(previous)
            except json.JSONDecodeError:
                prev = {}
            if isinstance(prev, dict) and prev.get("state") == "active":
                journal(self.repo, {"event": "recovered_interrupted_run", "previous_pid": prev.get("pid"),
                                    "previous_command": prev.get("command"), "previous_started": prev.get("started")})
        fh.seek(0)
        fh.truncate()
        fh.write(json.dumps({"state": "active", "pid": os.getpid(), "command": self.command,
                             "started": utc_now()}) + "\n")
        fh.flush()
        self.fh = fh
        return self

    def __exit__(self, *exc: object) -> None:
        if self.fh is None:
            return
        self.fh.seek(0)
        self.fh.truncate()
        self.fh.write(json.dumps({"state": "released", "released_utc": utc_now()}) + "\n")
        self.fh.flush()
        fcntl.flock(self.fh, fcntl.LOCK_UN)
        self.fh.close()
        self.fh = None


# ---------- verification ----------

def run_verify(cwd: Path, commands: list[str], log_dir: Path, label: str) -> tuple[bool, list[dict]]:
    """Run commands in order under bash with pipefail; stop at the first failure. Output goes to log files."""
    log_dir.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    results: list[dict] = []
    for i, cmd in enumerate(commands, start=1):
        try:
            proc = subprocess.run(["bash", "-o", "pipefail", "-c", cmd], cwd=str(cwd), capture_output=True,
                                  text=True, timeout=VERIFY_TIMEOUT_SECONDS, env=env)
            code, output = proc.returncode, proc.stdout + proc.stderr
        except subprocess.TimeoutExpired as exc:
            code = 124
            output = f"timed out after {VERIFY_TIMEOUT_SECONDS}s\n{exc.stdout or ''}"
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


def git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=False)


def code_unchanged_since(repo: Path, qa_head: str) -> tuple[bool, str]:
    """True if no file other than the checkpoint and runtime state changed between qa_head and HEAD."""
    if git(repo, "cat-file", "-e", f"{qa_head}^{{commit}}").returncode != 0:
        return False, f"QA commit {qa_head[:12]} is not in this repository"
    proc = git(repo, "diff", "--name-only", qa_head, "HEAD", "--", ".", ":(exclude)engineering/checkpoint.json")
    if proc.returncode != 0:
        return False, f"cannot compare with QA commit: {proc.stderr.strip()[:200]}"
    changed = [line for line in proc.stdout.splitlines() if line.strip()]
    if changed:
        return False, f"code changed since QA at {qa_head[:12]}: {', '.join(changed[:5])}"
    return True, ""


def current_qa(repo: Path, data: dict, task: dict) -> tuple[dict | None, str]:
    """The latest QA record for the task, if it is still current. Returns (record, reason-if-not).

    The record must be in the COMMITTED checkpoint: an uncommitted record can be edited without a trace."""
    try:
        committed = committed_checkpoint(repo)
    except ValueError as exc:
        return None, f"cannot read the committed checkpoint: {exc}"
    records = [q for q in committed.get("agentic_qa", []) if isinstance(q, dict) and q.get("task") == task["id"]]
    if not records:
        return None, "no committed agentic QA record for this task; run run-agentic-qa, then commit the checkpoint"
    last = records[-1]
    if last.get("result") != "PASS":
        return None, f"latest QA {last.get('id')} is {last.get('result')}, not PASS"
    if last.get("verify") != task.get("verify"):
        return None, f"verify commands changed since {last.get('id')}; run run-agentic-qa again"
    unchanged, reason = code_unchanged_since(repo, last.get("head", ""))
    if not unchanged:
        return None, f"{reason}; run run-agentic-qa again"
    return last, ""


# ---------- commands ----------

def require_valid_checkpoint(repo: Path) -> dict:
    data = load_checkpoint(repo)
    errors = validate_full(data)
    if errors:
        raise ValueError("; ".join(errors[:5]))
    return data


def cmd_status(repo: Path, args: argparse.Namespace) -> int:
    data = load_checkpoint(repo)
    errors = validate_full(data)
    tasks = data.get("tasks", []) if isinstance(data.get("tasks"), list) else []
    counts: dict[str, int] = {}
    for t in tasks:
        if isinstance(t, dict):
            counts[str(t.get("status", "?"))] = counts.get(str(t.get("status", "?")), 0) + 1
    nxt, _ = next_task([t for t in tasks if isinstance(t, dict) and "id" in t]) if not errors else (None, [])
    print("== Project status (read-only) ==")
    print(f"Milestone : {data.get('milestone')}")
    print(f"Control   : {read_control(repo)}")
    print(f"Tasks     : " + ", ".join(f"{k}={v}" for k, v in sorted(counts.items())))
    print(f"Next      : {nxt['id'] + ' ' + nxt['title'] if nxt else 'none eligible'}")
    print(f"Defects   : {len(data.get('defects', []))} recorded")
    open_dec = [d for d in data.get("owner_decisions", []) if isinstance(d, dict) and d.get("status") == "open"]
    print(f"Owner decisions open: {len(open_dec)}")
    if errors:
        print("Checkpoint errors:")
        for e in errors:
            print(f"  - {e}")
    print(f"Active run: {'yes (lock held)' if lock_held(repo) else 'none'}")
    recent = read_journal(repo)
    if recent:
        print("Last journal entries:")
        for e in recent:
            print(f"  {e.get('utc')} {e.get('event')} {e.get('task', '')}".rstrip())
    return EXIT_BAD_CHECKPOINT if errors else EXIT_OK


def cmd_next(repo: Path, args: argparse.Namespace) -> int:
    data = require_valid_checkpoint(repo)
    nxt, reasons = next_task(data["tasks"])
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
        return continue_locked(repo)


def continue_locked(repo: Path) -> int:
    """The run loop. The caller must hold the run lock."""
    run_started = utc_now()  # the run budget counts attempts started at or after this time, across all tasks
    journal(repo, {"event": "run_started"})
    try:
        require_valid_checkpoint(repo)
    except ValueError as exc:
        journal(repo, {"event": "run_refused_invalid_checkpoint", "errors": str(exc)})
        print(f"Refused: invalid checkpoint: {exc}")
        return EXIT_BAD_CHECKPOINT
    exit_code = EXIT_OK
    processed = 0
    while processed < MAX_TASKS_PER_RUN:
        if read_control(repo) != "running":
            journal(repo, {"event": "run_stopped_by_control"})
            print("Stopped: control changed to pause or stop.")
            break
        try:
            data = require_valid_checkpoint(repo)  # re-read every step: edits made during the run are seen
        except ValueError as exc:
            journal(repo, {"event": "run_stopped_invalid_checkpoint", "errors": str(exc)})
            print(f"Stopped: checkpoint became invalid: {exc}")
            return EXIT_BAD_CHECKPOINT
        task, _ = next_task(data["tasks"])
        if task is None:
            journal(repo, {"event": "no_eligible_task"})
            print("No eligible task remains.")
            break
        processed += 1
        tid = task["id"]
        if task["completion"] == "agent" and delegation_enabled():
            try:
                kind, info = delegate_agent_task(repo, task, run_started)
            except AgentStopped as exc:
                journal(repo, {"event": "delegation_stopped", "task": tid, "reason": str(exc)})
                print(f"{tid}: delegation stopped: {exc}. The task stays waiting; resume after the limit clears.")
                exit_code = EXIT_REFUSED
                break
            if kind == "done":
                journal(repo, {"event": "agent_task_done", "task": tid, "head": info["head"]})
                print(f"{tid}: done by agent pipeline at {info['head'][:12]} (human QA pending). Package: {info['package']}")
            elif kind == "failed":
                journal(repo, {"event": "agent_task_failed", "task": tid, "reason": info["reason"]})
                print(f"{tid}: FAILED in agent pipeline: {info['reason']}")
                exit_code = EXIT_FAIL
            else:
                journal(repo, {"event": "agent_task_unavailable", "task": tid, "reason": info["reason"]})
                print(f"{tid}: agent unavailable at {info['stage']}: {info['reason']}")
                exit_code = EXIT_REFUSED
                break
            continue

        if task["completion"] == "agent":
            spec = write_agent_spec(repo, task)

            def mark_awaiting(d: dict) -> str:
                t = find_task(d, tid)
                if t is not None and t["status"] == "ready":
                    t["status"] = "awaiting_agent"
                    return "ok"
                return "conflict"

            if update_checkpoint(repo, mark_awaiting) == "ok":
                journal(repo, {"event": "delegation_required", "task": tid, "spec": str(spec)})
                print(f"{tid}: delegation required. Specification: {spec}")
            else:
                journal(repo, {"event": "conflict_ignored", "task": tid, "stage": "delegation"})
            continue

        log_dir = runtime_dir(repo) / "logs" / f"{tid}-{utc_now().replace(':', '')}"
        ran_verify, ran_requirement = list(task["verify"]), task.get("requirement")
        ok, results = run_verify(repo, task["verify"], log_dir, tid)
        rel_logs = str(log_dir.relative_to(repo))
        failed = results[-1]

        def apply_result(d: dict) -> str:
            t = find_task(d, tid)
            if (t is None or t["status"] != "ready" or t.get("verify") != ran_verify
                    or t.get("requirement") != ran_requirement):
                return "conflict"  # changed while it ran: do not record a result for different work
            if ok:
                t["status"] = "done"
                evidence = "; ".join(f"{r['command']} -> exit {r['exit']}" for r in results)
                d.setdefault("completed", []).append(
                    {"id": tid, "summary": t["title"], "evidence": evidence, "logs": rel_logs})
                return "done"
            t["status"] = "failed"
            d.setdefault("defects", []).append({
                "task": tid, "command": failed["command"], "exit": failed["exit"],
                "log": str(Path(failed["log"]).relative_to(repo)), "detected_utc": utc_now()})
            return "failed"

        outcome = update_checkpoint(repo, apply_result)  # apply_result checks the snapshot below
        if outcome == "conflict":
            journal(repo, {"event": "conflict_ignored", "task": tid, "stage": "verify_result"})
            print(f"{tid}: task changed while it ran; result not recorded. Check the checkpoint.")
            exit_code = EXIT_FAIL
        elif outcome == "done":
            journal(repo, {"event": "task_done", "task": tid, "logs": rel_logs})
            print(f"{tid}: done. Logs: {log_dir}")
        else:
            journal(repo, {"event": "task_failed", "task": tid, "command": failed["command"],
                           "exit": failed["exit"], "log": failed["log"]})
            print(f"{tid}: FAILED (exit {failed['exit']}). Log: {failed['log']}")
            exit_code = EXIT_FAIL
    else:
        journal(repo, {"event": "run_limit_reached", "limit": MAX_TASKS_PER_RUN})
        print(f"Run limit of {MAX_TASKS_PER_RUN} tasks reached; resume to continue.")
    journal(repo, {"event": "run_finished", "tasks_processed": processed, "exit": exit_code})
    return exit_code


class AgentStopped(Exception):
    """The run must stop: the run budget is spent or the agent layer cannot run."""


def delegation_enabled() -> bool:
    return os.environ.get("BANTAY_DELEGATE", "1") != "0"


def delegate_agent_task(repo: Path, task: dict, run_started: str) -> tuple[str, dict]:
    """Run the agent pipeline for one task and apply its outcome to the checkpoint.

    Returns ("done" | "failed" | "unavailable", info). Raises AgentStopped when the run must end."""
    import agent_layer as al
    import agent_pipeline as ap

    tid = task["id"]
    base = git(repo, "rev-parse", "HEAD").stdout.strip()
    if not base:
        raise AgentStopped("repository has no commit")
    snapshot = (list(task.get("verify", [])), task.get("requirement"))
    runtime = runtime_dir(repo)

    def unchanged(t: dict) -> bool:
        return (list(t.get("verify", [])), t.get("requirement")) == snapshot

    try:
        outcome = ap.run_pipeline(repo, task, base, runtime, {},
                                  run_spend=lambda: al.spent_since(runtime, run_started))
    except al.BudgetExceeded as exc:
        raise AgentStopped(f"run budget reached: {exc}") from exc
    except al.AgentError as exc:
        raise AgentStopped(f"agent layer cannot run: {exc}") from exc

    if outcome["outcome"] == "unavailable":
        return "unavailable", outcome

    if outcome["outcome"] == "failed":
        def mark_failed(d: dict) -> None:
            t = find_task(d, tid)
            # A failure is always recorded, even if the task was edited during the run: otherwise the
            # task stays ready and the loop retries it against the edited definition.
            if t is not None and t["status"] in ("ready", "awaiting_agent"):
                t["status"] = "failed"
            d.setdefault("defects", []).append({"task": tid, "stage": outcome.get("stage"),
                                                "reason": outcome.get("reason"),
                                                "findings": outcome.get("findings", []),
                                                "detected_utc": utc_now()})
        update_checkpoint(repo, mark_failed)
        return "failed", {"reason": f"{outcome.get('stage')}: {outcome.get('reason')}"}

    # done: QA record, completed record, human-QA package (human confirmation still pending)
    def mark_done(d: dict) -> dict:
        t = find_task(d, tid)
        if t is None or t["status"] not in ("ready", "awaiting_agent") or not unchanged(t):
            return {}  # changed while the pipeline ran: do not record a result for different work
        qa_entry = ap.write_qa_record(d, tid, outcome, task.get("verify", []))
        t["status"] = "done"
        d.setdefault("completed", []).append({
            "id": tid, "summary": task.get("title", ""),
            "evidence": f"agent pipeline: commit {outcome['head'][:12]}; {qa_entry['id']} PASS; "
                        f"attempts {', '.join(outcome['attempts'])}",
            "logs": f"engineering/runtime/attempts/{tid}"})
        return qa_entry

    qa_entry = update_checkpoint(repo, mark_done)
    if not qa_entry:
        return "unavailable", {"stage": "checkpoint", "reason": "task changed while the pipeline ran; nothing recorded"}
    out_dir = runtime_dir(repo) / "human-qa"
    out_dir.mkdir(parents=True, exist_ok=True)
    package = out_dir / f"{tid}.md"
    package.write_text(ap.human_qa_package(task, outcome, qa_entry), encoding="utf-8")
    return "done", {"head": outcome["head"], "package": str(package)}


def cmd_pause_stop(repo: Path, args: argparse.Namespace) -> int:
    state = "paused" if args.command == "pause" else "stopped"
    write_control(repo, state)
    journal(repo, {"event": f"control_{state}"})
    print(f"Control set to {state}. No new task will start; a running task finishes first.")
    return EXIT_OK


def cmd_resume(repo: Path, args: argparse.Namespace) -> int:
    with RunLock(repo, "resume"):  # refuse before touching control if another run is active
        write_control(repo, "running")
        journal(repo, {"event": "control_running"})
        return continue_locked(repo)


def cmd_qa(repo: Path, args: argparse.Namespace) -> int:
    head_proc = git(repo, "rev-parse", "--verify", "HEAD")
    if head_proc.returncode != 0:
        print("Cannot QA: repository has no commit.")
        return EXIT_FAIL
    head = head_proc.stdout.strip()
    committed = committed_checkpoint(repo)  # ValueError -> exit 2 with no QA record
    committed_errors = validate_full(committed)
    if committed_errors:
        raise ValueError(f"committed checkpoint at HEAD is invalid: {committed_errors[0]}")
    task = find_task(committed, args.task)
    if task is None:
        raise InvalidRequest(f"unknown task {args.task} at HEAD")
    if task.get("completion") != "verify":
        print(f"{args.task} has no verify commands at HEAD; mechanical QA cannot check it.")
        return EXIT_FAIL

    blocking: list[str] = []
    notes: list[str] = []
    if task.get("status") == "done" and not any(c.get("id") == task["id"] for c in committed.get("completed", [])):
        blocking.append("task is marked done at HEAD but has no completed record with evidence")

    dirty = git(repo, "status", "--porcelain").stdout.strip() != ""
    if dirty:
        notes.append("working tree had uncommitted changes; QA examined the committed HEAD only")

    workdir = Path(tempfile.mkdtemp(prefix="bantay-qa-"))  # outside the repository
    try:
        extract = subprocess.run(
            ["bash", "-o", "pipefail", "-c",
             f"git -C {shlex.quote(str(repo))} archive HEAD | tar -x -C {shlex.quote(str(workdir))}"],
            capture_output=True, text=True, check=False)
        if extract.returncode != 0:
            blocking.append(f"could not extract HEAD for QA: {extract.stderr.strip()[:200]}")
        else:
            log_dir = runtime_dir(repo) / "qa-logs" / f"{args.task}-{head[:12]}"
            ok, results = run_verify(workdir, task["verify"], log_dir, f"qa-{args.task}")
            if not ok:
                failed = results[-1]
                blocking.append(f"verify command failed on clean copy of HEAD: '{failed['command']}' "
                                f"exit {failed['exit']} ({failed['log']})")
    finally:
        shutil.rmtree(workdir, ignore_errors=True)

    result = "FAIL" if blocking else "PASS"
    findings = [{"blocking": True, "text": b} for b in blocking] + [{"blocking": False, "text": n} for n in notes]

    def append_record(d: dict) -> dict:
        qa_entries = d.setdefault("agentic_qa", [])
        entry = {
            "id": f"QA-{len(qa_entries) + 1:02d}",
            "task": args.task,
            "subject": f"{args.task} at {head[:12]}",
            "head": head,
            "verify": list(task["verify"]),
            "dirty_tree": dirty,
            "reviewer_context": args.reviewer_context,
            "independence_claimed": False,
            "result": result,
            "findings": findings,
            "reviewer": "orchestrator mechanical QA (reproduces verify commands from HEAD; no language-model judgment)",
            "limitations": ["does not assess design, semantics or security beyond the verify commands",
                            "exit status is the only pass signal; a command that exits 0 after printing a failure passes"],
            "recorded_utc": utc_now(),
        }
        qa_entries.append(entry)
        return entry

    entry = update_checkpoint(repo, append_record)
    journal(repo, {"event": "qa_recorded", "task": args.task, "result": result, "id": entry["id"], "head": head[:12]})
    print(f"{entry['id']} {args.task} at {head[:12]}: {result} ({args.reviewer_context})")
    for f in findings:
        print(f"  - {'BLOCKING' if f['blocking'] else 'note'}: {f['text']}")
    return EXIT_OK if result == "PASS" else EXIT_FAIL


def cmd_human_qa(repo: Path, args: argparse.Namespace) -> int:
    data = require_valid_checkpoint(repo)
    task = find_task(data, args.task)
    if task is None:
        raise InvalidRequest(f"unknown task {args.task}")
    if task["status"] != "done":
        raise Refused(f"{args.task} is '{task['status']}', not done")
    dirty_code = git(repo, "status", "--porcelain", "--", ".", ":(exclude)engineering/checkpoint.json").stdout.strip()
    if dirty_code:
        raise Refused("uncommitted code changes exist; the package would describe code that is not committed. "
                      "Commit or discard them first")
    last, reason = current_qa(repo, data, task)
    if last is None:
        raise Refused(reason)
    lines = [
        f"# Human QA package: {task['id']} {task['title']}",
        "",
        "Automated QA is not human approval. This package is for your practical check. It is not formal independent review.",
        f"Code checked: commit {last['head'][:12]} (agentic QA {last['id']}).",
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
        *([f"- {'BLOCKING' if f['blocking'] else 'note'}: {f['text']}" for f in last.get("findings", [])]
          or ["- no findings from mechanical QA"]),
        "",
        "## 5. Known limitations and residual risks",
        *([f"- {x}" for x in task.get("limitations", [])] or ["- none recorded"]),
        *[f"- {x}" for x in last.get("limitations", [])],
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
        *[f"- {d['id']}: {d.get('question', '')}" for d in data.get("owner_decisions", [])
          if isinstance(d, dict) and d.get("status") == "open"],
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


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> None:  # usage errors are invalid requests (exit 4), not argparse's 2
        print(f"Invalid request: {message}")
        raise SystemExit(EXIT_INVALID_REQUEST)

    def parse_args(self, args=None, namespace=None):  # argparse raises ArgumentError for bad choices
        try:
            return super().parse_args(args, namespace)
        except argparse.ArgumentError as exc:
            self.error(str(exc))
            raise  # not reached


def build_parser() -> argparse.ArgumentParser:
    p = _Parser(description="BANTAY engineering orchestrator")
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
    try:
        args = build_parser().parse_args(argv)
    except SystemExit as exc:  # usage error (exit 4) or --help (exit 0): return the code
        return int(exc.code or 0)
    repo = Path(args.repo).resolve()
    if args.command in ("run-agentic-qa", "prepare-human-qa") and not TASK_ID_PATTERN.fullmatch(args.task):
        print(f"Invalid task id '{args.task}'. Expected pattern {TASK_ID_PATTERN.pattern}")
        return EXIT_INVALID_REQUEST
    if not checkpoint_path(repo).exists():
        print(f"No checkpoint at {checkpoint_path(repo)}")
        return EXIT_BAD_CHECKPOINT
    handlers = {
        "status": cmd_status, "next": cmd_next, "continue": cmd_continue, "resume": cmd_resume,
        "pause": cmd_pause_stop, "stop": cmd_pause_stop,
        "run-agentic-qa": cmd_qa, "prepare-human-qa": cmd_human_qa,
    }
    try:
        if args.command == "run-agentic-qa":
            with RunLock(repo, args.command):
                return handlers[args.command](repo, args)
        if args.command == "prepare-human-qa":
            with RunLock(repo, args.command):
                return handlers[args.command](repo, args)
        # pause/stop must work while a run is active, so they take no lock; continue takes its own.
        return handlers[args.command](repo, args)
    except Refused as exc:
        print(f"Refused: {exc}")
        return EXIT_REFUSED
    except InvalidRequest as exc:
        print(f"Invalid request: {exc}")
        return EXIT_INVALID_REQUEST
    except ValueError as exc:
        print(f"Checkpoint problem: {exc}")
        return EXIT_BAD_CHECKPOINT
    except (json.JSONDecodeError, KeyError, TypeError, OSError) as exc:
        print(f"Cannot read or write the checkpoint: {exc}")
        return EXIT_BAD_CHECKPOINT


if __name__ == "__main__":
    sys.exit(main())
