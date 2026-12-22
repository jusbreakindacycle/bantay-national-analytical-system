"""Tests for engineering_orchestrator.py. Standard library only.

Each test builds a temporary repository with its own checkpoint, so nothing
here touches the real checkpoint or any branch. Tests run the real execution
path (subprocesses, git, file locks), not only source inspection.
"""
import contextlib
import hashlib
import io
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import engineering_orchestrator as orch  # noqa: E402

PY = shlex.quote(sys.executable)
PASS_CMD = f"{PY} -c 'import sys; sys.exit(0)'"
FAIL_CMD = f"{PY} -c 'import sys; print(\"boom\"); sys.exit(3)'"
SHA = "c" * 64
ENV = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
       "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}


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


def write_checkpoint(repo, data):
    (repo / "engineering" / "checkpoint.json").write_text(json.dumps(data, indent=2))


def commit_all(repo, msg="change"):
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-q", "-m", msg, "--allow-empty"], cwd=repo, check=True, env=ENV)


def make_repo(tasks, commit=False, files=None, **extra):
    tmp = Path(tempfile.mkdtemp(prefix="orch-test-"))
    (tmp / "engineering").mkdir()
    write_checkpoint(tmp, checkpoint(tasks, **extra))
    for name, text in (files or {}).items():
        (tmp / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp / name).write_text(text)
    if commit:
        (tmp / ".gitignore").write_text("engineering/runtime/\n__pycache__/\n*.pyc\n")
        subprocess.run(["git", "init", "-q"], cwd=tmp, check=True)
        commit_all(tmp, "init")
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


def sha_file(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class SelectionTests(unittest.TestCase):
    def test_selects_first_ready_executable_task(self):
        nxt, _ = orch.next_task([task("A"), task("B")])
        self.assertEqual(nxt["id"], "A")

    def test_waits_for_dependency(self):
        nxt, reasons = orch.next_task([task("A", status="awaiting_agent"), task("B", requires=["A"])])
        self.assertIsNone(nxt)
        self.assertTrue(any("B: waiting for A" in r for r in reasons))

    def test_blocked_and_needs_authorization_never_selected(self):
        nxt, _ = orch.next_task([task("A", status="blocked", blocker_ref="D-02"),
                                 task("B", authority="needs-authorization")])
        self.assertIsNone(nxt)

    def test_failed_task_is_not_auto_selected(self):
        nxt, _ = orch.next_task([task("A", status="failed")])
        self.assertIsNone(nxt)

    def test_done_dependency_unblocks(self):
        nxt, _ = orch.next_task([task("A", status="done"), task("B", requires=["A"])])
        self.assertEqual(nxt["id"], "B")


class ValidationTests(unittest.TestCase):
    def test_valid_list_has_no_errors(self):
        self.assertEqual(orch.validate_tasks([task("A"), task("B", requires=["A"])]), [])

    def test_unknown_dependency_rejected(self):
        self.assertTrue(orch.validate_tasks([task("A", requires=["Z"])]))

    def test_duplicate_ids_rejected(self):
        self.assertTrue(orch.validate_tasks([task("A"), task("A")]))

    def test_verify_completion_needs_commands(self):
        self.assertTrue(orch.validate_tasks([task("A", verify=[])]))

    def test_blocked_needs_blocker_ref(self):
        self.assertTrue(orch.validate_tasks([task("A", status="blocked")]))

    def test_bad_status_rejected(self):
        self.assertTrue(orch.validate_tasks([task("A", status="bogus")]))

    # findings M1, M2, I2, M3, I1 (trivial verify), I7 (ids)
    def test_self_require_rejected(self):
        self.assertTrue(any("itself" in e for e in orch.validate_tasks([task("A", requires=["A"])])))

    def test_dependency_cycle_rejected(self):
        errors = orch.validate_tasks([task("A", requires=["B"]), task("B", requires=["A"])])
        self.assertTrue(any("cycle" in e for e in errors))

    def test_done_task_with_unmet_requirement_rejected(self):
        errors = orch.validate_tasks([task("A"), task("B", status="done", requires=["A"])])
        self.assertTrue(any("marked done but requires A" in e for e in errors))

    def test_empty_verify_string_rejected(self):
        self.assertTrue(orch.validate_tasks([task("A", verify=[""])]))

    def test_non_string_verify_rejected(self):
        self.assertTrue(orch.validate_tasks([task("A", verify=[1])]))
        self.assertTrue(orch.validate_tasks([task("A", verify="not a list")]))

    def test_trivially_passing_verify_rejected(self):
        self.assertTrue(orch.validate_tasks([task("A", verify=["echo 'FAIL: x'"])]))
        self.assertTrue(orch.validate_tasks([task("A", verify=["true"])]))

    def test_unsafe_task_id_rejected(self):
        self.assertTrue(orch.validate_tasks([task("../../escape")]))
        self.assertTrue(orch.validate_tasks([task("")]))

    def test_missing_tasks_key_is_an_error(self):  # finding M4
        data = checkpoint([task("A")])
        del data["tasks"]
        self.assertTrue(any("no 'tasks'" in e for e in orch.validate_full(data)))


    def test_blocker_ids_are_separate_from_task_ids(self):
        data = checkpoint([task("BLK-ACCESS")], blocked=[
            {"id": "BLK-ACCESS", "blocker": "wait", "decision_ref": "D-X", "task_refs": ["BLK-ACCESS"]}
        ])
        errors = orch.validate_full(data)
        self.assertTrue(any("collides with a task id" in e for e in errors))

    def test_duplicate_blocker_ids_are_rejected(self):
        blocker = {"id": "BLK-ACCESS", "blocker": "wait", "decision_ref": "D-X", "task_refs": ["T-01"]}
        data = checkpoint([task("T-01", status="blocked", authority="blocked", blocker_ref="BLK-ACCESS")],
                          blocked=[dict(blocker), dict(blocker)])
        errors = orch.validate_full(data)
        self.assertTrue(any("duplicate blocker id" in e for e in errors))

    def test_blocker_task_and_decision_references_must_exist(self):
        data = checkpoint([task("T-01")], blocked=[
            {"id": "BLK-ACCESS", "blocker": "wait", "decision_ref": "D-MISSING",
             "task_refs": ["T-MISSING"]}
        ])
        errors = orch.validate_full(data)
        self.assertTrue(any("does not reference an owner decision" in e for e in errors))
        self.assertTrue(any("unknown task" in e for e in errors))

    def test_blocked_task_must_reference_a_real_blocker(self):
        data = checkpoint([task("T-01", status="blocked", authority="blocked", blocker_ref="BLK-MISSING")])
        errors = orch.validate_full(data)
        self.assertTrue(any("blocker_ref" in e for e in errors))

    def test_well_formed_blocker_records_validate(self):
        data = checkpoint([task("T-01", status="blocked", authority="blocked", blocker_ref="BLK-ACCESS")],
                          blocked=[{"id": "BLK-ACCESS", "blocker": "wait", "decision_ref": "D-X",
                                    "task_refs": ["T-01"]}])
        self.assertEqual(orch.validate_full(data), [])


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

    def test_unreadable_control_file_fails_safe_to_paused(self):
        repo = make_repo([task("A")])
        (repo / "engineering" / "runtime").mkdir(parents=True)
        (repo / "engineering" / "runtime" / "control.json").write_text("{not json")
        self.assertEqual(run(repo, "continue")[0], orch.EXIT_REFUSED)

    def test_non_object_control_file_fails_safe_to_paused(self):  # finding M5
        repo = make_repo([task("A")])
        (repo / "engineering" / "runtime").mkdir(parents=True)
        (repo / "engineering" / "runtime" / "control.json").write_text("[1, 2]")
        self.assertEqual(run(repo, "continue")[0], orch.EXIT_REFUSED)
        self.assertEqual(status_of(repo, "A"), "ready")

    def test_pause_works_while_another_run_holds_the_lock(self):  # pause must not wait for a run
        repo = make_repo([task("A")])
        holder = self._hold_lock(repo)
        try:
            self.assertEqual(run(repo, "pause")[0], 0)
        finally:
            holder.kill()
            holder.wait()

    def _hold_lock(self, repo):
        (repo / "engineering" / "runtime").mkdir(parents=True, exist_ok=True)
        child = subprocess.Popen([sys.executable, "-c", (
            "import fcntl,sys,time\n"
            f"f=open({str(repo / 'engineering' / 'runtime' / 'run.lock')!r},'a+')\n"
            "fcntl.flock(f, fcntl.LOCK_EX)\nprint('locked', flush=True)\ntime.sleep(60)\n")],
            stdout=subprocess.PIPE, text=True)
        self.assertEqual(child.stdout.readline().strip(), "locked")
        return child


class RunTests(unittest.TestCase):
    def test_passing_verify_marks_done_with_evidence(self):
        repo = make_repo([task("A")])
        self.assertEqual(run(repo, "continue")[0], 0)
        self.assertEqual(status_of(repo, "A"), "done")
        self.assertIn("exit 0", load(repo)["completed"][-1]["evidence"])

    def test_failing_verify_marks_failed_records_defect_and_continues_independent_work(self):
        repo = make_repo([task("A", verify=[FAIL_CMD]), task("B")])
        code, _ = run(repo, "continue")
        self.assertEqual(code, orch.EXIT_FAIL)
        self.assertEqual(status_of(repo, "A"), "failed")
        self.assertEqual(status_of(repo, "B"), "done")
        self.assertEqual(load(repo)["defects"][0]["task"], "A")

    def test_failed_task_is_not_retried_automatically(self):
        repo = make_repo([task("A", verify=[FAIL_CMD])])
        run(repo, "continue")
        code, _ = run(repo, "continue")
        self.assertEqual(code, orch.EXIT_OK)
        self.assertEqual(status_of(repo, "A"), "failed")

    def test_pipeline_failure_is_a_failure(self):  # finding I1: `false | cat` must not pass
        repo = make_repo([task("A", verify=["false | cat"])])
        self.assertEqual(run(repo, "continue")[0], orch.EXIT_FAIL)
        self.assertEqual(status_of(repo, "A"), "failed")

    def test_agent_task_writes_spec_and_is_not_marked_done(self):
        repo = make_repo([task("A", completion="agent", verify=None)])
        os.environ["BANTAY_DELEGATE"] = "0"  # the spec-only path; delegation is tested in test_agent_layer.py
        try:
            run(repo, "continue")
        finally:
            os.environ.pop("BANTAY_DELEGATE", None)
        self.assertEqual(status_of(repo, "A"), "awaiting_agent")
        self.assertTrue((repo / "engineering" / "runtime" / "specs" / "A.md").exists())

    def test_run_limit_is_enforced(self):
        old = orch.MAX_TASKS_PER_RUN
        orch.MAX_TASKS_PER_RUN = 2
        try:
            repo = make_repo([task("A"), task("B"), task("C")])
            run(repo, "continue")
            self.assertEqual(status_of(repo, "C"), "ready")
        finally:
            orch.MAX_TASKS_PER_RUN = old

    def test_invalid_task_list_refuses_to_run(self):
        repo = make_repo([task("A", requires=["Z"])])
        self.assertEqual(run(repo, "continue")[0], orch.EXIT_BAD_CHECKPOINT)
        self.assertEqual(status_of(repo, "A"), "ready")

    def test_unsafe_task_id_in_checkpoint_refuses_to_run(self):  # finding I7
        repo = make_repo([task("../../escape")])
        self.assertEqual(run(repo, "continue")[0], orch.EXIT_BAD_CHECKPOINT)
        self.assertFalse((repo.parent / "escape").exists())

    def test_edit_made_during_verify_is_not_lost(self):  # finding I4
        repo = make_repo([task("A"), task("B")])
        mutator = repo / "mutate.py"
        mutator.write_text(
            "import json, pathlib\n"
            "p = pathlib.Path('engineering/checkpoint.json')\n"
            "d = json.loads(p.read_text())\n"
            "d['owner_decisions'].append({'id': 'D-NEW', 'question': 'added during run', 'status': 'open'})\n"
            "p.write_text(json.dumps(d, indent=2))\n")
        task_a = next(t for t in load(repo)["tasks"] if t["id"] == "A")
        task_a["verify"] = [f"{PY} mutate.py"]
        data = load(repo)
        data["tasks"][0] = task_a
        write_checkpoint(repo, data)
        self.assertEqual(run(repo, "continue")[0], 0)
        after = load(repo)
        self.assertIn("D-NEW", [d["id"] for d in after["owner_decisions"]])
        self.assertEqual(status_of(repo, "A"), "done")

    def test_task_changed_during_verify_is_not_overwritten(self):  # finding I4 (conflict path)
        repo = make_repo([task("A")])
        mutator = repo / "mutate.py"
        mutator.write_text(
            "import json, pathlib\n"
            "p = pathlib.Path('engineering/checkpoint.json')\n"
            "d = json.loads(p.read_text())\n"
            "d['tasks'][0]['status'] = 'blocked'\n"
            "d['tasks'][0]['blocker_ref'] = 'BLK-D-02'\n"
            "d['blocked'].append({'id': 'BLK-D-02', 'blocker': 'owner edit', 'decision_ref': 'D-X', 'task_refs': ['A']})\n"
            "p.write_text(json.dumps(d, indent=2))\n")
        data = load(repo)
        data["tasks"][0]["verify"] = [f"{PY} mutate.py"]
        write_checkpoint(repo, data)
        code, _ = run(repo, "continue")
        self.assertEqual(code, orch.EXIT_FAIL)
        self.assertEqual(status_of(repo, "A"), "blocked")  # the human's change survives

    def test_stale_lock_file_without_holder_is_recovered_and_journaled(self):
        repo = make_repo([task("A")])
        (repo / "engineering" / "runtime").mkdir(parents=True)
        (repo / "engineering" / "runtime" / "run.lock").write_text(
            json.dumps({"state": "active", "pid": 999999, "command": "continue", "started": "old"}))
        self.assertEqual(run(repo, "continue")[0], 0)
        journal = (repo / "engineering" / "runtime" / "journal.jsonl").read_text()
        self.assertIn("recovered_interrupted_run", journal)

    def test_live_lock_from_another_process_refuses(self):  # finding I3: real cross-process exclusion
        repo = make_repo([task("A")])
        (repo / "engineering" / "runtime").mkdir(parents=True)
        holder = self._hold_lock(repo)
        try:
            code, out = run(repo, "continue")
            self.assertEqual(code, orch.EXIT_REFUSED)
            self.assertIn("another run is active", out)
            self.assertEqual(status_of(repo, "A"), "ready")
        finally:
            holder.kill()
            holder.wait()

    def test_lock_released_after_refused_run(self):
        repo = make_repo([task("A")])
        write_checkpoint(repo, {"not": "a checkpoint"})
        run(repo, "continue")
        write_checkpoint(repo, checkpoint([task("A")]))
        self.assertEqual(run(repo, "continue")[0], 0)

    def test_journal_is_valid_jsonl(self):
        repo = make_repo([task("A")])
        run(repo, "continue")
        lines = (repo / "engineering" / "runtime" / "journal.jsonl").read_text().splitlines()
        events = [json.loads(line)["event"] for line in lines]
        self.assertIn("run_started", events)
        self.assertIn("task_done", events)
        self.assertEqual(events[-1], "run_finished")

    def _hold_lock(self, repo):
        (repo / "engineering" / "runtime").mkdir(parents=True, exist_ok=True)
        child = subprocess.Popen([sys.executable, "-c", (
            "import fcntl,sys,time\n"
            f"f=open({str(repo / 'engineering' / 'runtime' / 'run.lock')!r},'a+')\n"
            "fcntl.flock(f, fcntl.LOCK_EX)\nprint('locked', flush=True)\ntime.sleep(60)\n")],
            stdout=subprocess.PIPE, text=True)
        self.assertEqual(child.stdout.readline().strip(), "locked")
        return child


class QaTests(unittest.TestCase):
    def test_qa_pass_on_clean_copy_of_head(self):
        repo = make_repo([task("A")], commit=True)
        code, out = run(repo, "run-agentic-qa", "A")
        self.assertEqual(code, 0, out)
        self.assertEqual(load(repo)["agentic_qa"][-1]["result"], "PASS")

    def test_qa_fails_when_committed_verify_fails(self):
        repo = make_repo([task("A", verify=[FAIL_CMD])], commit=True)
        self.assertEqual(run(repo, "run-agentic-qa", "A")[0], orch.EXIT_FAIL)
        self.assertEqual(load(repo)["agentic_qa"][-1]["result"], "FAIL")

    def test_qa_fail_not_masked_by_word_uncommitted(self):  # finding C1
        cmd = f"{PY} -c 'import sys; print(\"uncommitted\"); sys.exit(3)'"
        repo = make_repo([task("A", verify=[cmd])], commit=True)
        (repo / "scratch.txt").write_text("dirty")  # real dirty tree as well
        self.assertEqual(run(repo, "run-agentic-qa", "A")[0], orch.EXIT_FAIL)
        self.assertEqual(load(repo)["agentic_qa"][-1]["result"], "FAIL")

    def test_qa_reads_verify_from_committed_checkpoint_not_working_tree(self):  # finding I6
        repo = make_repo([task("A")], commit=True)
        data = load(repo)
        data["tasks"][0]["verify"] = [FAIL_CMD]  # uncommitted edit that would fail
        write_checkpoint(repo, data)
        self.assertEqual(run(repo, "run-agentic-qa", "A")[0], 0)
        record = load(repo)["agentic_qa"][-1]
        self.assertEqual(record["verify"], [PASS_CMD])
        self.assertTrue(record["dirty_tree"])

    def test_qa_does_not_modify_source_files(self):  # finding I6
        cmd = f"{PY} -c \"open('README.txt','w').write('tampered')\""
        repo = make_repo([task("A", verify=[cmd])], commit=True, files={"README.txt": "original"})
        before = sha_file(repo / "README.txt")
        run(repo, "run-agentic-qa", "A")
        self.assertEqual(sha_file(repo / "README.txt"), before)
        source_changes = [l for l in git_status(repo).splitlines() if not l.split(None, 1)[1].startswith("engineering/")]
        self.assertEqual(source_changes, [])

    def test_qa_extraction_is_outside_the_repository(self):  # finding I6
        repo = make_repo([task("A")], commit=True)
        run(repo, "run-agentic-qa", "A")
        self.assertFalse((repo / "engineering" / "runtime" / "qa").exists())

    def test_qa_records_reviewer_context_and_no_independence_claim(self):
        repo = make_repo([task("A")], commit=True)
        run(repo, "run-agentic-qa", "A", "--reviewer-context", "separate-context")
        record = load(repo)["agentic_qa"][-1]
        self.assertEqual(record["reviewer_context"], "separate-context")
        self.assertFalse(record["independence_claimed"])

    def test_qa_catches_done_task_without_completion_record(self):
        repo = make_repo([task("A", status="done")], commit=True)
        self.assertEqual(run(repo, "run-agentic-qa", "A")[0], orch.EXIT_FAIL)
        findings = load(repo)["agentic_qa"][-1]["findings"]
        self.assertTrue(any(f["blocking"] and "no completed record" in f["text"] for f in findings))

    def test_qa_refuses_agent_task(self):
        repo = make_repo([task("A", completion="agent", verify=None)], commit=True)
        self.assertEqual(run(repo, "run-agentic-qa", "A")[0], orch.EXIT_FAIL)

    def test_qa_rejects_unsafe_task_id(self):  # finding I7
        repo = make_repo([task("A")], commit=True)
        code, out = run(repo, "run-agentic-qa", "../../x")
        self.assertEqual(code, orch.EXIT_INVALID_REQUEST)
        self.assertIn("Invalid task id", out)

    def test_qa_unknown_task_is_invalid_request(self):
        repo = make_repo([task("A")], commit=True)
        self.assertEqual(run(repo, "run-agentic-qa", "Z")[0], orch.EXIT_INVALID_REQUEST)


class HumanQaTests(unittest.TestCase):
    def _done_repo(self):
        repo = make_repo([task("A", status="done", manual_steps=["open it"])], commit=True,
                         completed=[{"id": "A", "summary": "t", "evidence": "e", "logs": "l"}])
        return repo

    def test_refused_when_task_not_done(self):
        repo = make_repo([task("A")], commit=True)
        code, out = run(repo, "prepare-human-qa", "A")
        self.assertEqual(code, orch.EXIT_REFUSED)
        self.assertIn("not done", out)

    def test_refused_without_qa_record(self):
        repo = self._done_repo()
        code, out = run(repo, "prepare-human-qa", "A")
        self.assertEqual(code, orch.EXIT_REFUSED)
        self.assertIn("no committed agentic QA record", out)

    def test_package_written_with_pass_qa_and_not_claimed_as_approval(self):
        repo = self._done_repo()
        run(repo, "run-agentic-qa", "A")
        commit_all(repo, "record QA")
        code, _ = run(repo, "prepare-human-qa", "A")
        self.assertEqual(code, 0)
        text = (repo / "engineering" / "runtime" / "human-qa" / "A.md").read_text()
        self.assertIn("Automated QA is not human approval", text)
        self.assertIn("Not assessed", text)

    def test_stale_pass_refused_after_verify_changes(self):  # finding I5 (verify list)
        repo = self._done_repo()
        run(repo, "run-agentic-qa", "A")
        commit_all(repo, "record QA")
        data = load(repo)
        data["tasks"][0]["verify"] = [FAIL_CMD]
        write_checkpoint(repo, data)
        code, out = run(repo, "prepare-human-qa", "A")
        self.assertEqual(code, orch.EXIT_REFUSED)
        self.assertIn("verify commands changed", out)

    def test_stale_pass_refused_after_code_commit(self):  # finding I5 (code changed)
        repo = self._done_repo()
        run(repo, "run-agentic-qa", "A")
        commit_all_after = repo / "change.txt"
        commit_all_after.write_text("new code")
        commit_all(repo, "code change")
        code, out = run(repo, "prepare-human-qa", "A")
        self.assertEqual(code, orch.EXIT_REFUSED)
        self.assertIn("code changed since QA", out)

    def test_checkpoint_only_commit_keeps_pass_current(self):  # record commits must not invalidate QA
        repo = self._done_repo()
        run(repo, "run-agentic-qa", "A")
        commit_all(repo, "record QA")
        self.assertEqual(run(repo, "prepare-human-qa", "A")[0], 0)

    def test_latest_fail_refuses_even_if_older_pass_exists(self):
        repo = self._done_repo()
        run(repo, "run-agentic-qa", "A")
        commit_all(repo, "record QA")
        data = load(repo)
        data["tasks"][0]["verify"] = [FAIL_CMD]
        write_checkpoint(repo, data)
        commit_all(repo, "bad verify")
        run(repo, "run-agentic-qa", "A")
        code, _ = run(repo, "prepare-human-qa", "A")
        self.assertEqual(code, orch.EXIT_REFUSED)

    def test_unknown_task_is_invalid_request(self):
        repo = self._done_repo()
        self.assertEqual(run(repo, "prepare-human-qa", "Z")[0], orch.EXIT_INVALID_REQUEST)


class StatusAndNextTests(unittest.TestCase):
    def test_status_is_read_only(self):
        repo = make_repo([task("A")], commit=True)
        cp = repo / "engineering" / "checkpoint.json"
        before = sha_file(cp)
        self.assertEqual(run(repo, "status")[0], 0)
        self.assertEqual(run(repo, "next")[0], 0)
        self.assertEqual(sha_file(cp), before)
        self.assertFalse((repo / "engineering" / "runtime").exists())

    def test_status_reports_missing_tasks_as_error(self):  # finding M4
        repo = make_repo([task("A")])
        data = load(repo)
        del data["tasks"]
        write_checkpoint(repo, data)
        self.assertEqual(run(repo, "status")[0], orch.EXIT_BAD_CHECKPOINT)

    def test_read_only_commands_do_not_write_bytecode(self):  # finding M6
        repo = make_repo([task("A")], commit=True)
        scripts = repo / "scripts"
        scripts.mkdir()
        for name in ("engineering_orchestrator.py", "engineering_status.py"):
            shutil.copy(Path(__file__).parent / name, scripts / name)
        env = {k: v for k, v in os.environ.items() if k != "PYTHONDONTWRITEBYTECODE"}
        subprocess.run([sys.executable, str(scripts / "engineering_orchestrator.py"), "--repo", str(repo), "status"],
                       env=env, capture_output=True, check=False)
        subprocess.run([sys.executable, str(scripts / "engineering_orchestrator.py"), "--repo", str(repo), "next"],
                       env=env, capture_output=True, check=False)
        self.assertFalse((scripts / "__pycache__").exists())

    def test_missing_checkpoint_exits_2(self):
        repo = Path(tempfile.mkdtemp(prefix="orch-test-"))
        self.assertEqual(run(repo, "status")[0], orch.EXIT_BAD_CHECKPOINT)

    def test_unknown_command_rejected_by_parser(self):
        with self.assertRaises(SystemExit):
            with contextlib.redirect_stderr(io.StringIO()):
                orch.build_parser().parse_args(["bogus"])


class Round2RegressionTests(unittest.TestCase):
    """One test per finding from the second adversarial review (findings 1-13)."""

    def _qa_committed_repo(self, tid="A", **kw):
        repo = make_repo([task(tid, status="done", **kw)], commit=True,
                         completed=[{"id": tid, "summary": "t", "evidence": "e", "logs": "l"}])
        run(repo, "run-agentic-qa", tid)
        commit_all(repo, "record QA")
        return repo

    # finding 1: stale PASS accepted when code changed only in the working tree
    def test_uncommitted_code_change_refuses_human_qa(self):
        repo = self._qa_committed_repo()
        (repo / "app.py").write_text("print('new, not committed')\n")
        code, out = run(repo, "prepare-human-qa", "A")
        self.assertEqual(code, orch.EXIT_REFUSED)
        self.assertIn("uncommitted code changes", out)

    # finding 2: verify strings that mask a failing status
    def test_masking_verify_commands_rejected_at_validation(self):
        for cmd in ["false; true", "false || true", "(echo ok)", "echo a\nfalse", "false ; echo x"]:
            with self.subTest(cmd=cmd):
                self.assertTrue(orch.validate_tasks([task("A", verify=[cmd])]), cmd)

    def test_quoted_semicolon_is_not_a_masking_operator(self):
        self.assertEqual(orch.validate_tasks([task("A", verify=[PASS_CMD])]), [])

    def test_pipes_and_conjunction_still_allowed(self):
        for cmd in ["false | cat", "false && true", "grep x f 2>&1 | tail -1"]:
            with self.subTest(cmd=cmd):
                self.assertEqual(orch.validate_tasks([task("A", verify=[cmd])]), [], cmd)

    # finding 3: a control object without a known state fails open
    def test_control_object_without_state_fails_safe(self):
        for body in ['{}', '{"state": null}', '{"stat": "paused"}', '{"state": "PAUSED"}']:
            with self.subTest(body=body):
                repo = make_repo([task("A")])
                (repo / "engineering" / "runtime").mkdir(parents=True)
                (repo / "engineering" / "runtime" / "control.json").write_text(body)
                self.assertEqual(run(repo, "continue")[0], orch.EXIT_REFUSED)
                self.assertEqual(status_of(repo, "A"), "ready")

    # finding 4: an uncommitted or rewritten QA record must not pass the gate
    def test_uncommitted_qa_record_does_not_pass_gate(self):
        repo = make_repo([task("A", status="done")], commit=True,
                         completed=[{"id": "A", "summary": "t", "evidence": "e", "logs": "l"}])
        run(repo, "run-agentic-qa", "A")  # record exists only in the working tree
        code, out = run(repo, "prepare-human-qa", "A")
        self.assertEqual(code, orch.EXIT_REFUSED)
        self.assertIn("no committed agentic QA record", out)

    def test_working_tree_rewrite_of_committed_record_does_not_change_gate(self):
        repo = self._qa_committed_repo()
        data = load(repo)
        data["agentic_qa"][-1]["result"] = "FAIL"  # local edit; the committed PASS is what counts
        write_checkpoint(repo, data)
        self.assertEqual(run(repo, "prepare-human-qa", "A")[0], 0)

    # finding 6: verify list changed while the task ran
    def test_verify_changed_during_run_is_not_recorded_as_done(self):
        repo = make_repo([task("A")])
        new_cmd = f"{PY} -c 'print(1)'"
        mutator = repo / "mutate.py"
        mutator.write_text(
            "import json, pathlib\n"
            "p = pathlib.Path('engineering/checkpoint.json')\n"
            "d = json.loads(p.read_text())\n"
            f"d['tasks'][0]['verify'] = {json.dumps([new_cmd])}\n"
            "p.write_text(json.dumps(d, indent=2))\n")
        data = load(repo)
        data["tasks"][0]["verify"] = [f"{PY} mutate.py"]
        write_checkpoint(repo, data)
        run(repo, "continue")
        journal = (repo / "engineering" / "runtime" / "journal.jsonl").read_text()
        self.assertIn("conflict_ignored", journal)  # the first result was not recorded against new work
        evidence = " ".join(c["evidence"] for c in load(repo)["completed"])
        self.assertNotIn("mutate.py", evidence)  # the old command never counts as the result of the new one

    # finding 7: unhashable ids/status crash with a traceback
    def test_unhashable_task_fields_exit_2_without_traceback(self):
        for bad in [{"id": ["A"]}, {"status": ["ready"]}, {"completion": {"x": 1}}]:
            with self.subTest(bad=bad):
                repo = make_repo([task("A", **bad)])
                code, out = run(repo, "status")
                self.assertEqual(code, orch.EXIT_BAD_CHECKPOINT)
                self.assertIn("Checkpoint errors", out)  # a named validation error, not a generic crash
                self.assertRegex(out, r"must (match|be one of)")

    # finding 8: completion "none" crashed the runner
    def test_completion_none_is_never_auto_run(self):
        repo = make_repo([task("A", completion="none", verify=[])])
        self.assertEqual(run(repo, "continue")[0], orch.EXIT_OK)
        self.assertEqual(status_of(repo, "A"), "ready")

    # finding 9: a runtime file forced into a commit must count as a code change
    def test_forced_runtime_commit_counts_as_code_change(self):
        repo = self._qa_committed_repo()
        (repo / "engineering" / "runtime").mkdir(parents=True, exist_ok=True)
        (repo / "engineering" / "runtime" / "sneaky.py").write_text("print('x')\n")
        subprocess.run(["git", "add", "-f", "engineering/runtime/sneaky.py"], cwd=repo, check=True)
        commit_all(repo, "force-add runtime file")
        self.assertEqual(run(repo, "prepare-human-qa", "A")[0], orch.EXIT_REFUSED)

    # finding 10: a trailing newline must not pass the id pattern
    def test_trailing_newline_task_id_rejected(self):
        self.assertTrue(orch.validate_tasks([task("A\n")]))
        repo = make_repo([task("A")], commit=True)
        code, out = run(repo, "run-agentic-qa", "A\n")
        self.assertEqual(code, orch.EXIT_INVALID_REQUEST)
        self.assertIn("Invalid task id", out)  # refused by the id check, not by "unknown task"

    # finding 11: exit codes
    def test_bad_option_is_invalid_request_exit_4(self):
        repo = make_repo([task("A")], commit=True)
        with contextlib.redirect_stderr(io.StringIO()):
            code, _ = run(repo, "run-agentic-qa", "A", "--reviewer-context", "bogus")
        self.assertEqual(code, orch.EXIT_INVALID_REQUEST)

    def test_invalid_committed_checkpoint_is_exit_2_with_no_record(self):
        repo = make_repo([task("A")], commit=True)
        bad = checkpoint([task("A")])
        del bad["tasks"]
        write_checkpoint(repo, bad)
        commit_all(repo, "break the checkpoint")
        self.assertEqual(run(repo, "run-agentic-qa", "A")[0], orch.EXIT_BAD_CHECKPOINT)
        self.assertEqual(load(repo).get("agentic_qa", []), [])

    # finding 12: resume must not clear a pause while another run is active
    def test_resume_refused_while_run_active_and_control_untouched(self):
        repo = make_repo([task("A")])
        run(repo, "stop")
        holder = self._hold_lock(repo)
        try:
            code, _ = run(repo, "resume")
            self.assertEqual(code, orch.EXIT_REFUSED)
            self.assertEqual(orch.read_control(repo), "stopped")
        finally:
            holder.kill()
            holder.wait()

    # finding 13: saving must keep the checkpoint's file mode
    def test_checkpoint_file_mode_is_preserved(self):
        repo = make_repo([task("A")], commit=True)
        cp = repo / "engineering" / "checkpoint.json"
        os.chmod(cp, 0o664)
        run(repo, "continue")
        self.assertEqual(cp.stat().st_mode & 0o777, 0o664)

    def _hold_lock(self, repo):
        (repo / "engineering" / "runtime").mkdir(parents=True, exist_ok=True)
        child = subprocess.Popen([sys.executable, "-c", (
            "import fcntl,sys,time\n"
            f"f=open({str(repo / 'engineering' / 'runtime' / 'run.lock')!r},'a+')\n"
            "fcntl.flock(f, fcntl.LOCK_EX)\nprint('locked', flush=True)\ntime.sleep(60)\n")],
            stdout=subprocess.PIPE, text=True)
        self.assertEqual(child.stdout.readline().strip(), "locked")
        return child


def git_status(repo):
    return subprocess.run(["git", "status", "--porcelain"], cwd=repo, capture_output=True, text=True).stdout.strip()


if __name__ == "__main__":
    unittest.main()
