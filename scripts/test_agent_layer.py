"""Tests for the agent execution layer (agent_layer.py, agent_pipeline.py).

Three kinds of test here:
- Orchestration tests inject FakeExecutor, a CONTROLLED FAKE (scripts/fake_agent.py), through
  the test-only hook al.install_test_executor(). They prove gates, scope checks, QA separation,
  resume and budget logic. They do not prove real agent execution.
- Production-gate tests run with NO injected executor and prove that production refuses every
  real-agent call, whatever environment variables are set.
- Process-containment and parent-death tests use real processes (PID namespace via unshare, and
  PR_SET_PDEATHSIG). They skip, with the reason stated, where namespaces cannot start.

Real-agent smoke testing is not run: production refuses real agents (see RealAgentSmokeTests).

Every test builds its own temporary git repository. Nothing touches the real checkpoint.
"""
import contextlib
import io
import json
import os
import select
import shlex
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
ROOT = SCRIPTS.parent
sys.path.insert(0, str(SCRIPTS))
import agent_layer as al  # noqa: E402
import agent_pipeline as ap  # noqa: E402

FAKE_SCRIPT = SCRIPTS / "fake_agent.py"
PY_QUOTED = shlex.quote(sys.executable)
ENV = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
       "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
VERIFY = ["python3 -c \"import pathlib, sys; sys.exit(0 if pathlib.Path('scripts/feature.py').exists() else 1)\""]
UNSATISFIABLE = ["python3 -c \"import sys; sys.exit(0 if 'never_written_marker' in open('scripts/feature.py').read() else 1)\""]
GATE_VARS = ("BANTAY_FAKE_AGENT", "BANTAY_AGENT_BIN", "BANTAY_ISOLATION_VERIFIED", "BANTAY_TREE_WRAPPER")
CTX = {"role": "requirements-analyst", "task": "T-X", "stage": "analysis"}


def make_agent_repo() -> Path:
    """A temporary repository with the real role definitions copied in and one commit."""
    repo = Path(tempfile.mkdtemp(prefix="agent-test-"))
    (repo / ".codex" / "agents").mkdir(parents=True)
    for src in (ROOT / ".codex" / "agents").glob("*.md"):
        shutil.copy(src, repo / ".codex" / "agents" / src.name)
    (repo / "scripts").mkdir()
    (repo / ".gitignore").write_text("engineering/runtime/\n__pycache__/\n*.pyc\n.pytest_cache/\n*.log\n")
    (repo / "README.md").write_text("base\n")
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "base"], cwd=repo, check=True, env=ENV)
    return repo


def head(repo: Path) -> str:
    return subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True,
                          text=True).stdout.strip()


def task(**kw):
    base = {"id": "T-X", "title": "feature", "requirement": "provide scripts/feature.py",
            "allowed_files": ["scripts/feature.py"], "verify": VERIFY, "limitations": ["fake only"],
            "manual_steps": ["open the file"]}
    base.update(kw)
    return base


def wrapper_available_here() -> bool:
    return al.wrapper_available()


class FakeExecutor(al.TestDoubleExecutor):
    """TEST ONLY. Runs scripts/fake_agent.py with the arguments the real command would receive.

    `contained` selects the production process-tree wrapper. `program` may be replaced to simulate
    a missing executable. Production code has no path to this class."""

    def __init__(self, contained: bool):
        self.contained = contained
        self.program = [sys.executable, "-I", str(FAKE_SCRIPT)]
        self.calls = 0

    def run(self, argv, cwd, timeout):
        self.calls += 1
        wrapper = al.auto_wrapper() if self.contained else ()
        return al.contained_run([*self.program, *argv[1:]], cwd, timeout, wrapper)


class FakeBinMixin:
    KEYS = ("FAKE_AGENT_MODE", "FAKE_QA_STATE", "FAKE_IMPL_ATTEMPT", "FAKE_REPORTED_COST_JSON",
            "FAKE_AGENT_SLEEP", "FAKE_CHILD_MARKER", "BANTAY_RUN_BUDGET_USD", "BANTAY_DELEGATE")

    def setUp(self):
        self.bindir = Path(tempfile.mkdtemp(prefix="fake-bin-"))
        self.env_backup = {k: os.environ.get(k) for k in self.KEYS}
        self.executor = FakeExecutor(contained=False)  # CI-safe default; containment tests opt in
        al.install_test_executor(self.executor)
        os.environ.pop("FAKE_IMPL_ATTEMPT", None)
        os.environ["FAKE_QA_STATE"] = str(self.bindir / "qa-state")
        os.environ.pop("BANTAY_RUN_BUDGET_USD", None)

    def tearDown(self):
        al.install_test_executor(None)
        for k, v in self.env_backup.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def mode(self, name):
        os.environ["FAKE_AGENT_MODE"] = name


# ---------- envelope ----------

class EnvelopeDefenceTests(unittest.TestCase):
    EXPECTED = {"role": "requirements-analyst", "task": "T-X", "stage": "analysis"}

    def test_two_envelopes_are_rejected(self):  # finding 3: the last one must not win
        first = '{"role":"requirements-analyst","task":"T-X","stage":"analysis","status":"FAIL","findings":[{"severity":"critical","summary":"x","reproduction":"r"}]}'
        second = '{"role":"requirements-analyst","task":"T-X","stage":"analysis","status":"PASS"}'
        text = f"BANTAY-RESULT-BEGIN\n{first}\nBANTAY-RESULT-END\nBANTAY-RESULT-BEGIN\n{second}\nBANTAY-RESULT-END"
        env, why = al.extract_envelope(text, self.EXPECTED)
        self.assertIsNone(env)
        self.assertIn("exactly one", why)

    def test_unterminated_trailing_envelope_is_rejected(self):
        text = ('BANTAY-RESULT-BEGIN\n{"role":"requirements-analyst","task":"T-X","stage":"analysis","status":"FAIL"}\n'
                'BANTAY-RESULT-END\nBANTAY-RESULT-BEGIN\n{"status":"PASS"}')
        self.assertIsNone(al.extract_envelope(text, self.EXPECTED)[0])

    def test_duplicate_json_key_is_rejected(self):
        body = '{"role":"requirements-analyst","task":"T-X","stage":"analysis","status":"FAIL","status":"PASS"}'
        env, why = al.extract_envelope(f"BANTAY-RESULT-BEGIN\n{body}\nBANTAY-RESULT-END", self.EXPECTED)
        self.assertIsNone(env)
        self.assertIn("duplicate key", why)


class EnvelopeTests(unittest.TestCase):
    EXPECTED = {"role": "requirements-analyst", "task": "T-X", "stage": "analysis"}

    def block(self, **over):
        env = {"role": "requirements-analyst", "task": "T-X", "stage": "analysis", "status": "PASS",
               "files_changed": [], "commands_run": [], "findings": [], "summary": "ok"}
        env.update(over)
        return f"text\nBANTAY-RESULT-BEGIN\n{json.dumps(env)}\nBANTAY-RESULT-END"

    def test_valid_envelope_accepted(self):
        env, why = al.extract_envelope(self.block(), self.EXPECTED)
        self.assertIsNotNone(env, why)

    def test_missing_envelope_is_incomplete(self):
        env, why = al.extract_envelope("I reviewed it, all good.", self.EXPECTED)
        self.assertIsNone(env)
        self.assertIn("no result envelope", why)

    def test_invalid_json_rejected(self):
        env, why = al.extract_envelope("BANTAY-RESULT-BEGIN\n{bad\nBANTAY-RESULT-END", self.EXPECTED)
        self.assertIsNone(env)
        self.assertIn("not valid JSON", why)

    def test_wrong_task_or_stage_rejected(self):
        env, why = al.extract_envelope(self.block(task="OTHER"), self.EXPECTED)
        self.assertIsNone(env)
        self.assertIn("task", why)
        env, why = al.extract_envelope(self.block(stage="qa"), self.EXPECTED)
        self.assertIsNone(env)

    def test_bad_status_and_severity_rejected(self):
        self.assertIsNone(al.extract_envelope(self.block(status="DONE"), self.EXPECTED)[0])
        bad = self.block(status="FAIL", findings=[{"severity": "urgent", "summary": "x",
                                                   "reproduction": "r"}])
        self.assertIsNone(al.extract_envelope(bad, self.EXPECTED)[0])

    def test_finding_without_reproduction_rejected(self):
        bad = self.block(status="FAIL", findings=[{"severity": "important", "summary": "x", "reproduction": " "}])
        env, why = al.extract_envelope(bad, self.EXPECTED)
        self.assertIsNone(env)
        self.assertIn("reproduction", why)


# ---------- scope and worktree helpers ----------

class ScopeTests(unittest.TestCase):
    def test_out_of_scope_lists_every_unlisted_file(self):
        self.assertEqual(al.out_of_scope(["scripts/feature.py", "README.md"], ["scripts/feature.py"]), ["README.md"])

    def test_unignored_pyc_at_root_is_a_violation(self):  # finding 1: no name-based exemption
        self.assertEqual(al.out_of_scope(["x.pyc"], ["scripts/feature.py"]), ["x.pyc"])

    def test_nested_path_is_not_admitted_by_a_listed_name(self):  # finding 10: exact names only
        self.assertEqual(al.out_of_scope(["scripts/sub/feature.py"], ["scripts/feature.py"]), ["scripts/sub/feature.py"])

    def test_ignored_pyc_outside_pycache_is_authored(self):  # finding 1 and 6: no name-based exemption
        repo = make_agent_repo()
        (repo / "x.pyc").write_text("authored outside a cache directory")
        self.assertEqual(al.ignored_authored(repo), ["x.pyc"])

    def test_real_python_cache_is_not_a_reviewer_change(self):  # re-verification: no false positive
        repo = make_agent_repo()
        (repo / "scripts" / "__pycache__").mkdir()
        (repo / "scripts" / "__pycache__" / "feature.cpython-313.pyc").write_text("cache")
        self.assertEqual(al.worktree_dirty(repo), [])

    def test_ignored_pyc_at_root_is_a_reviewer_change(self):
        repo = make_agent_repo()
        (repo / "x.pyc").write_text("authored")
        self.assertTrue(al.worktree_dirty(repo))

    def test_ignored_caches_are_not_authored_writes(self):
        repo = make_agent_repo()
        (repo / "scripts" / "__pycache__").mkdir()
        (repo / "scripts" / "__pycache__" / "a.pyc").write_text("x")
        (repo / "debug.log").write_text("authored")
        self.assertEqual(al.ignored_authored(repo), ["debug.log"])


class CommandTests(unittest.TestCase):
    def test_command_carries_budget_and_role_tool_scope(self):
        prof = al.PROFILES["requirements-analyst"]
        cmd = al.agent_command("p", prof, 0.75)
        self.assertIn("--max-budget-usd", cmd)
        self.assertEqual(cmd[cmd.index("--max-budget-usd") + 1], "0.75")
        self.assertIn("--no-session-persistence", cmd)
        tools = cmd[cmd.index("--tools") + 1].split(",")
        self.assertNotIn("Edit", tools)  # the analyst cannot edit
        self.assertNotIn("Write", tools)
        self.assertNotIn("Bash", tools)  # the analyst has no shell

    def test_qa_and_implementer_have_a_shell_to_produce_evidence(self):
        # Without Bash a QA reviewer can only read; it returned BLOCKED and the defect loop spent money on it.
        self.assertIn("Bash", al.PROFILES["independent-context-qa-reviewer"].allowed_tools)
        self.assertIn("Bash", al.PROFILES["implementation-engineer"].allowed_tools)
        self.assertNotIn("Bash", al.PROFILES["requirements-analyst"].allowed_tools)

    def test_qa_profile_cannot_edit(self):
        prof = al.PROFILES["independent-context-qa-reviewer"]
        self.assertFalse(prof.writes_code)
        self.assertNotIn("Edit", prof.allowed_tools)
        self.assertNotIn("Write", prof.allowed_tools)

    def test_quota_message_classified_separately(self):
        self.assertEqual(al.classify_outer({"is_error": True, "terminal_reason": "api_error",
                                            "result": "You've hit your 5-hour limit · resets 3:50pm"}), "quota_limit")

    def test_plain_error_classified_as_error(self):
        self.assertEqual(al.classify_outer({"is_error": True, "result": "boom"}), "error")


# ---------- invocation through the injected fake ----------

class InvocationTests(FakeBinMixin, unittest.TestCase):
    def invoke(self, mode, timeout=None):
        repo = make_agent_repo()
        self.mode(mode)
        prof = al.PROFILES["requirements-analyst"]
        if timeout is not None:
            prof = al.RoleProfile(prof.role, prof.definition, prof.allowed_tools, prof.writes_code,
                                  timeout_seconds=timeout)
        prompt = al.build_prompt(repo, prof, task(), "analysis", {})
        return al.invoke_agent(repo, prof, prompt, repo, {"role": prof.role, "task": "T-X", "stage": "analysis"},
                               repo / "raw", 1.0)

    def test_completed_when_envelope_valid(self):
        res = self.invoke("happy")
        self.assertEqual(res.status, "completed")
        self.assertEqual(res.envelope["status"], "PASS")

    def test_missing_envelope_is_incomplete_not_pass(self):
        res = self.invoke("no_envelope")
        self.assertEqual(res.status, "incomplete")
        self.assertIsNone(res.envelope)

    def test_quota_limit_reported_as_quota(self):
        self.assertEqual(self.invoke("quota").status, "quota_limit")

    def test_agent_error_reported(self):
        self.assertEqual(self.invoke("error").status, "error")

    def test_timeout_is_reported_and_does_not_hang(self):
        os.environ["FAKE_AGENT_SLEEP"] = "30"
        res = self.invoke("timeout", timeout=1)
        self.assertEqual(res.status, "timeout")

    def test_missing_binary_is_refused_before_any_call(self):  # not reported as an agent error
        self.executor.program = ["/nonexistent/agent-binary"]
        with self.assertRaises(al.AgentRefused):
            self.invoke("happy")


# ---------- persistence, resume, budget ----------

class ResumeAndBudgetTests(FakeBinMixin, unittest.TestCase):
    def test_completed_attempt_is_not_repeated_on_resume(self):
        repo = make_agent_repo()
        runtime = repo / "engineering" / "runtime"
        store = al.AttemptStore(runtime, "T-X")
        self.mode("happy")
        prof = al.PROFILES["requirements-analyst"]
        prompt = al.build_prompt(repo, prof, task(), "analysis", {})
        digest = al.input_digest(prompt)
        exp = {"role": prof.role, "task": "T-X", "stage": "analysis"}
        first = al.guarded_invoke(store, "analysis-1", repo, prof, prompt, repo, exp, digest, runtime / "raw")
        self.assertFalse(first["resumed"])
        self.executor.program = ["/nonexistent/binary"]  # if it ran again, this would fail
        again = al.guarded_invoke(store, "analysis-1", repo, prof, prompt, repo, exp, digest, runtime / "raw")
        self.assertTrue(again["resumed"])
        self.assertEqual(again["status"], "completed")
        self.assertEqual(self.executor.calls, 1)

    def test_changed_input_is_not_treated_as_resume(self):
        repo = make_agent_repo()
        runtime = repo / "engineering" / "runtime"
        store = al.AttemptStore(runtime, "T-X")
        self.mode("happy")
        prof = al.PROFILES["requirements-analyst"]
        exp = {"role": prof.role, "task": "T-X", "stage": "analysis"}
        p1 = al.build_prompt(repo, prof, task(), "analysis", {})
        al.guarded_invoke(store, "analysis-1", repo, prof, p1, repo, exp, al.input_digest(p1), runtime / "raw")
        p2 = al.build_prompt(repo, prof, task(requirement="changed"), "analysis", {})
        res = al.guarded_invoke(store, "analysis-1", repo, prof, p2, repo, exp, al.input_digest(p2), runtime / "raw")
        self.assertFalse(res["resumed"])

    def test_run_budget_refuses_before_invoking(self):
        repo = make_agent_repo()
        runtime = repo / "engineering" / "runtime"
        store = al.AttemptStore(runtime, "T-X")
        os.environ["BANTAY_RUN_BUDGET_USD"] = "0.50"  # per-call budget is 1.00
        prof = al.PROFILES["requirements-analyst"]
        with self.assertRaises(al.BudgetExceeded):
            al.guarded_invoke(store, "analysis-1", repo, prof, "p", repo,
                              {"role": prof.role, "task": "T-X", "stage": "analysis"}, "d", runtime / "raw")
        self.assertEqual(self.executor.calls, 0)

    def test_spent_budget_is_summed_from_attempts(self):
        repo = make_agent_repo()
        runtime = repo / "engineering" / "runtime"
        store = al.AttemptStore(runtime, "T-X")
        store.write("a", {"status": "completed", "cost_usd": 0.4})
        store.write("b", {"status": "error", "cost_usd": 0.1})
        self.assertAlmostEqual(store.spent(), 0.5)


# ---------- the pipeline ----------

class PipelineTests(FakeBinMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.repo = make_agent_repo()
        self.base = head(self.repo)
        self.runtime = self.repo / "engineering" / "runtime"

    def run_pipeline(self, t=None):
        return ap.run_pipeline(self.repo, t or task(), self.base, self.runtime, {})

    def test_happy_path_is_done_with_separate_qa_worktree(self):
        self.mode("happy")
        out = self.run_pipeline()
        self.assertEqual(out["outcome"], "done", out)
        self.assertIn("analysis-1", out["attempts"])
        self.assertIn("implementation", out["attempts"])
        self.assertIn("qa-1", out["attempts"])
        impl = self.runtime / "worktrees" / "T-X-impl"
        qa = self.runtime / "worktrees" / "T-X-qa-1"
        self.assertNotEqual(impl.resolve(), qa.resolve())  # QA never shares the implementer's tree
        self.assertEqual(al.worktree_dirty(qa), [])
        self.assertTrue((impl / "scripts" / "feature.py").exists())

    def test_attempts_are_persisted_as_files(self):
        self.mode("happy")
        self.run_pipeline()
        records = [json.loads(p.read_text()) for p in (self.runtime / "attempts" / "T-X").glob("*.json")]
        self.assertTrue(records)
        self.assertTrue(all(r["status"] == "completed" for r in records))

    def test_staged_rename_of_a_disallowed_file_is_caught(self):  # finding 2
        self.mode("bad_rename")
        out = self.run_pipeline()
        self.assertEqual(out["outcome"], "failed", out)
        self.assertIn("README.md", out["out_of_scope"])

    def test_symlink_at_an_allowed_path_is_rejected(self):  # finding 11
        self.mode("symlink_out")
        out = self.run_pipeline()
        self.assertEqual(out["outcome"], "failed", out)
        self.assertIn("symbolic links", out["reason"])

    def test_ignored_file_written_by_implementer_is_rejected(self):  # finding 12
        self.mode("ignored_write")
        out = self.run_pipeline()
        self.assertEqual(out["outcome"], "failed", out)
        self.assertIn("debug.log", out["out_of_scope"])

    def test_implementation_that_changes_nothing_is_not_done(self):  # finding 13
        self.mode("no_change")
        out = self.run_pipeline()
        self.assertNotEqual(out["outcome"], "done", out)

    def test_no_change_is_rejected_even_when_verify_already_passes(self):  # finding 13, the sharp case
        self.mode("no_change")
        trivially_true = [f"{PY_QUOTED} -c 'print(1)'"]
        out = self.run_pipeline(task(verify=trivially_true))
        self.assertNotEqual(out["outcome"], "done", out)
        self.assertIn("changed no files", json.dumps(out))

    def test_planted_qa_symlink_cannot_route_qa_into_the_implementer_tree(self):  # finding 4
        self.mode("plant_qa_symlink")
        out = self.run_pipeline()
        self.assertEqual(out["outcome"], "done", out)
        qa = self.runtime / "worktrees" / "T-X-qa-1"
        self.assertFalse(qa.is_symlink())
        self.assertNotEqual(qa.resolve(), (self.runtime / "worktrees" / "T-X-impl").resolve())

    def test_qa_writing_an_ignored_file_is_caught(self):  # finding 6
        self.mode("qa_ignored")
        out = self.run_pipeline()
        self.assertEqual(out["outcome"], "failed", out)
        self.assertIn("QA modified", out["reason"])

    def test_scope_violation_stops_before_qa(self):
        self.mode("bad_scope")
        out = self.run_pipeline()
        self.assertEqual(out["outcome"], "failed")
        self.assertIn("outside_scope.txt", out["out_of_scope"])
        self.assertFalse((self.runtime / "attempts" / "T-X" / "qa-1.json").exists())

    def test_qa_that_modifies_its_tree_fails_the_gate(self):
        self.mode("qa_dirty")
        out = self.run_pipeline()
        self.assertEqual(out["outcome"], "failed")
        self.assertIn("QA modified", out["reason"])

    def test_defect_found_by_qa_is_corrected_then_passes(self):
        self.mode("qa_fail_once")
        out = self.run_pipeline()
        self.assertEqual(out["outcome"], "done", out)
        self.assertIn("correction-1", out["attempts"])
        self.assertIn("qa-2", out["attempts"])
        self.assertEqual(out["cycles"], 2)

    def test_correction_limit_stops_a_permanent_defect(self):
        self.mode("qa_always_fail")
        out = self.run_pipeline()
        self.assertEqual(out["outcome"], "failed")
        self.assertIn("correction limit", out["reason"])
        attempts = sorted(p.stem for p in (self.runtime / "attempts" / "T-X").glob("qa-*.json"))
        self.assertEqual(len(attempts), al.MAX_CORRECTION_CYCLES + 1)

    def test_runner_verify_overrides_agent_pass_claim(self):
        self.mode("happy")
        out = self.run_pipeline(task(verify=UNSATISFIABLE))
        self.assertEqual(out["outcome"], "failed")  # the fake claimed PASS; the runner's check failed
        self.assertNotIn("qa-1", out.get("attempts", []))

    def test_quota_is_unavailable_not_failed(self):
        self.mode("quota")
        out = self.run_pipeline()
        self.assertEqual(out["outcome"], "unavailable")
        self.assertEqual(out["stage"], "analysis")

    def test_incomplete_analysis_output_is_unavailable(self):
        # no_envelope makes every role omit the envelope; the pipeline stops at the first stage
        self.mode("no_envelope")
        out = self.run_pipeline()
        self.assertEqual(out["outcome"], "unavailable")
        self.assertIn("no result envelope", out["reason"])

    def test_task_without_scope_or_verify_is_refused(self):
        out = self.run_pipeline(task(allowed_files=[]))
        self.assertEqual(out["outcome"], "failed")

    def test_stale_detached_qa_worktree_is_replaced(self):
        path = self.runtime / "worktrees" / "stale"
        al.ensure_worktree(self.repo, path, branch=None, ref=self.base)
        (self.repo / "README.md").write_text("new\n")
        subprocess.run(["git", "-C", str(self.repo), "commit", "-qam", "next"], check=True, env=ENV)
        new = head(self.repo)
        al.ensure_worktree(self.repo, path, branch=None, ref=new)
        self.assertEqual(subprocess.run(["git", "-C", str(path), "rev-parse", "HEAD"], capture_output=True,
                                        text=True).stdout.strip(), new)


class RunBudgetTests(unittest.TestCase):
    def test_budget_is_summed_across_tasks_for_one_run(self):  # finding 7
        repo = make_agent_repo()
        runtime = repo / "engineering" / "runtime"
        since = "2026-12-18T00:00:00Z"
        for tid in ("T-A", "T-B"):
            al.AttemptStore(runtime, tid).write("x", {"status": "completed", "cost_usd": 1.0,
                                                    "started": "2026-12-18T01:00:00Z"})
        self.assertAlmostEqual(al.spent_since(runtime, since), 2.0)
        self.assertAlmostEqual(al.spent_since(runtime, "2026-12-18T02:00:00Z"), 0.0)

    def test_running_attempt_counts_its_reserve(self):  # finding 14: a crashed call still reserves budget
        repo = make_agent_repo()
        runtime = repo / "engineering" / "runtime"
        al.AttemptStore(runtime, "T-A").write("x", {"status": "running", "reserved_usd": 1.0,
                                                  "started": "2026-12-18T01:00:00Z"})
        self.assertAlmostEqual(al.spent_since(runtime, "2026-12-18T00:00:00Z"), 1.0)


class RecordTests(unittest.TestCase):
    def test_qa_record_states_environment_and_no_independence(self):
        cp = {"agentic_qa": []}
        outcome = {"head": "a" * 40, "attempts": ["qa-1"], "qa_envelope": {"summary": "fine"}}
        entry = ap.write_qa_record(cp, "T-X", outcome, ["cmd"])
        self.assertFalse(entry["independence_claimed"])
        self.assertIn("same model family", entry["environment"])
        self.assertEqual(entry["reviewer_context"], "separate-context")

    def test_human_package_never_claims_approval(self):
        outcome = {"head": "b" * 40, "impl_files": ["scripts/feature.py"], "attempts": ["implementation"], "cycles": 1}
        text = ap.human_qa_package(task(), outcome, {"id": "QA-01", "result": "PASS",
                                                     "environment": "x", "limitations": []})
        self.assertIn("Not yet given", text)
        self.assertIn("Independence claimed: no", text)


def make_orchestrator_repo() -> Path:
    """A temporary repository holding a one-task checkpoint (T-X, ready, agent-completed)."""
    repo = make_agent_repo()
    (repo / "engineering").mkdir()
    cp = {"schema_version": 1, "updated_utc": "2026-12-18T00:00:00Z", "canonical_main_sha": "c" * 64,
          "mode": "synthetic-only", "milestone": "test", "active_task": None, "next_eligible_task": "T-X",
          "completed": [], "blocked": [], "owner_decisions": [], "branches_and_prs": [], "test_results": [],
          "agentic_qa": [], "authorization_record": [], "defects": [],
          "tasks": [{"id": "T-X", "title": "feature", "requirement": "provide scripts/feature.py",
                     "requires": [], "status": "ready", "authority": "executable", "completion": "agent",
                     "allowed_files": ["scripts/feature.py"], "verify": VERIFY,
                     "limitations": ["fake only"], "manual_steps": ["open it"]}]}
    (repo / "engineering" / "checkpoint.json").write_text(json.dumps(cp, indent=2))
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "checkpoint"], cwd=repo, check=True, env=ENV)
    return repo


class DelegationIntegrationTests(FakeBinMixin, unittest.TestCase):
    """The runner's continue loop delegates an agent task, applies the outcome, and stops correctly."""

    def setUp(self):
        super().setUp()
        import engineering_orchestrator as orch
        self.orch = orch
        self.repo = make_orchestrator_repo()
        os.environ.pop("BANTAY_DELEGATE", None)

    def go(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = self.orch.main(["--repo", str(self.repo), "continue"])
        return code, buf.getvalue()

    def status(self):
        return json.loads((self.repo / "engineering" / "checkpoint.json").read_text())["tasks"][0]["status"]

    def test_delegated_task_is_done_with_records_and_package(self):
        self.mode("happy")
        code, out = self.go()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.status(), "done")
        data = json.loads((self.repo / "engineering" / "checkpoint.json").read_text())
        self.assertEqual(data["agentic_qa"][-1]["result"], "PASS")
        self.assertFalse(data["agentic_qa"][-1]["independence_claimed"])
        pkg = self.repo / "engineering" / "runtime" / "human-qa" / "T-X.md"
        self.assertIn("Not yet given", pkg.read_text())

    def test_bad_scope_fails_the_task_and_records_defect(self):
        self.mode("bad_scope")
        code, out = self.go()
        self.assertEqual(code, self.orch.EXIT_FAIL, out)
        self.assertEqual(self.status(), "failed")
        data = json.loads((self.repo / "engineering" / "checkpoint.json").read_text())
        self.assertTrue(any(d.get("task") == "T-X" for d in data["defects"]))

    def test_quota_leaves_task_waiting_not_failed(self):
        self.mode("quota")
        code, out = self.go()
        self.assertEqual(code, self.orch.EXIT_REFUSED, out)
        self.assertEqual(self.status(), "ready")
        self.assertIn("agent unavailable", out)

    def test_run_budget_stops_the_run_without_failing_the_task(self):
        self.mode("happy")
        os.environ["BANTAY_RUN_BUDGET_USD"] = "0.10"  # below the per-call budget of 1.00
        code, out = self.go()
        self.assertEqual(code, self.orch.EXIT_REFUSED, out)
        self.assertIn("run budget", out)
        self.assertEqual(self.status(), "ready")

    def test_checkpoint_tampered_during_pipeline_is_not_marked_done(self):  # finding 5
        self.mode("tamper_cp")
        code, out = self.go()
        self.assertEqual(self.status(), "failed", out)  # recorded as failed, not retried against the edit
        self.assertEqual(out.count("FAILED in agent pipeline"), 1, out)  # no second pass in the same run
        data = json.loads((self.repo / "engineering" / "checkpoint.json").read_text())
        self.assertEqual(data["completed"], [])

    def test_corrupt_attempt_history_blocks_the_task_and_is_not_overwritten(self):  # Phase 3
        attempts = self.repo / "engineering" / "runtime" / "attempts" / "T-X"
        attempts.mkdir(parents=True)
        corrupt = attempts / "analysis-1.json"
        corrupt.write_text("{broken")
        self.mode("happy")
        code, out = self.go()
        self.assertNotEqual(self.status(), "done", out)
        self.assertEqual(corrupt.read_text(), "{broken")  # never silently replaced
        self.assertEqual(self.executor.calls, 0)  # no agent call while spend is unknown

    def test_delegation_can_be_switched_off(self):
        os.environ["BANTAY_DELEGATE"] = "0"
        code, out = self.go()
        self.assertIn("delegation required", out)
        self.assertEqual(self.status(), "awaiting_agent")
        os.environ.pop("BANTAY_DELEGATE", None)


@unittest.skip("not run: production refuses real agent execution, because no enforced runtime attestation exists. "
               "Enable only after AUTH-RUNTIME-ISOLATION is resolved and the runtime probe passes.")
class RealAgentSmokeTests(unittest.TestCase):
    def test_real_claude_returns_structured_result(self):
        pass


# ---------- production gate: refuses every real-agent call ----------

class ProductionGateTests(unittest.TestCase):
    """Production refuses every real-agent call, whatever the environment says. No executor is injected here."""

    def setUp(self):
        self.saved = {k: os.environ.get(k) for k in GATE_VARS + ("FAKE_AGENT_MODE",)}
        for k in self.saved:
            os.environ.pop(k, None)
        al.install_test_executor(None)
        self.tmp = Path(tempfile.mkdtemp(prefix="gate-"))
        self.sentinel = self.tmp / "EXECUTED"
        self.exe = self.tmp / "real-looking-claude"
        self.exe.write_text(f"#!/bin/sh\n: > {shlex.quote(str(self.sentinel))}\nprintf '%s' '{{}}'\n")
        self.exe.chmod(self.exe.stat().st_mode | stat.S_IEXEC)
        self.repo = make_agent_repo()
        self.store = al.AttemptStore(self.repo / "rt", "T-X")
        self.prof = al.PROFILES["requirements-analyst"]
        self.prompt = al.build_prompt(self.repo, self.prof, task(), "analysis", {})

    def tearDown(self):
        al.install_test_executor(None)
        for k, v in self.saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def call(self):
        return al.guarded_invoke(self.store, "analysis-1", self.repo, self.prof, self.prompt, self.repo,
                                 CTX, "dig", self.repo / "raw")

    def assert_refused_without_execution(self):
        with self.assertRaises(al.AgentRefused):
            self.call()
        self.assertFalse(self.sentinel.exists(), "a real-looking executable was started")
        rec = self.store.read("analysis-1")
        self.assertEqual(rec["status"], "refused")
        self.assertFalse(rec["invoked"])
        self.assertEqual(self.store.spent(), 0.0)  # refused before any call: no cost

    def test_default_executor_is_the_refusing_one(self):
        self.assertIsInstance(al._EXECUTOR, al.RefusingExecutor)

    def test_refuses_with_no_environment(self):
        self.assert_refused_without_execution()

    def test_fake_marker_alone_cannot_authorize_a_real_executable(self):  # regression: BANTAY_FAKE_AGENT
        os.environ["BANTAY_FAKE_AGENT"] = "1"
        os.environ["BANTAY_AGENT_BIN"] = str(self.exe)
        self.assert_refused_without_execution()

    def test_custom_binary_override_cannot_bypass_the_gate(self):  # regression: BANTAY_AGENT_BIN
        os.environ["BANTAY_AGENT_BIN"] = str(self.exe)
        self.assert_refused_without_execution()

    def test_isolation_flag_alone_cannot_enable_real_execution(self):  # regression: BANTAY_ISOLATION_VERIFIED
        os.environ["BANTAY_ISOLATION_VERIFIED"] = "1"
        self.assert_refused_without_execution()

    def test_containment_none_cannot_disable_containment(self):  # regression: BANTAY_TREE_WRAPPER=none
        os.environ["BANTAY_TREE_WRAPPER"] = "none"
        os.environ["BANTAY_AGENT_BIN"] = str(self.exe)
        self.assert_refused_without_execution()

    def test_all_bypass_variables_together_still_refuse(self):  # combined bypass, not one variable at a time
        os.environ.update({"BANTAY_FAKE_AGENT": "1", "BANTAY_AGENT_BIN": str(self.exe),
                           "BANTAY_ISOLATION_VERIFIED": "1", "BANTAY_TREE_WRAPPER": "none",
                           "FAKE_AGENT_MODE": "happy"})
        self.assert_refused_without_execution()

    def test_production_modules_do_not_read_gate_variables(self):  # no env switch exists in production
        for name in ("agent_layer.py", "agent_pipeline.py", "engineering_orchestrator.py"):
            text = (SCRIPTS / name).read_text(encoding="utf-8")
            for var in GATE_VARS + ("FAKE_AGENT_MODE",):
                self.assertNotIn(var, text, f"{name} mentions {var}")

    def test_only_test_doubles_can_be_injected(self):
        with self.assertRaises(TypeError):
            al.install_test_executor(al.RefusingExecutor())
        with self.assertRaises(TypeError):
            al.install_test_executor(object())
        with self.assertRaises(TypeError):
            al.install_test_executor("claude")
        self.assertIsInstance(al._EXECUTOR, al.RefusingExecutor)

    def test_injected_fake_still_runs_in_the_harness(self):  # the test harness keeps its fake path
        al.install_test_executor(FakeExecutor(contained=False))
        os.environ["FAKE_AGENT_MODE"] = "happy"
        res = self.call()
        self.assertEqual(res["status"], "completed")
        self.assertFalse(self.sentinel.exists())  # the fake ran, not the real-looking executable

    def test_refused_call_releases_its_reservation(self):
        with self.assertRaises(al.AgentRefused):
            self.call()
        self.assertEqual(self.store.spent(), 0.0)


class ScopeBaseTests(unittest.TestCase):
    """Regression: a base that moved after the agent branch was created must not count as out-of-scope work."""

    def test_moved_base_is_not_counted_as_agent_change(self):
        import tempfile
        d = Path(tempfile.mkdtemp())

        def g(*a):
            return subprocess.run(["git", "-C", str(d), "-c", "user.email=t@t", "-c", "user.name=t", *a],
                                  capture_output=True, text=True, check=True).stdout.strip()
        g("init", "-q", "-b", "main")
        (d / "a.txt").write_text("a\n"); g("add", "a.txt"); g("commit", "-qm", "base")
        base_at_branch = g("rev-parse", "HEAD")
        g("checkout", "-q", "-b", "agent/T-x")
        (d / "agent.py").write_text("x = 1\n"); g("add", "agent.py"); g("commit", "-qm", "agent work")
        g("checkout", "-q", "main")
        (d / "runner.py").write_text("y = 2\n"); g("add", "runner.py"); g("commit", "-qm", "later base commit")
        g("checkout", "-q", "agent/T-x")
        scope_base = g("merge-base", "agent/T-x", "main")
        self.assertEqual(scope_base, base_at_branch)  # the branch diverged at the old base
        self.assertEqual(al.changed_files(d, scope_base), ["agent.py"])  # not runner.py
        self.assertIn("runner.py", al.changed_files(d, "main"))  # the moved base would flag it


# ---------- fail-closed budget accounting ----------

class ValidCostTests(unittest.TestCase):
    def test_only_finite_non_negative_numbers_are_costs(self):  # Phase 3
        for bad in (float("nan"), float("inf"), float("-inf"), -1, -0.01, True, False, "1.0", None, [], {}):
            self.assertIsNone(al.valid_cost(bad), repr(bad))
        self.assertEqual(al.valid_cost(0), 0.0)
        self.assertEqual(al.valid_cost(2.5), 2.5)
        self.assertEqual(al.valid_cost(1), 1.0)


class BudgetIntegrityTests(FakeBinMixin, unittest.TestCase):
    def reported(self, token, budget=1.0):
        self.mode("reported_cost")
        os.environ["FAKE_REPORTED_COST_JSON"] = token
        repo = make_agent_repo()
        prof = al.RoleProfile("requirements-analyst", "requirements-analyst.md", ("Read", "Glob", "Grep"),
                              writes_code=False, timeout_seconds=30, budget_usd=budget)
        prompt = al.build_prompt(repo, prof, task(), "analysis", {})
        return al.invoke_agent(repo, prof, prompt, repo, CTX, repo / "raw", budget)

    def test_invalid_reported_costs_keep_the_full_reservation(self):  # Phase 3: invalid is not a known cost
        for token in ("NaN", "Infinity", "-Infinity", "-1", '"1.0"', "true", "false", "null"):
            with self.subTest(token=token):
                res = self.reported(token, budget=1.0)
                self.assertEqual(res.status, "completed")
                self.assertFalse(res.cost_known)
                self.assertEqual(res.cost_usd, 1.0)

    def test_missing_cost_and_malformed_output_keep_the_reservation(self):
        self.mode("no_cost")
        repo = make_agent_repo()
        prof = al.PROFILES["requirements-analyst"]
        prompt = al.build_prompt(repo, prof, task(), "analysis", {})
        res = al.invoke_agent(repo, prof, prompt, repo, CTX, repo / "raw", 1.0)
        self.assertFalse(res.cost_known)
        self.assertEqual(res.cost_usd, 1.0)
        self.mode("malformed")
        res = al.invoke_agent(repo, prof, prompt, repo, CTX, repo / "raw", 1.0)
        self.assertEqual(res.status, "error")
        self.assertEqual(res.cost_usd, 1.0)

    def test_reported_cost_above_the_reservation_is_accounted_exactly(self):  # Phase 3
        res = self.reported("2.5", budget=1.0)
        self.assertTrue(res.cost_known)
        self.assertEqual(res.cost_usd, 2.5)
        repo = make_agent_repo()
        store = al.AttemptStore(repo / "rt", "T-X")
        self.mode("reported_cost")
        os.environ["FAKE_REPORTED_COST_JSON"] = "2.5"
        prof = al.PROFILES["requirements-analyst"]
        prompt = al.build_prompt(repo, prof, task(), "analysis", {})
        al.guarded_invoke(store, "analysis-1", repo, prof, prompt, repo, CTX, "d", repo / "raw")
        self.assertEqual(store.spent(), 2.5)

    def test_reported_zero_cost_is_a_valid_known_cost(self):
        res = self.reported("0", budget=1.0)
        self.assertTrue(res.cost_known)
        self.assertEqual(res.cost_usd, 0.0)

    def test_run_budget_must_be_finite_and_positive(self):  # Phase 3
        for bad in ("nan", "inf", "-inf", "1e400", "0", "-1", "abc", ""):
            with self.subTest(value=bad):
                os.environ["BANTAY_RUN_BUDGET_USD"] = bad
                with self.assertRaises(al.AgentError):
                    al.run_budget_cap()
        os.environ.pop("BANTAY_RUN_BUDGET_USD", None)
        self.assertEqual(al.run_budget_cap(), 6.0)

    def test_corrupt_history_refuses_further_invocations_and_keeps_the_file(self):  # Phase 3
        repo = make_agent_repo()
        store = al.AttemptStore(repo / "rt", "T-X")
        corrupt = store.dir / "analysis-1.json"
        corrupt.write_text("{not json", encoding="utf-8")
        prof = al.PROFILES["requirements-analyst"]
        with self.assertRaises(al.BudgetIntegrityError):
            al.guarded_invoke(store, "analysis-1", repo, prof, "p", repo, CTX, "d", repo / "raw")
        with self.assertRaises(al.BudgetIntegrityError):
            store.spent()
        self.assertEqual(corrupt.read_text(encoding="utf-8"), "{not json")
        self.assertEqual(self.executor.calls, 0)

    def test_corrupt_record_in_another_attempt_blocks_the_budget_sum(self):  # corrupt is never zero
        repo = make_agent_repo()
        store = al.AttemptStore(repo / "rt", "T-X")
        store.write("good", {"status": "completed", "cost_usd": 0.4})
        (store.dir / "damaged.json").write_text("garbage", encoding="utf-8")
        with self.assertRaises(al.BudgetIntegrityError):
            store.spent()

    def test_invalid_records_are_never_counted_as_zero(self):  # Phase 3: each malformed shape must raise
        bad_records = [
            "[]", '"x"', "42",
            '{"status": "completed"}',
            '{"status": "completed", "cost_usd": -1}',
            '{"status": "completed", "cost_usd": true}',
            '{"status": "completed", "cost_usd": "1"}',
            '{"status": "completed", "cost_usd": NaN}',
            '{"status": "completed", "cost_usd": Infinity}',
            '{"status": "mystery", "cost_usd": 0.1}',
            '{"status": "running"}',
            '{"status": "running", "reserved_usd": "1"}',
            '{"status": "refused", "cost_usd": 1.0, "invoked": false}',
            '{"status": "refused", "cost_usd": 0, "invoked": true}',
            '{"cost_usd": 0.1}',
        ]
        repo = make_agent_repo()
        store = al.AttemptStore(repo / "rt", "T-X")
        for text in bad_records:
            with self.subTest(record=text):
                (store.dir / "bad.json").write_text(text, encoding="utf-8")
                with self.assertRaises(al.BudgetIntegrityError):
                    store.spent()
                with self.assertRaises(al.BudgetIntegrityError):
                    al.spent_since(repo / "rt", "2000-01-01T00:00:00Z")
        (store.dir / "bad.json").unlink()

    def test_corrupt_record_at_the_attempt_key_blocks_that_attempt(self):
        repo = make_agent_repo()
        store = al.AttemptStore(repo / "rt", "T-X")
        (store.dir / "analysis-1.json").write_text('{"status":"completed"}', encoding="utf-8")
        prof = al.PROFILES["requirements-analyst"]
        with self.assertRaises(al.BudgetIntegrityError):
            al.guarded_invoke(store, "analysis-1", repo, prof, "p", repo, CTX, "d", repo / "raw")
        self.assertEqual(self.executor.calls, 0)

    def test_legitimate_zero_cost_refusal_counts_as_zero(self):  # preserved: refused before invocation
        repo = make_agent_repo()
        store = al.AttemptStore(repo / "rt", "T-X")
        store.write("analysis-1", {"status": "refused", "cost_usd": 0.0, "invoked": False, "reason": "gate"})
        self.assertEqual(store.spent(), 0.0)

    def test_stale_reservation_is_counted_exactly_once(self):  # Phase 3: no double count after archive
        repo = make_agent_repo()
        store = al.AttemptStore(repo / "rt", "T-X")
        prof = al.PROFILES["requirements-analyst"]
        store.write("analysis-1", {"status": "running", "reserved_usd": 1.0, "started": "2000-01-01T00:00:00Z",
                                   "input_digest": "old", "role": prof.role})
        self.mode("happy")
        res = al.guarded_invoke(store, "analysis-1", repo, prof, "p", repo, CTX, "dig2", repo / "raw")
        archived = list(store.dir.glob("analysis-1.stale-*.json"))
        self.assertEqual(len(archived), 1)
        self.assertEqual(json.loads(archived[0].read_text())["cost_usd"], 1.0)
        self.assertEqual(store.spent(), 1.0 + res["cost_usd"])  # the archive and the new record, once each

    def test_two_archives_in_the_same_second_both_stay_counted(self):  # no overwrite, no under-count
        from unittest import mock
        repo = make_agent_repo()
        store = al.AttemptStore(repo / "rt", "T-X")
        rec = {"status": "running", "reserved_usd": 1.0, "started": "2000-01-01T00:00:00Z"}
        with mock.patch.object(al.time, "strftime", return_value="20000101T000000"):
            store.write("analysis-1", dict(rec))
            al._archive_running(store, "analysis-1", rec)
            store.write("analysis-1", dict(rec))
            al._archive_running(store, "analysis-1", rec)
        self.assertEqual(len(list(store.dir.glob("analysis-1.stale-*.json"))), 2)
        store.write("analysis-1", {"status": "refused", "cost_usd": 0.0, "invoked": False})
        self.assertEqual(store.spent(), 2.0)

    def test_refusal_before_spawn_is_not_charged(self):  # refused is pre-spawn only
        self.executor.program = ["/nonexistent/agent-binary"]
        repo = make_agent_repo()
        store = al.AttemptStore(repo / "rt", "T-X")
        prof = al.PROFILES["requirements-analyst"]
        with self.assertRaises(al.AgentRefused):
            al.guarded_invoke(store, "analysis-1", repo, prof, "p", repo, CTX, "d", repo / "raw")
        self.assertEqual(store.spent(), 0.0)
        self.assertFalse(store.read("analysis-1")["invoked"])


# ---------- strict attempt ledger, reservations, numeric overflow ----------

AMBIGUOUS_RECORDS = {
    "status": '{"status": "completed", "status": "refused", "cost_usd": 0, "invoked": false}',
    "reserved_usd": '{"status": "running", "reserved_usd": 1.0, "reserved_usd": 0.5, "started": "2000-01-01T00:00:00Z"}',
    "cost_usd": '{"status": "completed", "cost_usd": 0.5, "cost_usd": 0.0, "started": "2000-01-01T00:00:00Z"}',
    "nested": '{"status": "completed", "cost_usd": 0.1, "envelope": {"a": 1, "a": 2}}',
}

INVALID_RECORDS = [
    '{"status": ["running"]}', '{"status": {"a": 1}}', '{"status": null}', '{"status": 5}',
    '{"status": "completed", "cost_usd": 1' + "0" * 400 + "}",          # integer too large for a float
    '{"status": "completed", "cost_usd": 1e999}',                        # overflows to infinity
    '{"status": "running", "reserved_usd": 1' + "0" * 400 + "}",
    '{"status": "running", "reserved_usd": 0}',                          # a zero reservation reserves nothing
    '{"status": "running", "reserved_usd": 0.0}',
    '{"status": "running", "reserved_usd": -1}',
    '{"status": "running", "reserved_usd": true}',
    '{"status": "running", "reserved_usd": false}',
    '{"status": "running", "reserved_usd": "1.0"}',
    '{"status": "running", "reserved_usd": null}',
    '{"status": "running", "reserved_usd": 1.0, "cost_usd": 0.0}',     # ambiguous: which one counts?
    '{"status": "completed", "cost_usd": 0.5, "reserved_usd": 0}',      # a reservation anywhere must be usable
    '{"status": "completed", "cost_usd": 0.5, "reserved_usd": true}',
    '{"status": "completed", "cost_usd": 0.5, "started": 5}',
    '{"status": "stale", "cost_usd": 1.0}',                             # the archive lost its reservation
    '{"status": "stale", "cost_usd": 1.0, "reserved_usd": 0}',
    '{"status": "stale", "cost_usd": 0.5, "reserved_usd": 1.0}',        # archive counts less than it reserved
    "[" * 100000,                                                       # nesting too deep for the parser
]

VALID_RECORDS = [  # (text, expected spend): the shapes the runner itself writes, plus accepted edge cases
    ('{"status": "running", "reserved_usd": 1.0, "started": "2026-12-18T01:00:00Z"}', 1.0),
    ('{"status": "completed", "cost_usd": 0.0, "cost_known": true, "invoked": true}', 0.0),    # real zero cost
    ('{"status": "completed", "cost_usd": 2.5, "reserved_usd": 1.0}', 2.5),                    # above its reservation
    ('{"status": "stale", "cost_usd": 1.0, "reserved_usd": 1.0}', 1.0),
    ('{"status": "stale", "cost_usd": 1.5, "reserved_usd": 1.0}', 1.5),
    ('{"status": "refused", "cost_usd": 0.0, "invoked": false}', 0.0),
    ('{"status": "interrupted", "cost_usd": 1.0, "invoked": true}', 1.0),
    ('{"status": "error", "cost_usd": 0.2}', 0.2),
    ('{"status": "timeout", "cost_usd": 1.0}', 1.0),
    ('{"status": "quota_limit", "cost_usd": 0.1}', 0.1),
    ('{"status": "incomplete", "cost_usd": 0.3}', 0.3),
]

def analysis_prompt(repo: Path) -> str:
    """A real analysis prompt, so the fake agent can build a matching envelope."""
    return al.build_prompt(repo, al.PROFILES["requirements-analyst"], task(), "analysis", {})


BAD_BUDGETS = [0, 0.0, -1, -0.5, True, False, float("nan"), float("inf"), float("-inf"), 10**400, -(10**400),
               "1.0", None]


class AttemptLedgerStrictnessTests(FakeBinMixin, unittest.TestCase):
    def store_with(self, text, name):
        repo = make_agent_repo()
        store = al.AttemptStore(repo / "rt", "T-X")
        (store.dir / name).write_text(text, encoding="utf-8")
        return repo, store

    def test_duplicate_keys_block_every_accounting_path(self):  # status, reserved_usd, cost_usd, nested
        prof = al.PROFILES["requirements-analyst"]
        for label, text in AMBIGUOUS_RECORDS.items():
            with self.subTest(duplicate=label):
                repo, store = self.store_with(text, "analysis-1.json")
                with self.assertRaises(al.BudgetIntegrityError):
                    store.spent()
                with self.assertRaises(al.BudgetIntegrityError):
                    al.spent_since(repo / "rt", "2000-01-01T00:00:00Z")
                with self.assertRaises(al.BudgetIntegrityError):
                    store.read("analysis-1")
                with self.assertRaises(al.BudgetIntegrityError):
                    al.guarded_invoke(store, "analysis-1", repo, prof, "p", repo, CTX, "d", repo / "raw")
                self.assertEqual((store.dir / "analysis-1.json").read_text(encoding="utf-8"), text)  # untouched
        self.assertEqual(self.executor.calls, 0)

    def test_ambiguous_record_under_another_key_blocks_a_different_attempt(self):
        prof = al.PROFILES["requirements-analyst"]
        for label, text in AMBIGUOUS_RECORDS.items():
            with self.subTest(duplicate=label):
                repo, store = self.store_with(text, "other-key.json")
                with self.assertRaises(al.BudgetIntegrityError):
                    al.guarded_invoke(store, "analysis-1", repo, prof, "p", repo, CTX, "d", repo / "raw")
                self.assertFalse(store.path("analysis-1").exists())  # nothing recorded while spend is unknown
        self.assertEqual(self.executor.calls, 0)

    def test_every_invalid_or_ambiguous_shape_raises_budget_integrity_error(self):
        for text in INVALID_RECORDS:
            with self.subTest(record=text[:70]):
                repo, store = self.store_with(text, "bad.json")
                with self.assertRaises(al.BudgetIntegrityError):  # never OverflowError, TypeError, or zero
                    store.spent()
                with self.assertRaises(al.BudgetIntegrityError):
                    al.spent_since(repo / "rt", "2000-01-01T00:00:00Z")

    def test_valid_historical_shapes_are_still_accepted_exactly(self):  # compatibility: no valid record is rejected
        for text, expected in VALID_RECORDS:
            with self.subTest(record=text[:70]):
                _, store = self.store_with(text, "ok.json")
                self.assertEqual(store.spent(), expected)

    def test_sum_that_overflows_is_unknown_spend_not_a_number(self):
        repo = make_agent_repo()
        store = al.AttemptStore(repo / "rt", "T-X")
        store.write("a", {"status": "completed", "cost_usd": 1e308, "started": "2026-12-18T01:00:00Z"})
        store.write("b", {"status": "completed", "cost_usd": 1e308, "started": "2026-12-18T01:00:00Z"})
        with self.assertRaises(al.BudgetIntegrityError):
            store.spent()
        with self.assertRaises(al.BudgetIntegrityError):
            al.spent_since(repo / "rt", "2026-12-18T00:00:00Z")

    def test_reservation_rule_differs_from_cost_rule(self):
        self.assertEqual(al.valid_cost(0), 0.0)               # a real reported cost may be zero
        self.assertIsNone(al.valid_reservation(0))            # a reservation may not
        self.assertIsNone(al.valid_reservation(0.0))
        self.assertEqual(al.valid_reservation(1), 1.0)
        self.assertEqual(al.valid_reservation(0.25), 0.25)
        for bad in BAD_BUDGETS:
            self.assertIsNone(al.valid_reservation(bad), repr(bad)[:30])

    def test_invalid_profile_budget_blocks_before_any_record_or_executor(self):
        for bad in BAD_BUDGETS:
            with self.subTest(budget=repr(bad)[:24]):
                repo = make_agent_repo()
                store = al.AttemptStore(repo / "rt", "T-X")
                prof = al.RoleProfile("requirements-analyst", "requirements-analyst.md", ("Read",), False,
                                      timeout_seconds=30, budget_usd=bad)
                with self.assertRaises(al.InvalidReservation):
                    al.guarded_invoke(store, "analysis-1", repo, prof, "p", repo, CTX, "d", repo / "raw")
                self.assertEqual(list(store.dir.iterdir()), [])  # no running record, no refused record, nothing
                with self.assertRaises(al.InvalidReservation):
                    al.invoke_agent(repo, prof, "p", repo, CTX, repo / "raw", bad)
        self.assertEqual(self.executor.calls, 0)

    def test_invalid_budget_is_rejected_even_when_a_completed_attempt_exists(self):  # no resume bypass
        repo = make_agent_repo()
        store = al.AttemptStore(repo / "rt", "T-X")
        self.mode("happy")
        good = al.PROFILES["requirements-analyst"]
        first = al.guarded_invoke(store, "analysis-1", repo, good, analysis_prompt(repo), repo, CTX, "d", repo / "raw")
        self.assertEqual(first["status"], "completed")
        bad = al.RoleProfile(good.role, good.definition, good.allowed_tools, False, 30, budget_usd=0)
        with self.assertRaises(al.InvalidReservation):
            al.guarded_invoke(store, "analysis-1", repo, bad, "p", repo, CTX, "d", repo / "raw")

    def test_invalid_budget_cannot_slip_under_the_run_cap(self):  # a negative budget must not reduce counted spend
        repo = make_agent_repo()
        store = al.AttemptStore(repo / "rt", "T-X")
        store.write("earlier", {"status": "completed", "cost_usd": 5.5, "started": "2026-12-18T01:00:00Z"})
        mk = lambda b: al.RoleProfile("requirements-analyst", "requirements-analyst.md", ("Read",), False, 30, b)
        with self.assertRaises(al.InvalidReservation):
            al.guarded_invoke(store, "analysis-1", repo, mk(-1.0), "p", repo, CTX, "d", repo / "raw")
        with self.assertRaises(al.BudgetExceeded):  # a valid 1.00 reservation would exceed the 6.00 cap
            al.guarded_invoke(store, "analysis-1", repo, mk(1.0), "p", repo, CTX, "d", repo / "raw")
        self.assertEqual(self.executor.calls, 0)

    def test_run_cap_rejects_huge_numeric_strings(self):
        os.environ["BANTAY_RUN_BUDGET_USD"] = "9" * 400  # converts to infinity
        with self.assertRaises(al.AgentError):
            al.run_budget_cap()

    def test_huge_numbers_are_invalid_costs_not_exceptions(self):
        for huge in (10**400, -(10**400), 1e999):
            self.assertIsNone(al.valid_cost(huge))
            self.assertIsNone(al.valid_reservation(huge))

    def test_huge_reported_cost_keeps_the_full_reservation(self):
        for token in ("1" + "0" * 400, "1e999", "-1" + "0" * 400):
            with self.subTest(token=token[:12]):
                self.mode("reported_cost")
                os.environ["FAKE_REPORTED_COST_JSON"] = token
                repo = make_agent_repo()
                prof = al.PROFILES["requirements-analyst"]
                res = al.invoke_agent(repo, prof, analysis_prompt(repo), repo, CTX, repo / "raw", 1.0)
                self.assertEqual(res.status, "completed")
                self.assertFalse(res.cost_known)
                self.assertEqual(res.cost_usd, 1.0)

    def test_duplicated_cost_key_in_agent_output_keeps_the_reservation(self):
        self.mode("reported_cost")
        os.environ["FAKE_REPORTED_COST_JSON"] = '0.0, "total_cost_usd": 0.0'  # the key appears twice
        repo = make_agent_repo()
        res = al.invoke_agent(repo, al.PROFILES["requirements-analyst"], analysis_prompt(repo), repo, CTX,
                              repo / "raw", 1.0)
        self.assertEqual(res.status, "error")
        self.assertFalse(res.cost_known)
        self.assertEqual(res.cost_usd, 1.0)

    def test_exact_zero_actual_cost_is_known_and_accounted_as_zero(self):
        self.mode("reported_cost")
        os.environ["FAKE_REPORTED_COST_JSON"] = "0"
        repo = make_agent_repo()
        store = al.AttemptStore(repo / "rt", "T-X")
        rec = al.guarded_invoke(store, "analysis-1", repo, al.PROFILES["requirements-analyst"],
                                analysis_prompt(repo), repo, CTX, "d", repo / "raw")
        self.assertTrue(rec["cost_known"])
        self.assertEqual(rec["cost_usd"], 0.0)
        self.assertEqual(store.spent(), 0.0)  # a legitimate zero, read back through full validation

    def test_actual_cost_above_the_reservation_is_accounted_exactly_and_reads_back(self):
        self.mode("reported_cost")
        os.environ["FAKE_REPORTED_COST_JSON"] = "2.5"
        repo = make_agent_repo()
        store = al.AttemptStore(repo / "rt", "T-X")
        rec = al.guarded_invoke(store, "analysis-1", repo, al.PROFILES["requirements-analyst"],
                                analysis_prompt(repo), repo, CTX, "d", repo / "raw")
        self.assertEqual(rec["cost_usd"], 2.5)
        self.assertEqual(store.spent(), 2.5)
        self.assertEqual(store.read("analysis-1")["cost_usd"], 2.5)

    def test_stale_archive_keeps_a_positive_reservation_and_stays_valid(self):
        repo = make_agent_repo()
        store = al.AttemptStore(repo / "rt", "T-X")
        prof = al.PROFILES["requirements-analyst"]
        store.write("analysis-1", {"status": "running", "reserved_usd": 1.0, "started": "2000-01-01T00:00:00Z",
                                   "input_digest": "old", "role": prof.role})
        self.mode("happy")
        res = al.guarded_invoke(store, "analysis-1", repo, prof, analysis_prompt(repo), repo, CTX, "dig2",
                                repo / "raw")
        self.assertEqual(res["status"], "completed")
        archive = json.loads(next(store.dir.glob("analysis-1.stale-*.json")).read_text())
        self.assertEqual(archive["reserved_usd"], 1.0)
        self.assertGreaterEqual(archive["cost_usd"], archive["reserved_usd"])


# ---------- process containment, timeouts, interruption ----------

def _marker_alive() -> bool:
    """True if a process with this run's marker command line exists (checked from the host, across namespaces)."""
    marker_cmdline = b"sleep\x00" + os.environ["FAKE_CHILD_MARKER"].encode() + b"\x00"
    for p in Path("/proc").glob("[0-9]*"):
        try:
            if (p / "cmdline").read_bytes() == marker_cmdline and not (p / "stat").read_text().split(") ")[1].startswith("Z"):
                return True
        except OSError:
            continue
    return False


def _wait_gone(timeout=10.0) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        if not _marker_alive():
            return True
        time.sleep(0.2)
    return False


def _kill_marker_processes() -> None:
    """Test cleanup only: kill leftover fake grandchildren whose argv is exactly this run's marker."""
    marker = os.environ.get("FAKE_CHILD_MARKER", "")
    if not marker:
        return
    target = b"sleep\x00" + marker.encode() + b"\x00"
    for p in Path("/proc").glob("[0-9]*"):
        try:
            if (p / "cmdline").read_bytes() == target:
                os.kill(int(p.name), signal.SIGKILL)
        except OSError:
            continue


class ReliabilityTests(FakeBinMixin, unittest.TestCase):
    """Timeouts, process trees, unknown cost, interruption and stale attempts. Fake agents only: this is
    orchestration and process-containment evidence, not evidence of real agent execution or isolation."""

    def setUp(self):
        super().setUp()
        os.environ["FAKE_AGENT_SLEEP"] = "60"
        # unique per test, digits only: `sleep` must accept it as a number
        os.environ["FAKE_CHILD_MARKER"] = f"4003.{os.getpid()}{time.time_ns() % 1000:03d}"
        self.executor.contained = wrapper_available_here()  # real containment wherever namespaces start

    def tearDown(self):
        _kill_marker_processes()
        super().tearDown()

    def run_mode(self, mode, timeout=1, budget=1.0):
        self.mode(mode)
        repo = make_agent_repo()
        prof = al.RoleProfile("requirements-analyst", "requirements-analyst.md", ("Read", "Glob", "Grep"),
                              writes_code=False, timeout_seconds=timeout, budget_usd=budget)
        prompt = al.build_prompt(repo, prof, task(), "analysis", {})
        res = al.invoke_agent(repo, prof, prompt, repo, CTX, repo / "raw", budget)
        return res, prof, repo

    @unittest.skipUnless(wrapper_available_here(), "process-tree wrapper (unshare) cannot start here; containment test needs it")
    def test_timeout_kills_every_descendant(self):  # B
        self.executor.contained = True
        res, _, _ = self.run_mode("timeout_child")
        self.assertEqual(res.status, "timeout")
        self.assertTrue(_wait_gone(), "a grandchild survived the agent timeout")

    @unittest.skipUnless(wrapper_available_here(), "process-tree wrapper (unshare) cannot start here; containment test needs it")
    def test_detached_descendant_dies_with_its_namespace(self):  # B: the namespace, not the process group
        self.executor.contained = True
        res, _, _ = self.run_mode("timeout_detached")
        self.assertEqual(res.status, "timeout")
        self.assertTrue(_wait_gone(15), "a detached grandchild survived the namespace kill")

    def test_uncontained_run_does_not_stop_a_detached_descendant(self):  # documents the limit of group-kill alone
        self.executor.contained = False
        res, _, _ = self.run_mode("timeout_detached")
        self.assertEqual(res.status, "timeout")
        self.assertTrue(_marker_alive(), "expected the detached grandchild to survive without containment")
        _kill_marker_processes()

    def test_timeout_keeps_partial_output(self):  # A
        res, _, _ = self.run_mode("timeout_child")
        self.assertIn("partial output before the hang", Path(res.raw_path).read_text())
        _wait_gone()

    def test_timeout_is_charged_its_reservation_not_zero(self):  # A, D
        res, _, _ = self.run_mode("timeout_child", budget=1.0)
        self.assertFalse(res.cost_known)
        self.assertEqual(res.cost_usd, 1.0)
        _wait_gone()

    def test_unknown_cost_retains_reservation(self):  # A, D
        res, _, _ = self.run_mode("no_cost", timeout=30, budget=1.0)
        self.assertEqual(res.status, "completed")
        self.assertFalse(res.cost_known)
        self.assertEqual(res.cost_usd, 1.0)

    def test_malformed_output_retains_reservation(self):  # C, D
        res, _, _ = self.run_mode("malformed", timeout=30, budget=1.0)
        self.assertEqual(res.status, "error")
        self.assertFalse(res.cost_known)
        self.assertEqual(res.cost_usd, 1.0)

    @unittest.skipUnless(wrapper_available_here(), "process-tree wrapper (unshare) cannot start here; containment test needs it")
    def test_runner_sigkill_takes_the_agent_tree_down(self):  # C: runner termination after startup
        self.mode("timeout_child")
        code = ("import sys, pathlib; sys.path.insert(0, %r); import agent_layer as al; "
                "al.contained_run([sys.executable, '-I', %r, '-p', 'x'], pathlib.Path('.'), 120, al.auto_wrapper())"
                ) % (str(SCRIPTS), str(FAKE_SCRIPT))
        runner = subprocess.Popen([sys.executable, "-c", code], env=dict(os.environ))
        end = time.time() + 15
        while time.time() < end and not _marker_alive():
            time.sleep(0.2)
        self.assertTrue(_marker_alive(), "the agent tree never started")
        runner.kill()  # SIGKILL: no cleanup code runs in the runner
        runner.wait()
        self.assertTrue(_wait_gone(15), "the agent tree survived the runner being killed")

    def test_interrupted_attempt_is_charged_and_never_reused(self):  # C, D
        from unittest import mock
        repo = make_agent_repo()
        prof = al.PROFILES["requirements-analyst"]
        store = al.AttemptStore(repo / "rt", "T-X")
        with mock.patch.object(al, "invoke_agent", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                al.guarded_invoke(store, "analysis-1", repo, prof, "p", repo, CTX, "dig", repo / "raw")
        self.assertEqual(store.read("analysis-1")["status"], "interrupted")
        self.assertEqual(store.spent(), 1.0)  # full reservation charged
        self.mode("happy")
        out = al.guarded_invoke(store, "analysis-1", repo, prof, "p", repo, CTX, "dig", repo / "raw")
        self.assertFalse(out["resumed"])  # the interrupted attempt was not reused

    def test_timed_out_attempt_is_never_reused_as_completed(self):  # C
        repo = make_agent_repo()
        prof = al.RoleProfile("requirements-analyst", "requirements-analyst.md", ("Read", "Glob", "Grep"),
                              writes_code=False, timeout_seconds=1, budget_usd=1.0)
        store = al.AttemptStore(repo / "rt", "T-X")
        prompt = al.build_prompt(repo, prof, task(), "analysis", {})
        self.mode("timeout_child")
        first = al.guarded_invoke(store, "analysis-1", repo, prof, prompt, repo, CTX, "dig", repo / "raw")
        self.assertEqual(first["status"], "timeout")
        _wait_gone()
        self.mode("happy")
        second = al.guarded_invoke(store, "analysis-1", repo, prof, prompt, repo, CTX, "dig", repo / "raw")
        self.assertFalse(second["resumed"])
        self.assertEqual(second["status"], "completed")

    def test_run_cap_counts_timeouts_and_stops_further_calls(self):  # D
        os.environ["BANTAY_RUN_BUDGET_USD"] = "2.0"
        repo = make_agent_repo()
        prof = al.RoleProfile("requirements-analyst", "requirements-analyst.md", ("Read", "Glob", "Grep"),
                              writes_code=False, timeout_seconds=1, budget_usd=1.0)
        store = al.AttemptStore(repo / "rt", "T-X")
        self.mode("timeout")
        al.guarded_invoke(store, "a-1", repo, prof, "p", repo, CTX, "d1", repo / "raw")
        al.guarded_invoke(store, "a-2", repo, prof, "p", repo, CTX, "d2", repo / "raw")
        with self.assertRaises(al.BudgetExceeded):
            al.guarded_invoke(store, "a-3", repo, prof, "p", repo, CTX, "d3", repo / "raw")
        self.assertEqual(store.spent(), 2.0)
        self.assertEqual(self.executor.calls, 2)


# ---------- parent-death startup race (Phase 2) ----------

RACE_RUNNER = r'''
import os, pathlib, subprocess, sys, time
scripts, paused, marker, rel_fd, done_fd, use_wrapper = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4]), int(sys.argv[5]), sys.argv[6] == "1"
sys.path.insert(0, scripts)
import agent_layer as al

def hold():
    # Runs in the child after fork, BEFORE the parent-death protection is armed.
    pathlib.Path(paused).write_text("paused")
    os.read(rel_fd, 1)

argv = [sys.executable, "-c", "import pathlib, sys; pathlib.Path(sys.argv[1]).write_text('ran')", marker]
wrapper = al.auto_wrapper() if use_wrapper else ()
child = al.contained_spawn(argv, pathlib.Path("."), wrapper, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, pre_arm=hold, pass_fds=(rel_fd, done_fd))
time.sleep(600)
'''


def _wait_eof(fd: int, timeout: float) -> bool:
    """True once every holder of the write end has exited (the pipe reaches end-of-file)."""
    end = time.time() + timeout
    while time.time() < end:
        ready, _, _ = select.select([fd], [], [], 0.2)
        if ready and os.read(fd, 1) == b"":
            return True
    return False


class ParentDeathRaceTests(unittest.TestCase):
    """A runner that dies between fork and the protection being armed must not leave an unprotected child
    that goes on to start the agent. The child is paused at the exact point of the race, deterministically."""

    def race(self, kill_runner: bool, wrapper: bool):
        tmp = Path(tempfile.mkdtemp(prefix="race-"))
        paused, marker = tmp / "paused", tmp / "ran"
        rel_r, rel_w = os.pipe()
        done_r, done_w = os.pipe()
        runner = subprocess.Popen(
            [sys.executable, "-I", "-c", RACE_RUNNER, str(SCRIPTS), str(paused), str(marker),
             str(rel_r), str(done_w), "1" if wrapper else "0"],
            pass_fds=(rel_r, done_w), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        os.close(rel_r)
        os.close(done_w)
        try:
            end = time.time() + 20
            while not paused.exists() and time.time() < end:
                time.sleep(0.05)
            self.assertTrue(paused.exists(), "the child never reached the pause point")
            if kill_runner:
                os.kill(runner.pid, signal.SIGKILL)  # the runner dies while the child is unprotected
                runner.wait(timeout=10)
            os.write(rel_w, b"x")  # release the child
            os.close(rel_w)
            if kill_runner:
                self.assertTrue(_wait_eof(done_r, 60), "the paused child never exited")
                self.assertFalse(marker.exists(), "the child started the agent after its runner died")
            else:
                end = time.time() + 20
                while not marker.exists() and time.time() < end:
                    time.sleep(0.05)
                self.assertTrue(marker.exists(), "control: with a live runner the child must run")
        finally:
            runner.kill()
            runner.wait()
            os.close(done_r)

    def test_runner_death_before_protection_stops_the_child(self):  # deterministic race, direct child
        self.race(kill_runner=True, wrapper=False)

    @unittest.skipUnless(wrapper_available_here(), "process-tree wrapper (unshare) cannot start here; race test needs it")
    def test_runner_death_before_protection_stops_the_child_inside_the_namespace(self):
        self.race(kill_runner=True, wrapper=True)

    def test_control_live_runner_lets_the_child_run(self):  # the check does not break the normal path
        self.race(kill_runner=False, wrapper=False)


class ParentThreadLifecycleTests(unittest.TestCase):
    """PR_SET_PDEATHSIG is tied to the THREAD that created the child. These tests enforce the runner invariant
    (the spawning thread outlives the child) and document the kernel behaviour that makes it necessary.
    They prove nothing about a spawning thread that exits between fork and arming; production cannot reach that."""

    def setUp(self):
        self.marker_backup = os.environ.get("FAKE_CHILD_MARKER")
        os.environ["FAKE_CHILD_MARKER"] = f"4007.{os.getpid()}{time.time_ns() % 1000:03d}"

    def tearDown(self):
        _kill_marker_processes()
        if self.marker_backup is None:
            os.environ.pop("FAKE_CHILD_MARKER", None)
        else:
            os.environ["FAKE_CHILD_MARKER"] = self.marker_backup

    def test_production_modules_start_no_threads_or_worker_processes(self):  # the invariant's structural half
        for name in ("agent_layer.py", "agent_pipeline.py", "engineering_orchestrator.py"):
            text = (SCRIPTS / name).read_text(encoding="utf-8")
            for token in ("import threading", "from threading", "concurrent.futures", "ThreadPool",
                          "multiprocessing", "Thread(", "run_in_executor"):
                self.assertNotIn(token, text, f"{name} uses {token}: the spawning thread may no longer outlive the child")

    def _run_in_worker_thread(self, wrapper):
        marker = Path(tempfile.mkdtemp(prefix="thread-")) / "done"
        argv = [sys.executable, "-c",
                "import pathlib, sys, time; time.sleep(1.5); pathlib.Path(sys.argv[1]).write_text('done')", str(marker)]
        out = {}

        def work():
            out["spawn_thread"] = threading.get_ident()
            out["result"] = al.contained_run(argv, Path("."), 60, wrapper)
            out["return_thread"] = threading.get_ident()

        started = time.time()
        t = threading.Thread(target=work)
        t.start()
        t.join(90)
        self.assertFalse(t.is_alive())
        self.assertEqual(out["spawn_thread"], out["return_thread"])
        self.assertEqual(out["result"][0], 0, out["result"])  # the child was not killed by its spawner's thread
        self.assertTrue(marker.exists(), "the child did not run to completion")
        self.assertGreaterEqual(time.time() - started, 1.4)  # the spawning thread waited for the whole child life

    def test_contained_run_keeps_its_spawning_thread_alive_until_the_child_exits(self):
        self._run_in_worker_thread(())

    @unittest.skipUnless(wrapper_available_here(), "process-tree wrapper (unshare) cannot start here; namespace variant needs it")
    def test_same_invariant_inside_the_namespace(self):
        self._run_in_worker_thread(al.auto_wrapper())

    def test_a_spawning_thread_that_exits_early_gets_its_child_killed(self):  # documents the kernel semantic; fails safe
        holder = {}

        def spawn_and_exit():
            holder["proc"] = al.contained_spawn(["sleep", "30"], Path("."), ())

        t = threading.Thread(target=spawn_and_exit)
        t.start()
        t.join()
        proc = holder["proc"]
        try:
            proc.wait(timeout=15)
            self.assertEqual(proc.returncode, -signal.SIGKILL)
        finally:
            proc.kill()
            proc.wait()
            for pipe in (proc.stdout, proc.stderr):
                if pipe:
                    pipe.close()

    def _runner_killed_while_spawning_from_a_worker_thread(self, wrapper_expr):
        marker = os.environ["FAKE_CHILD_MARKER"]
        code = ("import sys, pathlib, threading; sys.path.insert(0, %r); import agent_layer as al; "
                "t = threading.Thread(target=lambda: al.contained_run(['sleep', %r], pathlib.Path('.'), 120, %s)); "
                "t.start(); t.join()") % (str(SCRIPTS), marker, wrapper_expr)
        runner = subprocess.Popen([sys.executable, "-I", "-c", code])
        try:
            end = time.time() + 15
            while time.time() < end and not _marker_alive():
                time.sleep(0.1)
            self.assertTrue(_marker_alive(), "the child never started")
            runner.kill()  # SIGKILL of the whole runner while a worker thread is the spawner
            runner.wait()
            self.assertTrue(_wait_gone(15), "the child survived the death of a runner whose spawner was a worker thread")
        finally:
            runner.kill()
            runner.wait()

    def test_whole_runner_sigkill_still_kills_a_child_spawned_from_a_worker_thread(self):
        self._runner_killed_while_spawning_from_a_worker_thread("()")

    @unittest.skipUnless(wrapper_available_here(), "process-tree wrapper (unshare) cannot start here; namespace variant needs it")
    def test_same_whole_runner_sigkill_inside_the_namespace(self):
        self._runner_killed_while_spawning_from_a_worker_thread("al.auto_wrapper()")


# ---------- the test seam and production entry points ----------

class ProductionEntryPointTests(unittest.TestCase):
    """install_test_executor is an explicit trusted test seam, not an isolation or authorization mechanism.
    Normal production entry points must have no way to reach it."""

    KEYS = GATE_VARS + ("FAKE_AGENT_MODE",)

    def setUp(self):
        import engineering_orchestrator as orch
        self.orch = orch
        self.saved = {k: os.environ.get(k) for k in self.KEYS}
        al.install_test_executor(None)
        self.repo = make_orchestrator_repo()
        self.sentinel = Path(tempfile.mkdtemp(prefix="entry-")) / "EXECUTED"
        self.exe = self.sentinel.parent / "real-looking-claude"
        self.exe.write_text(f"#!/bin/sh\n: > {shlex.quote(str(self.sentinel))}\n")
        self.exe.chmod(self.exe.stat().st_mode | stat.S_IEXEC)

    def tearDown(self):
        al.install_test_executor(None)
        for k, v in self.saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def go(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = self.orch.main(["--repo", str(self.repo), *args])
        return code, out.getvalue() + err.getvalue()

    def status(self):
        return json.loads((self.repo / "engineering" / "checkpoint.json").read_text())["tasks"][0]["status"]

    def test_seam_is_referenced_only_inside_agent_layer(self):
        for path in sorted(SCRIPTS.glob("*.py")):
            if path.name.startswith(("test_", "fake_")) or path.name == "agent_layer.py":
                continue
            text = path.read_text(encoding="utf-8")
            for token in ("install_test_executor", "TestDoubleExecutor", "_EXECUTOR"):
                self.assertNotIn(token, text, f"{path.name} reaches the test seam through {token}")
        for path in ROOT.glob(".github/**/*"):  # workflow and CI configuration
            if path.is_file():
                self.assertNotIn("install_test_executor", path.read_text(encoding="utf-8", errors="ignore"), str(path))

    def test_cli_has_no_flag_that_selects_an_executor(self):
        for flag in ("--executor", "--agent-bin", "--fake-agent", "--isolation-verified", "--test-executor"):
            with self.subTest(flag=flag):
                code, text = self.go(flag, "x", "continue")
                self.assertEqual(code, self.orch.EXIT_INVALID_REQUEST, text)  # unrecognized argument
                self.assertIn("Invalid request", text)
                self.assertEqual(self.status(), "ready")  # rejected before anything ran

    def test_continue_with_every_bypass_variable_set_still_refuses(self):  # end to end through the CLI
        os.environ.update({"BANTAY_FAKE_AGENT": "1", "BANTAY_AGENT_BIN": str(self.exe),
                           "BANTAY_ISOLATION_VERIFIED": "1", "BANTAY_TREE_WRAPPER": "none",
                           "FAKE_AGENT_MODE": "happy"})
        code, text = self.go("continue")
        self.assertEqual(code, self.orch.EXIT_REFUSED, text)
        self.assertIn("agent layer cannot run", text)
        self.assertEqual(self.status(), "ready")  # not failed, not done: refused before anything started
        self.assertFalse(self.sentinel.exists(), "a real-looking executable was started")
        self.assertIsInstance(al._EXECUTOR, al.RefusingExecutor)


if __name__ == "__main__":
    unittest.main()
