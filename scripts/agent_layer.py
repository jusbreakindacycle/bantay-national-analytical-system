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

Authorization
- Production never starts a real agent. The default executor refuses every call
  (AgentRefused), before any process exists and at zero cost, because no enforced
  runtime attestation exists yet. No environment variable selects, authorizes, or
  disables an executor. Tests inject a TestDoubleExecutor with install_test_executor().

Environment
  BANTAY_RUN_BUDGET_USD  total spend allowed for one pipeline run (default 6.00; must be finite and > 0)

Containment
- A PID namespace (unshare --kill-child) plus a race-safe parent-death check. This is
  process containment only. It is NOT filesystem or network isolation.
"""
from __future__ import annotations

import ctypes
import fnmatch
import hashlib
import json
import math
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


def _reject_constant(token):
    """json.loads accepts NaN/Infinity by default. Accounting data may not contain them."""
    raise ValueError(f"non-finite JSON constant {token}")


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
#
# Production never starts an agent. The default executor refuses, because no enforced runtime attestation
# exists yet (see engineering/agent-runtime-requirements.md). Tests inject a controlled fake through
# install_test_executor(). No environment variable can select, authorize, or disable an executor.

class AgentRefused(AgentError):
    """Rejected before any process started: no model call, so no cost."""


class InvalidReservation(AgentError):
    """The per-call reservation is not a finite, strictly positive number. Nothing was recorded or started."""


class Executor:
    def run(self, argv: list[str], cwd: Path, timeout: float) -> tuple[int | None, str, str, bool]:
        raise NotImplementedError


class RefusingExecutor(Executor):
    def run(self, argv: list[str], cwd: Path, timeout: float) -> tuple[int | None, str, str, bool]:
        raise AgentRefused("real-agent execution is refused: no enforced runtime attestation exists. "
                           "Nothing was started.")


class TestDoubleExecutor(Executor):
    """Base class for controlled fakes. Only subclasses of this may be injected."""


_EXECUTOR: Executor = RefusingExecutor()


def install_test_executor(executor: Executor | None) -> None:
    """EXPLICIT, TRUSTED TEST SEAM. It is not an isolation or authorization mechanism.

    It swaps an in-process object, so anyone who can import this module and call it already runs arbitrary code
    inside the runner; the TestDoubleExecutor type check guards against accidental misuse, not against a
    determined caller. What keeps production safe is that no production entry point calls it: the CLI, the
    orchestrator and the pipeline never do, and no environment variable, command-line flag or configuration
    file selects an executor (tests enforce each of these). None restores the refusing default."""
    global _EXECUTOR
    if executor is None:
        _EXECUTOR = RefusingExecutor()
        return
    if not isinstance(executor, TestDoubleExecutor):
        raise TypeError("only a TestDoubleExecutor may be injected; production runs refuse real agents")
    _EXECUTOR = executor


def agent_command(prompt: str, profile: RoleProfile, budget_usd: float) -> list[str]:
    """The claude argv. The executor decides whether it runs at all; no environment variable chooses the binary."""
    return ["claude", "-p", prompt, "--output-format", "json", "--no-session-persistence",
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
    cost_known: bool = True      # False when the agent did not report a valid actual cost


# Process containment. A PID namespace (unshare --kill-child) plus a parent-death signal. This is NOT
# filesystem or network isolation: the agent can still reach host files and the network.
_PR_SET_PDEATHSIG = 1
_LIBC = None


def _load_libc():
    global _LIBC
    if _LIBC is None:
        _LIBC = ctypes.CDLL("libc.so.6", use_errno=True)
    return _LIBC


# Parent-death lifecycle contract.
# Linux ties PR_SET_PDEATHSIG to the THREAD that created the child, not to the process: the signal is delivered when
# that thread exits. The runner therefore keeps one invariant: the thread that calls contained_spawn() is the same
# thread that waits for the child inside contained_run(), and contained_run() does not return until the tree has
# exited or been killed. No production module starts threads (a test enforces this), so the spawning thread stays
# alive for the child's whole life.
# Guaranteed (and tested): whole-runner death before arming (getppid check) and after arming (PDEATHSIG).
# Documented behaviour (tested): a spawning thread that exits early gets its child killed. That fails safe.
# Not claimed and not tested: a spawning thread that exits between fork and arming. Production cannot reach it,
# because the spawning thread blocks in contained_run(). Callers of contained_spawn() outside contained_run() must
# keep their spawning thread alive until the child has exited.

def _arm_parent_death(libc, expected_parent: int) -> None:
    """Runs in the child after fork and before exec. Race-safe in both orders:
    - the runner dies before this check: the child was re-parented, so getppid() differs and it exits;
    - the runner dies after this check: PR_SET_PDEATHSIG delivers SIGKILL.
    The signal alone is not enough, because it is armed too late when the parent is already gone."""
    if libc.prctl(_PR_SET_PDEATHSIG, signal.SIGKILL, 0, 0, 0) != 0:
        os._exit(96)
    if os.getppid() != expected_parent:
        os._exit(97)


def auto_wrapper() -> tuple:
    """Root gets a plain PID namespace. An unprivileged user needs its own user namespace (uid 0 inside)."""
    if os.geteuid() == 0:
        return ("unshare", "--pid", "--fork", "--kill-child")
    return ("unshare", "--user", "--map-root-user", "--pid", "--fork", "--kill-child")


def contained_spawn(argv: list[str], cwd: Path, wrapper: tuple, *, stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE, pre_arm=None, pass_fds: tuple = ()) -> subprocess.Popen:
    """Start argv inside the wrapper, with the race-safe parent-death check. pre_arm is a test hook that runs
    in the child before the check; production never passes it.

    The calling thread is the thread PR_SET_PDEATHSIG refers to: it must stay alive until the child has exited
    (see the lifecycle contract above)."""
    libc = _load_libc()
    expected = os.getpid()

    def child_setup() -> None:
        if pre_arm is not None:
            pre_arm()
        _arm_parent_death(libc, expected)

    return subprocess.Popen([*wrapper, *argv], cwd=str(cwd), stdout=stdout, stderr=stderr, text=True,
                            start_new_session=True, preexec_fn=child_setup, pass_fds=pass_fds)


def _kill_tree(proc: subprocess.Popen) -> None:
    for action in (lambda: os.killpg(proc.pid, signal.SIGKILL), proc.kill):
        try:
            action()
        except (ProcessLookupError, PermissionError):
            pass


def _probe(wrapper: tuple) -> None:
    """Refuse before any call if the wrapper cannot start. Costs nothing."""
    try:
        proc = contained_spawn(["true"], Path("."), wrapper)
    except OSError as exc:
        raise AgentRefused(f"process-tree wrapper unavailable: {exc}") from exc
    try:
        _, err = proc.communicate(timeout=20)
    except subprocess.TimeoutExpired as exc:
        _kill_tree(proc)
        raise AgentRefused("process-tree wrapper probe timed out") from exc
    if proc.returncode != 0:
        raise AgentRefused(f"process-tree wrapper failed (exit {proc.returncode}): {(err or '').strip()[:200]}")


def wrapper_available() -> bool:
    try:
        _probe(auto_wrapper())
        return True
    except AgentRefused:
        return False


def contained_run(argv: list[str], cwd: Path, timeout: float, wrapper: tuple) -> tuple[int | None, str, str, bool]:
    """Run argv as the root of a process tree. Returns (returncode, stdout, stderr, timed_out).

    Spawns and waits on the SAME thread and does not return until the tree has exited or been killed, which keeps
    the spawning thread alive for the child's whole life (the PDEATHSIG thread invariant above).

    On timeout or interruption the whole tree is killed and partial output is kept. An empty wrapper runs argv
    directly; only test doubles that declare themselves uncontained use that."""
    if wrapper:
        _probe(wrapper)
    try:
        proc = contained_spawn(argv, cwd, wrapper)
    except OSError as exc:
        raise AgentRefused(f"agent executable not started: {exc}") from exc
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


def valid_cost(value) -> float | None:
    """A finite, non-negative number of dollars, or None. Booleans, strings, NaN, infinity and negatives are not costs."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        number = float(value)
    except (OverflowError, ValueError):  # an integer too large for a float is not a usable cost
        return None
    if not math.isfinite(number) or number < 0:
        return None
    return number


def valid_reservation(value) -> float | None:
    """An invocation reservation is stricter than an actual cost: finite and strictly positive.

    A reported cost may legitimately be zero. A zero reservation could not hold any budget back, so a call must
    never start under one."""
    number = valid_cost(value)
    if number is None or number <= 0:
        return None
    return number


def invoke_agent(repo: Path, profile: RoleProfile, prompt: str, cwd: Path, expected: dict,
                 raw_dir: Path, budget_usd: float, executor: Executor | None = None) -> AgentResult:
    reservation = valid_reservation(budget_usd)
    if reservation is None:
        raise InvalidReservation(f"reservation {budget_usd!r} is not finite and strictly positive; nothing was started")
    budget_usd = reservation
    ex = executor or _EXECUTOR
    raw_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%dT%H%M%S")
    raw_path = raw_dir / f"{profile.role}-{stamp}.json"
    cmd = agent_command(prompt, profile, budget_usd)
    # AgentRefused propagates from here, before any process exists: no model call, no cost.
    rc, out, err, timed_out = ex.run(cmd, cwd, profile.timeout_seconds)
    raw_path.write_text(out + ("\n--- stderr ---\n" + err if err else ""), encoding="utf-8")
    if timed_out:
        # The call may have run to completion before the kill: its real cost is unknown, so keep the reservation.
        return AgentResult("timeout", reason=f"no answer within {profile.timeout_seconds}s; process tree killed",
                           cost_usd=budget_usd, cost_known=False, raw_path=str(raw_path))
    try:
        outer = json.loads(out, object_pairs_hook=_no_duplicate_keys)  # a duplicated key is ambiguous
    except (ValueError, RecursionError):
        outer = None
    if not isinstance(outer, dict):
        return AgentResult("error", reason=f"agent output was not a JSON object (exit {rc})",
                           cost_usd=budget_usd, cost_known=False, raw_path=str(raw_path))
    reported = valid_cost(outer.get("total_cost_usd"))
    cost_known = reported is not None
    cost = reported if cost_known else budget_usd  # an invalid or missing cost keeps the full reservation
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

STATUSES = {"running", "completed", "incomplete", "error", "timeout", "quota_limit", "refused",
            "interrupted", "stale"}


class BudgetIntegrityError(AgentError):
    """Attempt history cannot be read or validated, so spend is unknown. Calls are refused until reconciled."""


def _read_record(path: Path) -> object:
    """Parse one attempt record strictly: no duplicate keys (anywhere), no NaN/Infinity constants.
    Anything unreadable or ambiguous raises BudgetIntegrityError; it is never read as empty or as zero."""
    try:
        return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_no_duplicate_keys,
                          parse_constant=_reject_constant)
    except (OSError, ValueError, RecursionError) as exc:
        raise BudgetIntegrityError(f"unreadable attempt record {path.name}: {exc}") from exc


def _check_record(path: Path, rec: object) -> float:
    """Validated spend for one attempt record. Anything invalid or ambiguous raises; it never counts as zero."""
    name = path.name
    if not isinstance(rec, dict):
        raise BudgetIntegrityError(f"attempt record is not an object: {name}")
    status = rec.get("status")
    if not isinstance(status, str) or status not in STATUSES:
        raise BudgetIntegrityError(f"unknown status {status!r} in {name}")
    if "started" in rec and not isinstance(rec["started"], str):
        raise BudgetIntegrityError(f"attempt start time is not a string: {name}")
    reserved = None
    if "reserved_usd" in rec:  # wherever a reservation appears it must be usable
        reserved = valid_reservation(rec["reserved_usd"])
        if reserved is None:
            raise BudgetIntegrityError(f"attempt reservation is not finite and strictly positive: {name}")
    if status == "running":
        if reserved is None:
            raise BudgetIntegrityError(f"running attempt has no valid positive reservation: {name}")
        if "cost_usd" in rec:
            raise BudgetIntegrityError(f"running attempt also states a cost, which is ambiguous: {name}")
        return reserved
    if status == "refused":
        # Refused only before a process started: zero cost, and never marked as invoked.
        if isinstance(rec.get("cost_usd"), bool) or rec.get("cost_usd") != 0 or rec.get("invoked") is True:
            raise BudgetIntegrityError(f"refused attempt must cost zero and not be invoked: {name}")
        return 0.0
    spend = valid_cost(rec.get("cost_usd"))
    if spend is None:
        raise BudgetIntegrityError(f"attempt has no valid cost: {name}")
    if status == "stale":
        if reserved is None:
            raise BudgetIntegrityError(f"stale archive lost its reservation: {name}")
        if spend < reserved:
            raise BudgetIntegrityError(f"stale archive cost is below its reservation: {name}")
    return spend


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
        rec = _read_record(p)
        _check_record(p, rec)  # corrupt history blocks the call; it is never read as empty
        return rec

    def write(self, key: str, record: dict) -> None:
        tmp = self.path(key).with_suffix(".tmp")
        tmp.write_text(json.dumps(record, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8")
        os.replace(tmp, self.path(key))

    def spent(self) -> float:
        return _finite_total(sum(_attempt_spend(p) for p in self.dir.glob("*.json")))


def _finite_total(total: float) -> float:
    """A sum of valid costs can still overflow to infinity. Treat that as unknown spend, not as a number."""
    if not math.isfinite(total):
        raise BudgetIntegrityError("attempt spend total is not finite")
    return total


def _attempt_spend(path: Path, since: str = "") -> float:
    """Spend of one attempt file. Raises BudgetIntegrityError if it is unreadable or invalid. A running attempt
    counts its reservation, because its real cost is unknown. `since` filters by start time, after validation."""
    rec = _read_record(path)
    spend = _check_record(path, rec)
    if since:
        started = rec.get("started")
        if not isinstance(started, str):
            raise BudgetIntegrityError(f"attempt has no start time: {path.name}")
        if started < since:
            return 0.0
    return spend


def spent_since(runtime: Path, since: str) -> float:
    """Spend across ALL tasks for attempts started at or after `since` (one continue run)."""
    total = 0.0
    for p in (runtime / "attempts").glob("*/*.json"):
        total += _attempt_spend(p, since)
    return _finite_total(total)


def input_digest(*parts: str) -> str:
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()[:16]


def run_budget_cap() -> float:
    raw = os.environ.get("BANTAY_RUN_BUDGET_USD", "6.00")
    try:
        value = float(raw)
    except ValueError as exc:
        raise AgentError("BANTAY_RUN_BUDGET_USD must be a number") from exc
    if not math.isfinite(value) or value <= 0:
        raise AgentError("BANTAY_RUN_BUDGET_USD must be a finite number greater than zero")
    return value


def _archive_running(store: AttemptStore, key: str, prior: dict) -> None:
    """A runner ended while this attempt was in flight. Archive it with its reservation still counted.

    The archive is written before the original is removed. A crash between the two steps over-counts the
    reservation (it appears twice). That is the safe direction; it never under-counts."""
    reserved = valid_reservation(prior.get("reserved_usd"))
    if reserved is None:
        raise BudgetIntegrityError(f"cannot archive {key}: its reservation is invalid")
    stamp = time.strftime("%Y%m%dT%H%M%S", time.gmtime())
    archive = store.dir / f"{key}.stale-{stamp}.json"
    n = 1
    while archive.exists():  # two archives in the same second must not overwrite each other (that would under-count)
        n += 1
        archive = store.dir / f"{key}.stale-{stamp}-{n}.json"
    archive.write_text(json.dumps({**prior, "status": "stale", "cost_usd": reserved,
                                   "reason": "runner ended before this attempt finished; reservation kept"},
                                  indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8")
    os.unlink(store.path(key))


def guarded_invoke(store: AttemptStore, key: str, repo: Path, profile: RoleProfile, prompt: str,
                   cwd: Path, expected: dict, digest: str, raw_dir: Path, spend_fn=None,
                   executor: Executor | None = None) -> dict:
    """Run one attempt unless an identical attempt already completed. Records the result either way.

    Only a completed attempt with the same input digest is reused. A refused call (rejected before any process
    started) costs nothing. A call that started without a valid reported cost keeps its full reservation.
    Unreadable or invalid history raises BudgetIntegrityError before anything is started. An invalid reservation
    (profile.budget_usd must be finite and strictly positive) raises InvalidReservation before any record is
    written and before any executor is called."""
    reservation = valid_reservation(profile.budget_usd)
    if reservation is None:
        raise InvalidReservation(f"profile budget_usd {profile.budget_usd!r} is not a finite, strictly positive "
                                 "reservation; nothing was recorded or started")
    prior = store.read(key)  # raises on corrupt history
    if prior and prior.get("status") == "completed" and prior.get("input_digest") == digest:
        return {**prior, "resumed": True}
    if prior and prior.get("status") == "running":
        _archive_running(store, key, prior)
    cap = run_budget_cap()
    spent = spend_fn() if spend_fn else store.spent()
    if spent + reservation > cap:
        raise BudgetExceeded(f"run budget ${cap:.2f} would be exceeded by {key}; spent ${spent:.2f}")
    started = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    store.write(key, {"status": "running", "role": profile.role, "started": started, "input_digest": digest,
                      "reserved_usd": reservation})
    try:
        result = invoke_agent(repo, profile, prompt, cwd, expected, raw_dir, reservation, executor=executor)
    except AgentRefused as exc:
        store.write(key, {"status": "refused", "role": profile.role, "started": started, "input_digest": digest,
                          "cost_usd": 0.0, "invoked": False, "reason": str(exc)})
        raise
    except BaseException as exc:
        store.write(key, {"status": "interrupted", "role": profile.role, "started": started, "input_digest": digest,
                          "cost_usd": reservation, "invoked": True, "reason": repr(exc)})
        raise
    cost = result.cost_usd if result.cost_known else reservation
    record = {"status": result.status, "role": profile.role, "started": started,
              "finished": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "input_digest": digest,
              "cost_usd": cost, "cost_known": result.cost_known, "invoked": True,
              "session_id": result.session_id, "reason": result.reason, "raw_path": result.raw_path,
              "envelope": result.envelope}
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
