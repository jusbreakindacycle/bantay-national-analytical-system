#!/usr/bin/env python3
"""BANTAY agent execution layer: delegates engineering work to separate agent processes.

What it does
- Builds a task prompt for one role from the canonical role definition and the
  task record in engineering/checkpoint.json. The prompt contains only what the
  role needs; no conversation history is shared.
- Starts the agent as a separate process: `claude -p` (headless Claude Code),
  with a per-call dollar cap, a timeout, and a tool allow-list per role.
- Parses a strict result envelope from the agent's final answer. A missing or
  malformed envelope is an incomplete output, not a pass.
- Persists every attempt (state, cost, session id, envelope, raw output path) under
  engineering/runtime/attempts/, so an interrupted run resumes without repeating
  a completed attempt.
- Enforces a run budget and stops cleanly when the account's usage limit is hit.

What it does NOT trust
- The tool allow-list is passed to the agent, but the runner does not rely on it
  alone. After each agent run the runner checks the changed files against the
  task's allowed scope, and checks that a read-only reviewer left its worktree clean.
- An agent's own statement that a test passed is never evidence. The runner runs
  the verify commands itself.

Environment
  BANTAY_AGENT_BIN   agent executable. Tests point this at a fake agent. If unset, the real claude
                     binary is used ONLY when BANTAY_ISOLATION_VERIFIED=1 (otherwise refused).
  BANTAY_RUN_BUDGET_USD  total spend allowed for one pipeline run (default 6.00)
"""
from __future__ import annotations

import ctypes
import fnmatch
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

ENVELOPE_BEGIN = "BANTAY-RESULT-BEGIN"
ENVELOPE_END = "BANTAY-RESULT-END"
ENVELOPE_STATUSES = {"PASS", "FAIL", "BLOCKED"}
SEVERITIES = {"critical", "important", "minor"}
DEFAULT_PER_CALL_BUDGET = 1.00
DEFAULT_TIMEOUT_SECONDS = 900
MAX_CORRECTION_CYCLES = 3  # AGENTS.md: bounded repair, three full cycles maximum

ROLE_DIR = Path(__file__).resolve().parents[1] / ".codex" / "agents"


@dataclass(frozen=True)
class RoleProfile:
    role: str
    definition: str           # file under .codex/agents
    allowed_tools: tuple       # the ONLY built-in tools the agent has (claude --tools). Bash is not sandboxed: writes are detected after the fact
    writes_code: bool          # may change files in its worktree
    timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS
    budget_usd: float = DEFAULT_PER_CALL_BUDGET


PROFILES = {
    "requirements-analyst": RoleProfile(
        "requirements-analyst", "requirements-analyst.md",
        ("Read", "Glob", "Grep"), writes_code=False),
    "implementation-engineer": RoleProfile(
        "implementation-engineer", "implementation-engineer.md",
        ("Read", "Glob", "Grep", "Edit", "Write", "Bash"),
        writes_code=True),
    "independent-context-qa-reviewer": RoleProfile(
        "independent-context-qa-reviewer", "independent-context-qa-reviewer.md",
        ("Read", "Glob", "Grep", "Bash"),
        writes_code=False),
}


class AgentError(Exception):
    """The layer cannot continue (budget, missing binary, unreadable definition)."""


class BudgetExceeded(AgentError):
    pass


# ---------- prompts ----------

def read_role_definition(repo: Path, profile: RoleProfile) -> str:
    path = repo / ".codex" / "agents" / profile.definition
    if not path.exists():
        raise AgentError(f"role definition missing: {path}")
    return path.read_text(encoding="utf-8")


def build_prompt(repo: Path, profile: RoleProfile, task: dict, stage: str, extra: dict) -> str:
    """The complete instruction for one agent. Nothing else is shared with the agent."""
    definition = read_role_definition(repo, profile)
    lines = [
        f"You are the BANTAY {profile.role} agent, running in a separate process.",
        "You are not the orchestrator. Do not assume that other agents' conclusions are true; check them.",
        "",
        "## Role definition",
        definition.strip(),
        "",
        "## Task",
        f"id: {task['id']}",
        f"title: {task.get('title', '')}",
        f"requirement: {task.get('requirement', 'not stated')}",
        f"stage: {stage}",
        f"allowed files to change: {', '.join(task.get('allowed_files', [])) or 'none (read-only role)'}",
        f"acceptance (the runner re-runs these itself): {json.dumps(task.get('verify', []))}",
        "",
    ]
    if extra.get("findings"):
        lines += [
            "## Findings reported by an earlier QA agent",
            "These are claims from another agent. Reproduce each one before you change anything.",
            json.dumps(extra["findings"], indent=2),
            "",
        ]
    if extra.get("diff"):
        lines += ["## Implementation diff under review (the change; the implementer's claims are not included)",
                  "```diff", extra["diff"], "```", ""]
    if extra.get("analysis"):
        lines += ["## Analysis from the requirements analyst (a claim to check, not a fact)",
                  extra["analysis"], ""]
    lines += [
        "## Rules",
        "- Work only in the current directory. Change only the allowed files.",
        "- Never merge, force-push, rewrite history, change repository settings, edit the engineering checkpoint,",
        "  rotate credentials, deploy, or use paid services. Use synthetic fixtures only.",
        "- Never claim independent review. Report what you did and what you ran.",
        "",
        "## Required final output",
        f"End your answer with exactly one block, using these markers on their own lines:",
        ENVELOPE_BEGIN,
        '{"role": "...", "task": "...", "stage": "...", "status": "PASS|FAIL|BLOCKED",',
        ' "files_changed": ["..."], "commands_run": [{"command": "...", "exit": 0}],',
        ' "findings": [{"severity": "critical|important|minor", "summary": "...", "reproduction": "...",',
        '               "files": ["..."], "evidence": "..."}], "summary": "..."}',
        ENVELOPE_END,
    ]
    return "\n".join(lines)


# ---------- envelope ----------

def _no_duplicate_keys(pairs):
    seen = {}
    for k, v in pairs:
        if k in seen:
            raise ValueError(f"duplicate key {k!r}")
        seen[k] = v
    return seen


def extract_envelope(text: str, expected: dict) -> tuple[dict | None, str]:
    """Return (envelope, "") if valid, else (None, reason). Exactly one envelope is allowed."""
    if not text or ENVELOPE_BEGIN not in text or ENVELOPE_END not in text:
        return None, "no result envelope in the agent's answer"
    if text.count(ENVELOPE_BEGIN) != 1 or text.count(ENVELOPE_END) != 1:
        return None, "the answer must contain exactly one result envelope"
    body = text.split(ENVELOPE_BEGIN, 1)[1].split(ENVELOPE_END, 1)[0].strip()
    try:
        env = json.loads(body, object_pairs_hook=_no_duplicate_keys)
    except (json.JSONDecodeError, ValueError) as exc:
        return None, f"envelope is not valid JSON: {getattr(exc, 'msg', exc)}"
    if not isinstance(env, dict):
        return None, "envelope must be a JSON object"
    if env.get("status") not in ENVELOPE_STATUSES:
        return None, f"status must be one of {sorted(ENVELOPE_STATUSES)}"
    for key in ("role", "task", "stage"):
        if env.get(key) != expected[key]:
            return None, f"envelope {key} is {env.get(key)!r}, expected {expected[key]!r}"
    for key in ("files_changed", "commands_run", "findings"):
        if not isinstance(env.get(key, []), list):
            return None, f"{key} must be a list"
    for f in env.get("findings", []):
        if not isinstance(f, dict) or f.get("severity") not in SEVERITIES:
            return None, "each finding needs a severity of critical, important or minor"
        if not str(f.get("reproduction", "")).strip():
            return None, "each finding needs reproduction steps"
    return env, ""


# ---------- invocation ----------

def is_fake_agent() -> bool:
    """Only an explicit BANTAY_FAKE_AGENT=1 marks a binary override as a controlled fake. Any other
    override is treated as a real agent, so it cannot be used to skip the isolation gate."""
    return os.environ.get("BANTAY_FAKE_AGENT") == "1"


def agent_command(prompt: str, profile: RoleProfile, budget_usd: float) -> list[str]:
    if is_fake_agent():
        binary = os.environ.get("BANTAY_AGENT_BIN")
        if not binary:
            raise AgentError("BANTAY_FAKE_AGENT=1 requires BANTAY_AGENT_BIN")
    else:
        # Fail closed: the real Claude process runs with the owner's account. Until a probe inside a
        # verified execution boundary exists (attachment b652adb5 §2), it is refused. Setting the flag
        # is a self-declaration by the operator, not an enforced control.
        if os.environ.get("BANTAY_ISOLATION_VERIFIED") != "1":
            raise AgentError("real agent execution refused: no verified isolation boundary. "
                             "The execution boundary is not yet verified (see the T-13 record).")
        binary = "claude"
    return [binary, "-p", prompt, "--output-format", "json", "--no-session-persistence",
            "--max-budget-usd", f"{budget_usd:.2f}",
            "--tools", ",".join(profile.allowed_tools),  # verified: restricts what the agent has at all
            "--permission-mode", "acceptEdits"]


def classify_outer(outer: dict) -> str:
    """Map the agent's outer JSON to a status. Usage-limit messages are their own status."""
    text = str(outer.get("result") or "")
    if outer.get("is_error") or outer.get("terminal_reason") not in (None, "completed"):
        if re.search(r"hit your .*limit", text, re.IGNORECASE):
            return "quota_limit"
        return "error"
    return "ok"


@dataclass
class AgentResult:
    status: str                  # completed | incomplete | error | timeout | quota_limit
    envelope: dict | None = None
    reason: str = ""
    cost_usd: float = 0.0        # when cost_known is False this is the full reservation (conservative)
    session_id: str = ""
    raw_path: str = ""
    cost_known: bool = True      # False when the agent did not report an actual cost (timeout, malformed, no cost)


# Root gets a plain PID namespace. An unprivileged user (e.g. a CI runner) needs its own user namespace,
# which maps it to uid 0 inside. Neither is an isolation boundary; both only contain the process tree.
def _auto_wrapper() -> tuple:
    if os.geteuid() == 0:
        return ("unshare", "--pid", "--fork", "--kill-child")
    return ("unshare", "--user", "--map-root-user", "--pid", "--fork", "--kill-child")


def tree_wrapper() -> tuple:
    """The process-tree wrapper. BANTAY_TREE_WRAPPER=none removes it, and only for controlled fake agents."""
    mode = os.environ.get("BANTAY_TREE_WRAPPER", "auto")
    if mode == "none":
        if not is_fake_agent():
            raise AgentError("process-tree containment cannot be disabled for real agents")
        return ()
    if mode != "auto":
        raise AgentError(f"unknown BANTAY_TREE_WRAPPER value: {mode}")
    return _auto_wrapper()


def wrapper_available() -> bool:
    """True if the process-tree wrapper can start here. Used by tests that need real containment."""
    try:
        _check_tree_wrapper(_auto_wrapper())
        return True
    except AgentError:
        return False


def _die_with_runner() -> None:
    """Linux PR_SET_PDEATHSIG (1): if the runner dies, the wrapper is killed with SIGKILL, which takes its namespace down."""
    ctypes.CDLL("libc.so.6", use_errno=True).prctl(1, signal.SIGKILL)


def _check_tree_wrapper(wrapper: tuple) -> None:
    """Refuse before any model call if the process-tree wrapper cannot start. Costs nothing."""
    try:
        probe = subprocess.run([*wrapper, "true"], capture_output=True, text=True, timeout=20,
                               preexec_fn=_die_with_runner)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise AgentError(f"process-tree wrapper unavailable: {exc}") from exc
    if probe.returncode != 0:
        raise AgentError(f"process-tree wrapper failed (exit {probe.returncode}): {probe.stderr.strip()[:200]}")


def _kill_tree(proc: subprocess.Popen) -> None:
    for action in (lambda: os.killpg(proc.pid, signal.SIGKILL), proc.kill):
        try:
            action()
        except (ProcessLookupError, PermissionError):
            pass


def run_tree(cmd: list[str], cwd: Path, timeout: float) -> tuple[int | None, str, str, bool]:
    """Run the agent as the root of a process tree. Returns (returncode, stdout, stderr, timed_out).

    The agent runs in its own PID namespace, so killing the wrapper kills every descendant, including
    ones that detached. If the runner dies, the wrapper dies too. On timeout or interruption the whole
    tree is killed and any partial output is kept. This is process containment, NOT an isolation
    boundary: the agent can still reach host files and the network."""
    wrapper = tree_wrapper()
    if wrapper:
        _check_tree_wrapper(wrapper)
    proc = subprocess.Popen([*wrapper, *cmd], cwd=str(cwd), stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, start_new_session=True,
                            preexec_fn=_die_with_runner)
    try:
        out, err = proc.communicate(timeout=timeout)
        return proc.returncode, out or "", err or "", False
    except subprocess.TimeoutExpired:
        _kill_tree(proc)
        try:
            out, err = proc.communicate(timeout=10)  # bounded: a detached grandchild may still hold the pipes
        except subprocess.TimeoutExpired:
            proc.kill()
            out, err = "", ""
            for pipe in (proc.stdout, proc.stderr):
                if pipe:
                    pipe.close()
        return None, out or "", err or "", True
    except BaseException:
        _kill_tree(proc)
        raise


def invoke_agent(repo: Path, profile: RoleProfile, prompt: str, cwd: Path, expected: dict,
                 raw_dir: Path, budget_usd: float) -> AgentResult:
    raw_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%dT%H%M%S")
    raw_path = raw_dir / f"{profile.role}-{stamp}.json"
    cmd = agent_command(prompt, profile, budget_usd)
    if shutil.which(cmd[0]) is None:  # refused before anything runs: no model call, no cost
        raise AgentError(f"agent executable not found: {cmd[0]}")
    try:
        rc, out, err, timed_out = run_tree(cmd, cwd, profile.timeout_seconds)
    except FileNotFoundError as exc:
        raise AgentError(f"agent executable not found: {exc}") from exc
    raw_path.write_text(out + ("\n--- stderr ---\n" + err if err else ""), encoding="utf-8")
    if timed_out:
        # The call may have run to completion before the kill: its real cost is unknown, so keep the reservation.
        return AgentResult("timeout", reason=f"no answer within {profile.timeout_seconds}s; process tree killed",
                           cost_usd=budget_usd, cost_known=False, raw_path=str(raw_path))
    try:
        outer = json.loads(out)
    except json.JSONDecodeError:
        outer = None
    if not isinstance(outer, dict):
        return AgentResult("error", reason=f"agent output was not a JSON object (exit {rc})",
                           cost_usd=budget_usd, cost_known=False, raw_path=str(raw_path))
    reported = outer.get("total_cost_usd")
    cost_known = isinstance(reported, (int, float)) and not isinstance(reported, bool)
    cost = float(reported) if cost_known else budget_usd
    session = str(outer.get("session_id") or "")
    state = classify_outer(outer)
    if state == "quota_limit":
        return AgentResult("quota_limit", reason=str(outer.get("result", ""))[:200], cost_usd=cost,
                           cost_known=cost_known, session_id=session, raw_path=str(raw_path))
    if state == "error" or rc != 0:
        return AgentResult("error", reason=f"agent reported an error (exit {rc})", cost_usd=cost,
                           cost_known=cost_known, session_id=session, raw_path=str(raw_path))
    envelope, why = extract_envelope(str(outer.get("result") or ""), expected)
    if envelope is None:
        return AgentResult("incomplete", reason=why, cost_usd=cost, cost_known=cost_known,
                           session_id=session, raw_path=str(raw_path))
    return AgentResult("completed", envelope=envelope, cost_usd=cost, cost_known=cost_known,
                       session_id=session, raw_path=str(raw_path))


# ---------- attempts: persistence, resume, budget ----------

class AttemptStore:
    """One JSON file per attempt. Written atomically; a completed attempt is never repeated."""

    def __init__(self, runtime: Path, task_id: str):
        self.dir = runtime / "attempts" / task_id
        self.dir.mkdir(parents=True, exist_ok=True)

    def path(self, key: str) -> Path:
        return self.dir / f"{key}.json"

    def read(self, key: str) -> dict | None:
        p = self.path(key)
        if not p.exists():
            return None
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else None
        except json.JSONDecodeError:
            return None

    def write(self, key: str, record: dict) -> None:
        tmp = self.path(key).with_suffix(".tmp")
        tmp.write_text(json.dumps(record, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(tmp, self.path(key))

    def spent(self) -> float:
        return sum(_attempt_spend(p) for p in self.dir.glob("*.json"))


def _attempt_spend(path: Path, since: str = "") -> float:
    """Cost of one attempt file. A running attempt counts its reserve, because its real cost is unknown."""
    try:
        rec = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0.0
    if not isinstance(rec, dict) or (since and str(rec.get("started", "")) < since):
        return 0.0
    if rec.get("status") == "running":
        return float(rec.get("reserved_usd") or DEFAULT_PER_CALL_BUDGET)
    return float(rec.get("cost_usd") or 0.0)


def spent_since(runtime: Path, since: str) -> float:
    """Spend across ALL tasks for attempts started at or after `since` (one continue run)."""
    total = 0.0
    for p in (runtime / "attempts").glob("*/*.json"):
        total += _attempt_spend(p, since)
    return total


def input_digest(*parts: str) -> str:
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()[:16]


def run_budget_cap() -> float:
    try:
        return float(os.environ.get("BANTAY_RUN_BUDGET_USD", "6.00"))
    except ValueError as exc:
        raise AgentError("BANTAY_RUN_BUDGET_USD must be a number") from exc


def guarded_invoke(store: AttemptStore, key: str, repo: Path, profile: RoleProfile, prompt: str,
                   cwd: Path, expected: dict, digest: str, raw_dir: Path, spend_fn=None) -> dict:
    """Run one attempt unless an identical attempt already completed. Records the result either way.

    Only a completed attempt with the same input digest is reused. A refused call costs nothing; any call
    that started and did not report an actual cost keeps its full reservation. spend_fn returns the spend
    that counts against the run budget (defaults to this task's attempts)."""
    prior = store.read(key)
    if prior and prior.get("status") == "completed" and prior.get("input_digest") == digest:
        return {**prior, "resumed": True}
    if prior and prior.get("status") == "running":
        # The runner ended while this attempt was in flight. Archive its record with the reservation still counted.
        stamp = time.strftime("%Y%m%dT%H%M%S", time.gmtime())
        store.write(f"{key}.stale-{stamp}", {**prior, "status": "stale",
                    "cost_usd": float(prior.get("reserved_usd") or profile.budget_usd),
                    "reason": "runner ended before this attempt finished; reservation kept"})
    cap = run_budget_cap()
    spent = spend_fn() if spend_fn else store.spent()
    if spent + profile.budget_usd > cap:
        raise BudgetExceeded(f"run budget ${cap:.2f} would be exceeded by {key}; spent ${spent:.2f}")
    started = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    store.write(key, {"status": "running", "role": profile.role, "started": started, "input_digest": digest,
                      "reserved_usd": profile.budget_usd})
    try:
        result = invoke_agent(repo, profile, prompt, cwd, expected, raw_dir, profile.budget_usd)
    except AgentError as exc:
        # Refused before anything ran: release the reservation, so it neither blocks a resume nor uses budget.
        store.write(key, {"status": "refused", "role": profile.role, "started": started, "input_digest": digest,
                          "cost_usd": 0.0, "reason": str(exc)})
        raise
    except BaseException as exc:
        # Interrupted after the call began: the real cost is unknown, so charge the full reservation.
        store.write(key, {"status": "interrupted", "role": profile.role, "started": started, "input_digest": digest,
                          "cost_usd": profile.budget_usd, "reason": repr(exc)})
        raise
    cost = result.cost_usd if result.cost_known else profile.budget_usd
    record = {"status": result.status, "role": profile.role, "started": started,
              "finished": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "input_digest": digest,
              "cost_usd": cost, "cost_known": result.cost_known, "session_id": result.session_id,
              "reason": result.reason, "raw_path": result.raw_path, "envelope": result.envelope}
    store.write(key, record)
    return {**record, "resumed": False}


# ---------- worktrees and scope ----------

def git(cwd: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, check=False)


def fresh_detached_worktree(repo: Path, path: Path, ref: str) -> None:
    """Create a detached worktree at ref at a path that is guaranteed to be ours.

    Any existing entry, including a symlink an implementer may have planted, is removed first."""
    target = git(repo, "rev-parse", "--verify", f"{ref}^{{commit}}").stdout.strip()
    if path.is_symlink() or path.is_file():
        path.unlink()
    elif path.exists():
        git(repo, "worktree", "remove", "--force", str(path))
        if path.exists():
            shutil.rmtree(path)
    git(repo, "worktree", "prune")
    path.parent.mkdir(parents=True, exist_ok=True)
    proc = git(repo, "worktree", "add", "-q", "--detach", str(path), target)
    if proc.returncode != 0:
        raise AgentError(f"cannot create QA worktree: {proc.stderr.strip()[:200]}")


def ensure_worktree(repo: Path, path: Path, branch: str | None, ref: str) -> None:
    target = git(repo, "rev-parse", "--verify", f"{ref}^{{commit}}").stdout.strip()
    if path.exists():
        if branch is None and git(path, "rev-parse", "HEAD").stdout.strip() != target:
            # a reused detached worktree at another commit would review the wrong code
            git(repo, "worktree", "remove", "--force", str(path))
            if path.exists():
                shutil.rmtree(path)
            git(repo, "worktree", "prune")
        else:
            return
    path.parent.mkdir(parents=True, exist_ok=True)
    args = ["worktree", "add", "-q"]
    if branch:
        args += ["-B", branch, str(path), ref]
    else:
        args += ["--detach", str(path), ref]
    proc = git(repo, *args)
    if proc.returncode != 0:
        raise AgentError(f"cannot create worktree {path}: {proc.stderr.strip()[:200]}")


def changed_files(worktree: Path, base: str) -> list[str]:
    tracked = git(worktree, "diff", "--name-only", "--no-renames", base).stdout.split()
    untracked = git(worktree, "ls-files", "--others", "--exclude-standard").stdout.split()
    return sorted(set(tracked + untracked))


# Python writes caches only inside __pycache__ directories. A *.pyc anywhere else is an authored file.
GENERATED = ("__pycache__/*.pyc", "*/__pycache__/*.pyc", ".pytest_cache/*", ".mypy_cache/*")


def out_of_scope(files: list[str], allowed: list[str]) -> list[str]:
    """Every changed file must be listed exactly in allowed_files. No exemption by name.

    Generated caches never reach this list: changed_files() only reports files that are
    tracked or untracked and not ignored, and the repository's .gitignore excludes caches."""
    return [f for f in files if f not in allowed]


def ignored_authored(worktree: Path) -> list[str]:
    """Ignored files a task created (for example a *.log excluded by .gitignore). Caches are not counted."""
    out = git(worktree, "ls-files", "--others", "--ignored", "--exclude-standard").stdout.split()
    return [f for f in out if not any(fnmatch.fnmatch(f, g) for g in GENERATED)]


def worktree_dirty(worktree: Path) -> list[str]:
    """Any change a clean read-only reviewer must not leave: tracked, untracked, or ignored files.

    Ignored files are listed one by one (ls-files), not by directory (status would report a directory
    such as "__pycache__/"). Python's own caches are excepted; anything else ignored is a change."""
    lines = [line for line in git(worktree, "status", "--porcelain").stdout.splitlines() if line.strip()]
    ignored = git(worktree, "ls-files", "--others", "--ignored", "--exclude-standard").stdout.split()
    lines += [f"!! {f}" for f in ignored if not any(fnmatch.fnmatch(f, g) for g in GENERATED)]
    return lines


def run_verify_in(worktree: Path, commands: list[str], log_dir: Path, label: str) -> tuple[bool, list[dict]]:
    """Run the task's verify commands in a worktree; the runner's own result, not the agent's."""
    log_dir.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "PYTEST_ADDOPTS": "-p no:cacheprovider"}
    results = []
    for i, cmd in enumerate(commands, start=1):
        proc = subprocess.run(["bash", "-o", "pipefail", "-c", cmd], cwd=str(worktree),
                              capture_output=True, text=True, env=env, timeout=900)
        log = log_dir / f"{label}-{i}.log"
        log.write_text(f"$ {cmd}\nexit={proc.returncode}\n\n{proc.stdout}{proc.stderr}", encoding="utf-8")
        results.append({"command": cmd, "exit": proc.returncode, "log": str(log)})
        if proc.returncode != 0:
            break
    return all(r["exit"] == 0 for r in results) and len(results) == len(commands), results


def commit_worktree(worktree: Path, files: list[str], message: str) -> str:
    if not worktree_dirty(worktree):
        return git(worktree, "rev-parse", "HEAD").stdout.strip()  # nothing new to commit
    git(worktree, "add", "--", *files)
    env = {**os.environ, "GIT_AUTHOR_NAME": "BANTAY agent layer", "GIT_AUTHOR_EMAIL": "noreply@anthropic.com",
           "GIT_COMMITTER_NAME": "BANTAY agent layer", "GIT_COMMITTER_EMAIL": "noreply@anthropic.com"}
    proc = subprocess.run(["git", "-C", str(worktree), "commit", "-q", "-m", message],
                          capture_output=True, text=True, env=env)
    if proc.returncode != 0:
        raise AgentError(f"commit failed: {proc.stderr.strip()[:200]}")
    return git(worktree, "rev-parse", "HEAD").stdout.strip()
