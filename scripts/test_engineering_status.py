"""Tests for engineering_status.py. Standard library only; no network access."""
import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import engineering_status as es  # noqa: E402

SCRIPT = Path(__file__).parent / "engineering_status.py"
CHECKPOINT = Path(__file__).resolve().parents[1] / "engineering" / "checkpoint.json"
SHA_A = "a" * 40
SHA_B = "b" * 40


def valid() -> dict:
    return {
        "schema_version": 1, "updated_utc": "2026-12-16T00:00:00Z",
        "canonical_main_sha": SHA_A, "mode": "synthetic-only", "milestone": "m",
        "active_task": None, "next_eligible_task": "n",
        "completed": [], "blocked": [], "owner_decisions": [],
        "branches_and_prs": [{"ref": "main", "sha": SHA_A}],
        "test_results": [], "agentic_qa": [], "authorization_record": [],
    }


class ValidateTests(unittest.TestCase):
    def test_valid_checkpoint_has_no_errors(self):
        self.assertEqual(es.validate_checkpoint(valid()), [])

    def test_non_object_rejected(self):
        self.assertTrue(es.validate_checkpoint([]))

    def test_missing_key_reported(self):
        d = valid()
        del d["milestone"]
        self.assertTrue(any("milestone" in e for e in es.validate_checkpoint(d)))

    def test_non_synthetic_mode_rejected(self):
        d = valid()
        d["mode"] = "operational"
        self.assertTrue(any("synthetic-only" in e for e in es.validate_checkpoint(d)))

    def test_short_or_uppercase_sha_rejected(self):
        for bad in ("abc", "A" * 40, ""):
            d = valid()
            d["canonical_main_sha"] = bad
            self.assertTrue(es.validate_checkpoint(d), bad)

    def test_sha256_object_id_accepted(self):
        d = valid()
        d["canonical_main_sha"] = "c" * 64
        self.assertEqual(es.validate_checkpoint(d), [])

    def test_blocked_task_needs_decision_reference(self):
        d = valid()
        d["blocked"] = [{"id": "T", "blocker": "x"}]
        self.assertTrue(any("decision_ref" in e for e in es.validate_checkpoint(d)))

    def test_same_environment_qa_cannot_claim_independence(self):
        d = valid()
        d["agentic_qa"] = [{"reviewer_context": "same-environment", "independence_claimed": True}]
        self.assertTrue(any("independence" in e for e in es.validate_checkpoint(d)))

    def test_list_fields_must_be_lists(self):
        d = valid()
        d["completed"] = {"not": "a list"}
        self.assertTrue(any("completed" in e for e in es.validate_checkpoint(d)))


    def test_summary_counts_blocker_records_not_tasks(self):
        d = valid()
        d["blocked"] = [{"id": "BLK-X", "blocker": "wait", "decision_ref": "D-X", "task_refs": []}]
        self.assertIn("Blockers  : 1 blocker record(s)", es.summarize(d))


class DriftTests(unittest.TestCase):
    def test_matching_heads_produce_no_drift(self):
        self.assertEqual(es.compare_with_live(valid(), {"main": SHA_A}), [])

    def test_moved_branch_is_reported(self):
        d = valid()
        d["branches_and_prs"].append({"ref": "feat/x", "sha": SHA_A})
        drift = es.compare_with_live(d, {"main": SHA_A, "feat/x": SHA_B})
        self.assertTrue(any("feat/x" in x for x in drift))

    def test_missing_branch_is_reported_not_ignored(self):
        d = valid()
        d["branches_and_prs"].append({"ref": "gone", "sha": SHA_A})
        self.assertTrue(any("not found live" in x for x in es.compare_with_live(d, {"main": SHA_A})))

    def test_empty_recorded_sha_is_reported_not_treated_as_match(self):
        d = valid()
        d["branches_and_prs"].append({"ref": "feat/y", "sha": ""})
        drift = es.compare_with_live(d, {"main": SHA_A, "feat/y": SHA_B})
        self.assertTrue(any("feat/y" in x and "no commit id" in x for x in drift))

    def test_short_recorded_sha_is_reported(self):
        d = valid()
        d["branches_and_prs"].append({"ref": "feat/z", "sha": "bbb"})
        drift = es.compare_with_live(d, {"main": SHA_A, "feat/z": SHA_B})
        self.assertTrue(any("too short" in x for x in drift))

    def test_main_mismatch_reported(self):
        self.assertTrue(es.compare_with_live(valid(), {"main": SHA_B}))


class CliTests(unittest.TestCase):
    def test_offline_run_on_repository_checkpoint_is_valid(self):
        result = subprocess.run([sys.executable, str(SCRIPT), "--repo", str(CHECKPOINT.parents[1]), "--offline"],
                                capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Milestone", result.stdout)

    def test_unreadable_checkpoint_exits_2(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = subprocess.run([sys.executable, str(SCRIPT), "--repo", tmp, "--offline"],
                                    capture_output=True, text=True, timeout=60)
            self.assertEqual(result.returncode, 2)

    def test_invalid_checkpoint_exits_1(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "engineering").mkdir()
            bad = copy.deepcopy(valid())
            bad["mode"] = "operational"
            (Path(tmp) / "engineering" / "checkpoint.json").write_text(json.dumps(bad))
            result = subprocess.run([sys.executable, str(SCRIPT), "--repo", tmp, "--offline"],
                                    capture_output=True, text=True, timeout=60)
            self.assertEqual(result.returncode, 1)
            self.assertIn("synthetic-only", result.stdout)

    def test_script_writes_nothing(self):
        before = sorted(p.name for p in CHECKPOINT.parent.iterdir())
        subprocess.run([sys.executable, str(SCRIPT), "--offline"], capture_output=True, timeout=60)
        self.assertEqual(before, sorted(p.name for p in CHECKPOINT.parent.iterdir()))


if __name__ == "__main__":
    unittest.main()
