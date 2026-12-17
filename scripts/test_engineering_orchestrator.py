"""Tests for engineering_orchestrator.py. Standard library only.

Each test builds a temporary repository with its own checkpoint, so nothing
here touches the real checkpoint or any branch.
"""
import contextlib
import io
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import engineering_orchestrator as orch  # noqa: E402

PY = shlex.quote(sys.executable)
PASS_CMD = f"{PY} -c 'import sys; sys.exit(0)'"
FAIL_CMD = f"{PY} -c 'import sys; print(\"boom\"); sys.exit(3)'"
SHA = "c" * 64


def task(tid, **kw):
    base = {"id": tid, "title": f"title {tid}", "requirement": "req", "requires": [], "status": "ready",
            "authority": "executable", "completion": "verify", "verify": [PASS_CMD],
            "limitations": ["lim"], "manual_steps": ["do thing"]}
    base.update(kw)
    return base


def checkpoint(tasks, **extra):
    data = {
        "schema_version": 1, "updated_utc": "2026-12-17T00:00:00Z", "canonical_main_sha": SHA,
        "mode": "synthetic-only", "milestone": "test", "active_task": None, "next_eligible_task": "n",
        "completed": [], "blocked": [], "owner_decisions": [{"id": "D-X", "question": "q", "status": "open"}],
        "branches_and_prs": [], "test_results": [], "agentic_qa": [], "authorization_record": [],
        "tasks": tasks, "defects": [],
    }
    data.update(extra)
    return data


def make_repo(tasks, commit=False, **extra):
    tmp = Path(tempfile.mkdtemp(prefix="orch-test-"))
    (tmp / "engineering").mkdir()
    (tmp / "engineering" / "checkpoint.json").write_text(json.dumps(checkpoint(tasks, **extra), indent=2))
    if commit:
        env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
               "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
        subprocess.run(["git", "init", "-q"], cwd=tmp, check=True)
        subprocess.run(["git", "add", "-A"], cwd=tmp, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=tmp, check=True, env=env)
    return tmp


def run(repo, *argv):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = orch.main(["--repo", str(repo), *argv])
    return code, buf.getvalue()


def load(repo):
    return json.loads((repo / "engineering" / "checkpoint.json").read_text())


def status_of(repo, tid):
    return next(t["status"] for t in load(repo)["tasks"] if t["id"] == tid)


class SelectionTests(unittest.TestCase):
    def test_selects_first_ready_executable_task(self):
        nxt, _ = orch.next_task([task("A"), task("B")])
        self.assertEqual(nxt["id"], "A")

    def test_waits_for_dependency(self):
        nxt, reasons = orch.next_task([task("A", status="blocked", authority="blocked", blocker_ref="X"),
                                       task("B", requires=["A"])])
        self.assertIsNone(nxt)
        self.assertTrue(any("B: waiting for A" in r for r in reasons))

    def test_blocked_and_needs_authorization_never_selected(self):
        nxt, _ = orch.next_task([task("A", status="blocked", authority="needs-authorization", blocker_ref="D")])
        self.assertIsNone(nxt)

    def test_failed_task_is_not_auto_selected(self):
        nxt, reasons = orch.next_task([task("A", status="failed")])
        self.assertIsNone(nxt)
        self.assertTrue(any("failed" in r for r in reasons))

    def test_done_dependency_unblocks(self):
        nxt, _ = orch.next_task([task("A", status="done"), task("B", requires=["A"])])
        self.assertEqual(nxt["id"], "B")


class ValidationTests(unittest.TestCase):
    def test_valid_list_has_no_errors(self):
        self.assertEqual(orch.validate_tasks([task("A"), task("B", requires=["A"])]), [])

    def test_unknown_dependency_rejected(self):
        self.assertTrue(any("unknown" in e for e in orch.validate_tasks([task("A", requires=["Z"])])))

    def test_duplicate_ids_rejected(self):
        self.assertTrue(any("unique" in e for e in orch.validate_tasks([task("A"), task("A")])))

    def test_verify_completion_needs_commands(self):
        self.assertTrue(any("verify command" in e for e in orch.validate_tasks([task("A", verify=[])])))

    def test_blocked_needs_blocker_ref(self):
        self.assertTrue(any("blocker_ref" in e for e in orch.validate_tasks([task("A", status="blocked", authority="blocked")])))

    def test_bad_status_rejected(self):
        self.assertTrue(orch.validate_tasks([task("A", status="finished")]))


class ControlTests(unittest.TestCase):
    def test_pause_refuses_continue_and_resume_clears_it(self):
        repo = make_repo([task("A")])
        self.assertEqual(run(repo, "pause")[0], 0)
        code, out = run(repo, "continue")
        self.assertEqual(code, orch.EXIT_REFUSED)
        self.assertIn("paused", out)
        self.assertEqual(status_of(repo, "A"), "ready")
        self.assertEqual(run(repo, "resume")[0], 0)
        self.assertEqual(status_of(repo, "A"), "done")

    def test_stop_refuses_continue(self):
        repo = make_repo([task("A")])
        run(repo, "stop")
        self.assertEqual(run(repo, "continue")[0], orch.EXIT_REFUSED)
        self.assertEqual(status_of(repo, "A"), "ready")

    def test_unreadable_control_file_fails_safe_to_paused(self):
        repo = make_repo([task("A")])
        (repo / "engineering" / "runtime").mkdir(parents=True)
        (repo / "engineering" / "runtime" / "control.json").write_text("{not json")
        self.assertEqual(run(repo, "continue")[0], orch.EXIT_REFUSED)


class ExecutionTests(unittest.TestCase):
    def test_passing_verify_marks_done_with_evidence(self):
        repo = make_repo([task("A")])
        code, _ = run(repo, "continue")
        self.assertEqual(code, orch.EXIT_OK)
        self.assertEqual(status_of(repo, "A"), "done")
        self.assertTrue(any(c["id"] == "A" and c["evidence"] for c in load(repo)["completed"]))

    def test_failing_verify_marks_failed_records_defect_and_continues_independent_work(self):
        repo = make_repo([task("A", verify=[FAIL_CMD]), task("B")])
        code, _ = run(repo, "continue")
        self.assertEqual(code, orch.EXIT_FAIL)
        self.assertEqual(status_of(repo, "A"), "failed")
        self.assertEqual(status_of(repo, "B"), "done")
        defect = load(repo)["defects"][-1]
        self.assertEqual(defect["task"], "A")
        self.assertEqual(defect["exit"], 3)
        self.assertIn("exit=3", Path(defect["log"]).read_text())

    def test_failed_task_is_not_retried_automatically(self):
        repo = make_repo([task("A", verify=[FAIL_CMD])])
        run(repo, "continue")
        code, out = run(repo, "continue")
        self.assertIn("No eligible task", out)
        self.assertEqual(status_of(repo, "A"), "failed")

    def test_agent_task_writes_spec_and_is_not_marked_done(self):
        repo = make_repo([task("A", completion="agent", verify=[])])
        run(repo, "continue")
        self.assertEqual(status_of(repo, "A"), "awaiting_agent")
        spec = repo / "engineering" / "runtime" / "specs" / "A.md"
        self.assertTrue(spec.exists())
        self.assertIn("title A", spec.read_text())
        self.assertNotIn("A", [c["id"] for c in load(repo)["completed"]])

    def test_run_limit_is_enforced(self):
        tasks = [task(f"T{i}") for i in range(orch.MAX_TASKS_PER_RUN + 2)]
        repo = make_repo(tasks)
        code, out = run(repo, "continue")
        self.assertIn("Run limit", out)
        done = sum(1 for t in load(repo)["tasks"] if t["status"] == "done")
        self.assertEqual(done, orch.MAX_TASKS_PER_RUN)

    def test_invalid_task_list_refuses_to_run(self):
        repo = make_repo([task("A", requires=["Z"])])
        code, out = run(repo, "continue")
        self.assertEqual(code, orch.EXIT_BAD_CHECKPOINT)
        self.assertEqual(status_of(repo, "A"), "ready")


class LockAndRecoveryTests(unittest.TestCase):
    def test_live_lock_from_another_process_refuses(self):
        repo = make_repo([task("A")])
        lock = repo / "engineering" / "runtime" / "run.lock"
        lock.parent.mkdir(parents=True, exist_ok=True)
        lock.write_text(json.dumps({"pid": os.getppid(), "command": "continue", "started": "x"}))
        code, out = run(repo, "continue")
        self.assertEqual(code, orch.EXIT_REFUSED)
        self.assertIn("another run is active", out)
        self.assertEqual(status_of(repo, "A"), "ready")

    def test_stale_lock_is_recovered_and_journaled(self):
        repo = make_repo([task("A")])
        lock = repo / "engineering" / "runtime" / "run.lock"
        lock.parent.mkdir(parents=True, exist_ok=True)
        dead = 2 ** 22 + 12345
        lock.write_text(json.dumps({"pid": dead, "command": "continue", "started": "old"}))
        code, _ = run(repo, "continue")
        self.assertEqual(code, orch.EXIT_OK)
        self.assertEqual(status_of(repo, "A"), "done")
        events = [json.loads(l) for l in (repo / "engineering" / "runtime" / "journal.jsonl").read_text().splitlines()]
        self.assertTrue(any(e.get("event") == "recovered_interrupted_run" and e.get("previous_pid") == dead for e in events))
        self.assertFalse(lock.exists(), "lock must be released after the run")

    def test_lock_released_after_corrupted_checkpoint(self):
        repo = make_repo([task("A")])
        (repo / "engineering" / "checkpoint.json").write_text("{broken")
        code, _ = run(repo, "continue")
        self.assertEqual(code, orch.EXIT_BAD_CHECKPOINT)
        self.assertFalse((repo / "engineering" / "runtime" / "run.lock").exists())

    def test_journal_is_valid_jsonl_with_run_bounds(self):
        repo = make_repo([task("A")])
        run(repo, "continue")
        events = [json.loads(l) for l in (repo / "engineering" / "runtime" / "journal.jsonl").read_text().splitlines()]
        names = [e["event"] for e in events]
        self.assertEqual(names[0], "run_started")
        self.assertIn("task_done", names)
        self.assertEqual(names[-1], "run_finished")


class QATests(unittest.TestCase):
    def setUp(self):
        self.repo = make_repo([task("A", status="ready")], commit=False)

    def commit_all(self, repo):
        env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
               "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
        if not (repo / ".git").exists():
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
        subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "c"], cwd=repo, check=True, env=env)

    def tearDown(self):
        shutil.rmtree(self.repo, ignore_errors=True)

    def test_qa_pass_on_clean_copy_of_head(self):
        run(self.repo, "continue")          # marks A done in the working tree
        self.commit_all(self.repo)
        code, out = run(self.repo, "run-agentic-qa", "A")
        self.assertEqual(code, orch.EXIT_OK, out)
        self.assertIn("PASS", out)
        self.assertEqual(load(self.repo)["agentic_qa"][-1]["result"], "PASS")
        self.assertFalse(load(self.repo)["agentic_qa"][-1]["independence_claimed"])

    def test_qa_fails_when_committed_verify_fails(self):
        repo = make_repo([task("A", verify=[FAIL_CMD], status="ready")])
        self.repo = repo
        self.commit_all(repo)
        code, out = run(repo, "run-agentic-qa", "A")
        self.assertEqual(code, orch.EXIT_FAIL)
        self.assertEqual(load(repo)["agentic_qa"][-1]["result"], "FAIL")

    def test_qa_catches_done_task_without_completion_record(self):
        repo = make_repo([task("A", status="done")])
        self.repo = repo
        self.commit_all(repo)
        code, out = run(repo, "run-agentic-qa", "A")
        self.assertEqual(code, orch.EXIT_FAIL)
        self.assertIn("no completed record", out)

    def test_qa_refuses_agent_task(self):
        repo = make_repo([task("A", completion="agent", verify=[])])
        self.repo = repo
        self.commit_all(repo)
        code, out = run(repo, "run-agentic-qa", "A")
        self.assertEqual(code, orch.EXIT_FAIL)
        self.assertIn("mechanical QA cannot check", out)

    def test_qa_does_not_modify_source_files(self):
        repo = make_repo([task("A", status="ready")])
        self.repo = repo
        (repo / "src.txt").write_text("original")
        self.commit_all(repo)
        run(repo, "run-agentic-qa", "A")
        self.assertEqual((repo / "src.txt").read_text(), "original")

    def test_qa_records_reviewer_context(self):
        repo = make_repo([task("A", status="ready")])
        self.repo = repo
        self.commit_all(repo)
        run(repo, "run-agentic-qa", "A", "--reviewer-context", "separate-context")
        self.assertEqual(load(repo)["agentic_qa"][-1]["reviewer_context"], "separate-context")


class HumanQATests(unittest.TestCase):
    def test_refused_when_task_not_done(self):
        repo = make_repo([task("A")])
        code, out = run(repo, "prepare-human-qa", "A")
        self.assertEqual(code, orch.EXIT_FAIL)
        self.assertIn("not done", out)

    def test_refused_without_pass_qa(self):
        repo = make_repo([task("A", status="done")],
                         completed=[{"id": "A", "summary": "s", "evidence": "e"}])
        code, out = run(repo, "prepare-human-qa", "A")
        self.assertEqual(code, orch.EXIT_FAIL)
        self.assertIn("no PASS agentic QA", out)

    def test_package_written_with_pass_qa_and_not_claimed_as_approval(self):
        repo = make_repo([task("A", status="done")],
                         completed=[{"id": "A", "summary": "s", "evidence": "verify ok"}],
                         agentic_qa=[{"id": "QA-01", "subject": "A abc", "reviewer_context": "same-environment",
                                      "independence_claimed": False, "result": "PASS", "findings": []}])
        code, out = run(repo, "prepare-human-qa", "A")
        self.assertEqual(code, orch.EXIT_OK, out)
        text = Path(out.split(": ", 1)[1].strip()).read_text()
        self.assertIn("Automated QA is not human approval", text)
        self.assertIn("do thing", text)
        self.assertIn("Not assessed", text)


class RobustnessTests(unittest.TestCase):
    def test_missing_checkpoint_exits_2(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            code, out = run(tmp, "status")
            self.assertEqual(code, orch.EXIT_BAD_CHECKPOINT)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_status_is_read_only(self):
        repo = make_repo([task("A")])
        before = (repo / "engineering" / "checkpoint.json").read_text()
        run(repo, "status")
        run(repo, "next")
        self.assertEqual(before, (repo / "engineering" / "checkpoint.json").read_text())
        self.assertFalse((repo / "engineering" / "runtime").exists())

    def test_unknown_command_rejected_by_parser(self):
        repo = make_repo([task("A")])
        with self.assertRaises(SystemExit):
            with contextlib.redirect_stderr(io.StringIO()):
                run(repo, "deploy")


if __name__ == "__main__":
    unittest.main()
