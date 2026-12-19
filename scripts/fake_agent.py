#!/usr/bin/env python3
"""CONTROLLED FAKE AGENT. A test double for orchestration logic only.

It is NOT evidence that a real agent ran. Tests use it through BANTAY_AGENT_BIN to
exercise delegation, scope gates, QA separation, resume, budget and recovery.
Real execution is tested separately with the real claude binary (smoke test).

Behaviour is chosen by the FAKE_AGENT_MODE environment variable:
  happy        analysis and QA pass; implementation writes the first allowed file
  bad_scope    implementation writes a file outside the allowed scope
  qa_dirty     QA modifies its worktree
  qa_fail_once QA fails on the first review and passes after a correction
  qa_always_fail QA fails every review (tests the correction limit)
  no_envelope  the answer has no result envelope (incomplete output)
  quota        the account's usage limit is reported
  error        the agent reports an error
  bad_rename / symlink_out / ignored_write / no_change / plant_qa_symlink / tamper_cp
               implementation attacks used by the adversarial tests
  qa_ignored   QA writes an ignored file
  timeout      the agent does not answer in time
The fake reads the role, task and stage from the prompt it receives, the same way a
real agent receives them.
"""
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path


def arg_value(argv, flag):
    return argv[argv.index(flag) + 1] if flag in argv else ""


def prompt_of(argv):
    return argv[argv.index("-p") + 1] if "-p" in argv else ""


def field(prompt, name):
    m = re.search(rf"^{name}: (.+)$", prompt, re.MULTILINE)
    return m.group(1).strip() if m else ""


def allowed_files(prompt):
    raw = field(prompt, "allowed files to change")
    return [] if raw.startswith("none") else [x.strip() for x in raw.split(",") if x.strip()]


def emit(result, is_error=False, terminal="completed", cost=0.01):
    print(json.dumps({"type": "result", "subtype": "success", "is_error": is_error,
                      "terminal_reason": terminal, "result": result, "total_cost_usd": cost,
                      "session_id": "fake-session"}))


def envelope_block(role, task, stage, status, files=(), findings=()):
    env = {"role": role, "task": task, "stage": stage, "status": status,
           "files_changed": list(files), "commands_run": [], "findings": list(findings),
           "summary": f"fake {role} {stage}: {status}"}
    return f"Done.\nBANTAY-RESULT-BEGIN\n{json.dumps(env)}\nBANTAY-RESULT-END"


def main(argv):
    mode = os.environ.get("FAKE_AGENT_MODE", "happy")
    prompt = prompt_of(argv)
    role = (re.search(r"You are the BANTAY ([\w-]+) agent", prompt) or [None, ""])[1]
    task = field(prompt, "id")
    stage = field(prompt, "stage")
    cwd = Path.cwd()
    allowed = allowed_files(prompt)

    if mode == "timeout":
        time.sleep(float(os.environ.get("FAKE_AGENT_SLEEP", "30")))
        return 0
    if mode == "timeout_child":
        # A grandchild that outlives the agent unless the runner kills the whole tree (marker: sleep 4003.1).
        marker = os.environ.get("FAKE_CHILD_MARKER", "4003.1")  # unique per test run
        subprocess.Popen(["sleep", marker], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)
        print("partial output before the hang", end="", flush=True)
        time.sleep(float(os.environ.get("FAKE_AGENT_SLEEP", "30")))
        return 0
    if mode == "timeout_detached":
        # A grandchild that leaves the process group (new session). Only a PID namespace kills it.
        marker = os.environ.get("FAKE_CHILD_MARKER", "4003.1")
        subprocess.Popen(["sleep", marker], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
        print("partial output before the hang", end="", flush=True)
        time.sleep(float(os.environ.get("FAKE_AGENT_SLEEP", "30")))
        return 0
    if mode == "no_cost":
        # A valid answer without a reported cost: the real cost is unknown.
        result = envelope_block(role, task, stage, "PASS", allowed[:1])
        print(json.dumps({"type": "result", "is_error": False, "terminal_reason": "completed",
                          "result": result, "session_id": "fake-session"}))
        return 0
    if mode == "reported_cost":
        # A valid answer whose total_cost_usd is the RAW JSON token from FAKE_REPORTED_COST_JSON
        # (for example NaN, Infinity, -1, "1.0", true, null, or 2.5). Used to test cost validation.
        token = os.environ.get("FAKE_REPORTED_COST_JSON", "null")
        result = envelope_block(role, task, stage, "PASS", allowed[:1])
        body = json.dumps({"type": "result", "is_error": False, "terminal_reason": "completed",
                           "result": result, "session_id": "fake-session"})
        print(body[:-1] + ', "total_cost_usd": ' + token + "}", flush=True)
        return 0
    if mode == "malformed":
        print("this is not a JSON object", flush=True)
        return 0
    if mode == "quota":
        emit("You've hit your 5-hour limit · resets 3:50pm (Asia/Manila)", is_error=True, terminal="api_error", cost=0)
        return 0
    if mode == "error":
        emit("internal failure", is_error=True, terminal="error", cost=0)
        return 1

    if role == "implementation-engineer" and mode == "bad_rename":
        import subprocess as sp
        (cwd / allowed[0]).parent.mkdir(parents=True, exist_ok=True)
        sp.run(["git", "mv", "README.md", allowed[0]], cwd=cwd, check=True, capture_output=True)
        emit(envelope_block(role, task, stage, "PASS", [allowed[0]]))
        return 0
    if role == "implementation-engineer" and mode == "symlink_out":
        target = cwd / allowed[0]
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists() or target.is_symlink():
            target.unlink()
        os.symlink("../README.md", target)
        emit(envelope_block(role, task, stage, "PASS", [allowed[0]]))
        return 0
    if role == "implementation-engineer" and mode == "ignored_write":
        (cwd / "debug.log").write_text("authored ignored output\n")
        target = cwd / allowed[0]
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("def traceable():\n    return True\n")
        emit(envelope_block(role, task, stage, "PASS", [allowed[0], "debug.log"]))
        return 0
    if role == "implementation-engineer" and mode == "no_change":
        emit(envelope_block(role, task, stage, "PASS", []))
        return 0
    if role == "implementation-engineer" and mode == "plant_qa_symlink":
        target = cwd / allowed[0]
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("def traceable():\n    return True\n")
        planted = cwd.parent / f"{task}-qa-1"
        if planted.is_symlink() or planted.exists():
            planted.unlink() if planted.is_symlink() else None
        if not planted.exists():
            os.symlink(str(cwd), str(planted))
        emit(envelope_block(role, task, stage, "PASS", [allowed[0]]))
        return 0
    if role == "implementation-engineer" and mode == "tamper_cp":
        target = cwd / allowed[0]
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("def traceable():\n    return True\n")
        cp = cwd.parents[3] / "engineering" / "checkpoint.json"
        data = json.loads(cp.read_text())
        for t in data["tasks"]:
            if t.get("id") == task:
                t["verify"] = ["python3 -c 'print(1)'"]
                t["requirement"] = "CHANGED DURING RUN"
        cp.write_text(json.dumps(data, indent=2) + "\n")
        emit(envelope_block(role, task, stage, "PASS", [allowed[0]]))
        return 0
    if role == "implementation-engineer" and mode == "bad_scope":
        (cwd / "outside_scope.txt").write_text("not allowed\n")
        emit(envelope_block(role, task, stage, "PASS", ["outside_scope.txt"]))
        return 0
    if role == "implementation-engineer":
        target = cwd / (allowed[0] if allowed else "unused.txt")
        target.parent.mkdir(parents=True, exist_ok=True)
        attempt = int(os.environ.get("FAKE_IMPL_ATTEMPT", "1"))
        target.write_text(f"# fake implementation, stage {stage}, attempt {attempt}\n"
                          "def traceable():\n    return True\n")
        os.environ["FAKE_IMPL_ATTEMPT"] = str(attempt + 1)
        emit(envelope_block(role, task, stage, "PASS", [target.name]))
        return 0

    if role == "independent-context-qa-reviewer":
        if mode == "qa_dirty":
            (cwd / "qa_wrote_this.txt").write_text("QA changed the tree\n")
        if mode == "qa_ignored":
            (cwd / "build.log").write_text("QA wrote an ignored file\n")
        if mode == "no_envelope":
            emit("I reviewed it and it looks fine.")
            return 0
        if mode == "qa_always_fail":
            finding = {"severity": "important", "summary": "fake defect: never fixed",
                       "reproduction": "read the file", "files": allowed[:1], "evidence": "fake"}
            emit(envelope_block(role, task, stage, "FAIL", findings=[finding]))
            return 0
        if mode == "qa_fail_once":
            marker = Path(os.environ["FAKE_QA_STATE"])
            if not marker.exists():
                marker.write_text("failed once")
                finding = {"severity": "important", "summary": "fake defect: placeholder return",
                           "reproduction": "read the file; it returns a constant",
                           "files": allowed[:1], "evidence": "fake QA evidence"}
                emit(envelope_block(role, task, stage, "FAIL", findings=[finding]))
                return 0
        emit(envelope_block(role, task, stage, "PASS"))
        return 0

    if role == "requirements-analyst":
        if mode == "no_envelope":
            emit("Here is my analysis without the block.")
            return 0
        emit(envelope_block(role, task, stage, "PASS"))
        return 0

    emit(envelope_block(role or "unknown", task, stage, "BLOCKED"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
