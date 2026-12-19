"""Tests for the agent execution layer (agent_layer.py, agent_pipeline.py).

Two kinds of test here:
- Orchestration tests use scripts/fake_agent.py, a CONTROLLED FAKE. They prove the
  gates, scope checks, QA separation, resume and budget logic. They do not prove
  real agent execution.
- test_real_claude_* (in a separate class) call the real claude binary; they run only
  when the environment variable BANTAY_REAL_AGENT_SMOKE=1 is set, because they use
  the owner's account quota.

Every test builds its own temporary git repository. Nothing touches the real checkpoint.
"""
import contextlib
import io
import json
import os
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
ROOT = SCRIPTS.parent
sys.path.insert(0, str(SCRIPTS))
import agent_layer as al  # noqa: E402
import agent_pipeline as ap  # noqa: E402

PY_QUOTED = shlex.quote(sys.executable)
ENV = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
       "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
VERIFY = ["python3 -c \"import pathlib, sys; sys.exit(0 if pathlib.Path('scripts/feature.py').exists() else 1)\""]
UNSATISFIABLE = ["python3 -c \"import sys; sys.exit(0 if 'never_written_marker' in open('scripts/feature.py').read() else 1)\""]


def make_fake_bin(tmp: Path) -> Path:
    """A wrapper executable that runs the controlled fake agent, as BANTAY_AGENT_BIN."""
    wrapper = tmp / "fake-claude"
    wrapper.write_text(f"#!/bin/sh\nexec {sys.executable} -I {SCRIPTS / 'fake_agent.py'} \"$@\"\n")
    wrapper.chmod(wrapper.stat().st_mode | stat.S_IEXEC)
    return wrapper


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


class FakeBinMixin:
    def setUp(self):
        self.bindir = Path(tempfile.mkdtemp(prefix="fake-bin-"))
        self.fake = make_fake_bin(self.bindir)
        self.env_backup = {k: os.environ.get(k) for k in
                           ("BANTAY_AGENT_BIN", "BANTAY_ISOLATION_VERIFIED", "BANTAY_FAKE_AGENT", "BANTAY_TREE_WRAPPER",
                            "FAKE_AGENT_MODE", "FAKE_QA_STATE", "BANTAY_RUN_BUDGET_USD",
                            "FAKE_IMPL_ATTEMPT")}
        os.environ["BANTAY_AGENT_BIN"] = str(self.fake)
        os.environ["BANTAY_FAKE_AGENT"] = "1"  # a controlled fake, not a real agent
        os.environ["BANTAY_TREE_WRAPPER"] = "none"  # fakes run without the process-tree wrapper (CI-safe)
        os.environ.pop("FAKE_IMPL_ATTEMPT", None)
        os.environ["FAKE_QA_STATE"] = str(self.bindir / "qa-state")
        os.environ.pop("BANTAY_RUN_BUDGET_USD", None)

    def tearDown(self):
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
        os.environ["BANTAY_ISOLATION_VERIFIED"] = "1"  # checks the command shape only; nothing is executed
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
        from agent_layer import PROFILES
        self.assertIn("Bash", PROFILES["independent-context-qa-reviewer"].allowed_tools)
        self.assertIn("Bash", PROFILES["implementation-engineer"].allowed_tools)
        self.assertNotIn("Bash", PROFILES["requirements-analyst"].allowed_tools)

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


# ---------- invocation through the fake binary ----------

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
        os.environ.pop("FAKE_AGENT_SLEEP", None)

    def test_missing_binary_is_a_hard_error(self):
        os.environ["BANTAY_AGENT_BIN"] = "/nonexistent/agent-binary"
        with self.assertRaises(al.AgentError):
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
        os.environ["BANTAY_AGENT_BIN"] = "/nonexistent/binary"  # if it ran again, this would fail
        again = al.guarded_invoke(store, "analysis-1", repo, prof, prompt, repo, exp, digest, runtime / "raw")
        self.assertTrue(again["resumed"])
        self.assertEqual(again["status"], "completed")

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
        os.environ["BANTAY_AGENT_BIN"] = "/nonexistent/binary"
        with self.assertRaises(al.BudgetExceeded):
            al.guarded_invoke(store, "analysis-1", repo, prof, "p", repo,
                              {"role": prof.role, "task": "T-X", "stage": "analysis"}, "d", runtime / "raw")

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


class DelegationIntegrationTests(FakeBinMixin, unittest.TestCase):
    """The runner's continue loop delegates an agent task, applies the outcome, and stops correctly."""

    def setUp(self):
        super().setUp()
        import engineering_orchestrator as orch
        self.orch = orch
        self.repo = make_agent_repo()
        (self.repo / "engineering").mkdir()
        cp = {"schema_version": 1, "updated_utc": "2026-12-18T00:00:00Z", "canonical_main_sha": "c" * 64,
              "mode": "synthetic-only", "milestone": "test", "active_task": None, "next_eligible_task": "T-X",
              "completed": [], "blocked": [], "owner_decisions": [], "branches_and_prs": [], "test_results": [],
              "agentic_qa": [], "authorization_record": [], "defects": [],
              "tasks": [{"id": "T-X", "title": "feature", "requirement": "provide scripts/feature.py",
                         "requires": [], "status": "ready", "authority": "executable", "completion": "agent",
                         "allowed_files": ["scripts/feature.py"], "verify": VERIFY,
                         "limitations": ["fake only"], "manual_steps": ["open it"]}]}
        (self.repo / "engineering" / "checkpoint.json").write_text(json.dumps(cp, indent=2))
        subprocess.run(["git", "add", "-A"], cwd=self.repo, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "checkpoint"], cwd=self.repo, check=True, env=ENV)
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

    def test_delegation_can_be_switched_off(self):
        os.environ["BANTAY_DELEGATE"] = "0"
        code, out = self.go()
        self.assertIn("delegation required", out)
        self.assertEqual(self.status(), "awaiting_agent")
        os.environ.pop("BANTAY_DELEGATE", None)


class RealAgentSmokeTests(unittest.TestCase):
    """Calls the real claude binary. Runs only when BANTAY_REAL_AGENT_SMOKE=1 (uses account quota)."""

    @unittest.skipUnless(os.environ.get("BANTAY_REAL_AGENT_SMOKE") == "1" and os.environ.get("BANTAY_ISOLATION_VERIFIED") == "1", "real agent smoke not authorised: needs BANTAY_REAL_AGENT_SMOKE=1 and BANTAY_ISOLATION_VERIFIED=1")
    def test_real_claude_returns_structured_result(self):
        proc = subprocess.run(["claude", "-p", "Reply with exactly: SMOKE-OK", "--output-format", "json",
                               "--no-session-persistence", "--max-budget-usd", "0.25"],
                              capture_output=True, text=True, timeout=240)
        data = json.loads(proc.stdout)
        self.assertFalse(data.get("is_error"), data.get("result"))
        self.assertEqual(data.get("result", "").strip(), "SMOKE-OK")


if __name__ == "__main__":
    unittest.main()


class FailClosedIsolationTests(unittest.TestCase):
    """The real claude binary must be refused unless the isolation flag is set. Fake agents are unaffected."""

    def setUp(self):
        self.saved = {k: os.environ.pop(k, None) for k in ("BANTAY_AGENT_BIN", "BANTAY_ISOLATION_VERIFIED",
                                                            "BANTAY_FAKE_AGENT", "BANTAY_TREE_WRAPPER")}

    def tearDown(self):
        for k, v in self.saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def test_real_agent_refused_without_isolation_flag(self):
        from agent_layer import AgentError, agent_command, PROFILES
        with self.assertRaises(AgentError) as ctx:
            agent_command("p", PROFILES["requirements-analyst"], 1.0)
        self.assertIn("refused", str(ctx.exception))

    def test_real_agent_allowed_only_with_explicit_flag(self):
        from agent_layer import agent_command, PROFILES
        os.environ["BANTAY_ISOLATION_VERIFIED"] = "1"
        cmd = agent_command("p", PROFILES["requirements-analyst"], 1.0)
        self.assertEqual(cmd[0], "claude")

    def test_fake_agent_binary_needs_no_isolation_flag(self):
        from agent_layer import agent_command, PROFILES
        os.environ["BANTAY_AGENT_BIN"] = "/bin/true"
        os.environ["BANTAY_FAKE_AGENT"] = "1"
        self.assertEqual(agent_command("p", PROFILES["requirements-analyst"], 1.0)[0], "/bin/true")

    def test_custom_binary_without_fake_marker_is_treated_as_real(self):  # closes the gate bypass
        from agent_layer import AgentError, agent_command, PROFILES
        os.environ["BANTAY_AGENT_BIN"] = "/usr/local/bin/claude"  # a real binary under another name
        with self.assertRaises(AgentError):
            agent_command("p", PROFILES["requirements-analyst"], 1.0)

    def test_containment_cannot_be_disabled_for_real_agents(self):
        from agent_layer import AgentError, tree_wrapper
        os.environ["BANTAY_TREE_WRAPPER"] = "none"
        os.environ["BANTAY_AGENT_BIN"] = "/usr/local/bin/claude"
        with self.assertRaises(AgentError):
            tree_wrapper()


class ScopeBaseTests(unittest.TestCase):
    """Regression: a base that moved after the agent branch was created must not count as out-of-scope work."""

    def test_moved_base_is_not_counted_as_agent_change(self):
        import subprocess, tempfile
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
        # the old behaviour (diff against the moved base) would have flagged runner.py as out of scope
        self.assertIn("runner.py", al.changed_files(d, "main"))


class RefusedAttemptRecordTests(unittest.TestCase):
    """A refused real-agent call must not leave a running reservation behind."""

    def test_refused_call_releases_its_reservation(self):
        import tempfile
        from agent_layer import AttemptStore, PROFILES, guarded_invoke, AgentError
        os.environ.pop("BANTAY_AGENT_BIN", None)
        os.environ.pop("BANTAY_ISOLATION_VERIFIED", None)
        tmp = Path(tempfile.mkdtemp())
        store = AttemptStore(tmp, "T-r")
        with self.assertRaises(AgentError):
            guarded_invoke(store, "qa-1", tmp, PROFILES["independent-context-qa-reviewer"], "p", tmp,
                           {"role": "x", "task": "T-r", "stage": "qa"}, "dig", tmp / "raw")
        rec = store.read("qa-1")
        self.assertEqual(rec["status"], "refused")
        self.assertEqual(store.spent(), 0.0)  # no reservation left counting against the budget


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


def wrapper_available_here() -> bool:
    return al.wrapper_available()


class ReliabilityTests(FakeBinMixin, unittest.TestCase):
    """Timeouts, process trees, unknown cost, interruption and stale attempts. Fake agents only: this is
    orchestration and process-containment evidence, not evidence of real agent execution or isolation."""

    def setUp(self):
        super().setUp()
        self.env_extra = {k: os.environ.get(k) for k in ("FAKE_AGENT_SLEEP", "FAKE_CHILD_MARKER")}
        os.environ["FAKE_AGENT_SLEEP"] = "60"
        # unique per test, digits only: `sleep` must accept it as a number
        os.environ["FAKE_CHILD_MARKER"] = f"4003.{os.getpid()}{time.time_ns() % 1000:03d}"

    def tearDown(self):
        for k, v in self.env_extra.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        super().tearDown()

    def run_mode(self, mode, timeout=1, budget=1.0):
        self.mode(mode)
        repo = make_agent_repo()
        prof = al.RoleProfile("requirements-analyst", "requirements-analyst.md", ("Read", "Glob", "Grep"),
                              writes_code=False, timeout_seconds=timeout, budget_usd=budget)
        prompt = al.build_prompt(repo, prof, task(), "analysis", {})
        res = al.invoke_agent(repo, prof, prompt, repo, {"role": prof.role, "task": "T-X", "stage": "analysis"},
                              repo / "raw", budget)
        return res, prof, repo

    @unittest.skipUnless(wrapper_available_here(), "process-tree wrapper (unshare) cannot start here; containment tests need it")
    def test_timeout_kills_every_descendant(self):  # B
        os.environ["BANTAY_TREE_WRAPPER"] = "auto"  # real containment, not the fake-only bypass
        res, _, _ = self.run_mode("timeout_child")
        self.assertEqual(res.status, "timeout")
        self.assertTrue(_wait_gone(), "a grandchild survived the agent timeout")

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

    @unittest.skipUnless(wrapper_available_here(), "process-tree wrapper (unshare) cannot start here; containment tests need it")
    def test_runner_sigkill_takes_the_agent_tree_down(self):  # C: runner termination
        os.environ["BANTAY_TREE_WRAPPER"] = "auto"
        self.mode("timeout_child")
        code = ("import sys, pathlib; sys.path.insert(0, %r); import agent_layer as al; "
                "al.run_tree([%r, '-p', 'x'], pathlib.Path('.'), 120)") % (str(SCRIPTS), str(self.fake))
        runner = subprocess.Popen([sys.executable, "-c", code], env=dict(os.environ))
        end = time.time() + 15
        while time.time() < end and not _marker_alive():
            time.sleep(0.2)
        self.assertTrue(_marker_alive(), "the agent tree never started")
        runner.kill()  # SIGKILL: no cleanup code runs in the runner
        runner.wait()
        self.assertTrue(_wait_gone(15), "the agent tree survived the runner being killed")

    def test_missing_executable_is_refused_with_no_cost(self):  # C: refusal before invocation
        os.environ["BANTAY_AGENT_BIN"] = "/nonexistent/agent-binary"
        repo = make_agent_repo()
        prof = al.PROFILES["requirements-analyst"]
        store = al.AttemptStore(repo / "rt", "T-X")
        with self.assertRaises(al.AgentError):
            al.guarded_invoke(store, "analysis-1", repo, prof, "p", repo, {"role": prof.role, "task": "T-X", "stage": "analysis"},
                              "dig", repo / "raw")
        rec = store.read("analysis-1")
        self.assertEqual(rec["status"], "refused")
        self.assertEqual(store.spent(), 0.0)

    def test_interrupted_attempt_is_charged_and_never_reused(self):  # C, D
        from unittest import mock
        repo = make_agent_repo()
        prof = al.PROFILES["requirements-analyst"]
        store = al.AttemptStore(repo / "rt", "T-X")
        ctx = {"role": prof.role, "task": "T-X", "stage": "analysis"}
        with mock.patch.object(al, "invoke_agent", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                al.guarded_invoke(store, "analysis-1", repo, prof, "p", repo, ctx, "dig", repo / "raw")
        self.assertEqual(store.read("analysis-1")["status"], "interrupted")
        self.assertEqual(store.spent(), 1.0)  # full reservation charged
        self.mode("happy")
        out = al.guarded_invoke(store, "analysis-1", repo, prof, "p", repo, ctx, "dig", repo / "raw")
        self.assertFalse(out["resumed"])  # the interrupted attempt was not reused

    def test_timed_out_attempt_is_never_reused_as_completed(self):  # C
        repo = make_agent_repo()
        prof = al.RoleProfile("requirements-analyst", "requirements-analyst.md", ("Read", "Glob", "Grep"),
                              writes_code=False, timeout_seconds=1, budget_usd=1.0)
        store = al.AttemptStore(repo / "rt", "T-X")
        ctx = {"role": prof.role, "task": "T-X", "stage": "analysis"}
        prompt = al.build_prompt(repo, prof, task(), "analysis", {})
        self.mode("timeout_child")
        first = al.guarded_invoke(store, "analysis-1", repo, prof, prompt, repo, ctx, "dig", repo / "raw")
        self.assertEqual(first["status"], "timeout")
        _wait_gone()
        self.mode("happy")
        second = al.guarded_invoke(store, "analysis-1", repo, prof, prompt, repo, ctx, "dig", repo / "raw")
        self.assertFalse(second["resumed"])
        self.assertEqual(second["status"], "completed")

    def test_stale_running_attempt_is_archived_and_still_counted(self):  # C, D
        repo = make_agent_repo()
        prof = al.PROFILES["requirements-analyst"]
        store = al.AttemptStore(repo / "rt", "T-X")
        store.write("analysis-1", {"status": "running", "reserved_usd": 1.0, "started": "2000-01-01T00:00:00Z",
                                   "input_digest": "old", "role": prof.role})
        self.mode("happy")
        ctx = {"role": prof.role, "task": "T-X", "stage": "analysis"}
        al.guarded_invoke(store, "analysis-1", repo, prof, "p", repo, ctx, "dig2", repo / "raw")
        archived = list(store.dir.glob("analysis-1.stale-*.json"))
        self.assertEqual(len(archived), 1)
        self.assertEqual(json.loads(archived[0].read_text())["cost_usd"], 1.0)
        self.assertGreaterEqual(store.spent(), 1.0)  # the reservation is still counted

    def test_run_cap_counts_timeouts_and_stops_further_calls(self):  # D
        os.environ["BANTAY_RUN_BUDGET_USD"] = "2.0"
        try:
            repo = make_agent_repo()
            prof = al.RoleProfile("requirements-analyst", "requirements-analyst.md", ("Read", "Glob", "Grep"),
                                  writes_code=False, timeout_seconds=1, budget_usd=1.0)
            store = al.AttemptStore(repo / "rt", "T-X")
            ctx = {"role": prof.role, "task": "T-X", "stage": "analysis"}
            self.mode("timeout_child")
            al.guarded_invoke(store, "a-1", repo, prof, "p", repo, ctx, "d1", repo / "raw")
            al.guarded_invoke(store, "a-2", repo, prof, "p", repo, ctx, "d2", repo / "raw")
            with self.assertRaises(al.BudgetExceeded):
                al.guarded_invoke(store, "a-3", repo, prof, "p", repo, ctx, "d3", repo / "raw")
            self.assertEqual(store.spent(), 2.0)
            _wait_gone()
        finally:
            os.environ.pop("BANTAY_RUN_BUDGET_USD", None)

