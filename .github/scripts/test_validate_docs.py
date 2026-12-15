"""Self-tests for validate_docs.py using controlled valid and invalid fixtures.

Each test builds a minimal temporary repository, so a failing check can be
attributed to exactly one injected defect.
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import validate_docs  # noqa: E402

SPEC = "SPEC.md"
AGENTS = "AGENTS.md"
SKILL = "SKILL.md"

BASE_AGENTS = """# Agents

## 15. CI failure recovery and execution control

### 15.3 Bounded repair budget
- Maximum: three repair cycles for one root cause.
- A transient failure may be retried at most twice without a code change.

### 15.4 CI monitoring limits
- Poll at most once every 30 seconds, at most 10 checks or 15 minutes.

## 16. Stop conditions

See [the recovery section](#15-ci-failure-recovery-and-execution-control) and [skill](SKILL.md#91-bounded-ci-failure-recovery).

## 17. Current status
Baseline only.
"""

BASE_SKILL = """# Skill

### 9.1 Bounded CI failure recovery
- Allow at most three repair cycles.
- Allow at most two no-change retries.
- Poll at most every 30 seconds and no more than 10 times or 15 minutes.
"""

BASE_SPEC = "# Specification\n\nProduct authority.\n"

CONFIG = {
    "required_files": [SPEC, AGENTS, SKILL],
    "allowed_root_markdown": [SPEC, AGENTS, SKILL],
    "required_headings": {
        AGENTS: [
            "## 15. CI failure recovery and execution control",
            "### 15.3 Bounded repair budget",
            "## 16. Stop conditions",
            "## 17. Current status",
        ],
        SKILL: ["### 9.1 Bounded CI failure recovery"],
    },
    "consistency_invariants": [
        {"id": "repair-cycle-maximum",
         "patterns": {AGENTS: "three repair cycles", SKILL: "three repair cycles"}},
        {"id": "transient-retry-limit",
         "patterns": {AGENTS: "retried at most twice without a code change",
                      SKILL: "at most two no-change retries"}},
        {"id": "monitoring-budget",
         "patterns": {AGENTS: "10 checks or 15 minutes", SKILL: "10 times or 15 minutes"}},
        {"id": "poll-interval",
         "patterns": {AGENTS: "once every 30 seconds", SKILL: "every 30 seconds"}},
    ],
    "forbidden_patterns": [
        {"id": "stale-next-activity", "files": [AGENTS, SKILL],
         "pattern": "approval/scaffold is the next activity"},
    ],
}


def build_repo(files=None, config=None):
    """Create a temporary repository; files maps relative path to content or None (omit)."""
    root = Path(tempfile.mkdtemp(prefix="docval-"))
    contents = {SPEC: BASE_SPEC, AGENTS: BASE_AGENTS, SKILL: BASE_SKILL}
    contents.update(files or {})
    for rel, text in contents.items():
        if text is None:
            continue
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    return root, (config if config is not None else json.loads(json.dumps(CONFIG)))


def errors_for(files=None, config=None):
    root, cfg = build_repo(files, config)
    return validate_docs.validate(root, cfg)


class ValidFixtureTests(unittest.TestCase):
    def test_valid_fixture_passes(self):
        self.assertEqual(errors_for(), [])


class StructureTests(unittest.TestCase):
    def test_missing_required_file_fails(self):
        errors = errors_for({SKILL: None})
        self.assertTrue(any("[required] file missing" in e for e in errors), errors)

    def test_unexpected_root_document_fails(self):
        errors = errors_for({"PRODUCT.md": "# Product\n"})
        self.assertTrue(any("[root] unexpected root document" in e for e in errors), errors)

    def test_missing_required_heading_fails(self):
        errors = errors_for({AGENTS: BASE_AGENTS.replace("## 16. Stop conditions", "## 16. Stops")})
        self.assertTrue(any("required heading not found: '## 16. Stop conditions'" in e
                            for e in errors), errors)


class MarkdownTests(unittest.TestCase):
    def test_unclosed_fence_fails(self):
        errors = errors_for({SPEC: "# Spec\n\n```text\nno closing fence\n"})
        self.assertTrue(any("[fence] unclosed fenced code block" in e for e in errors), errors)

    def test_broken_relative_link_fails(self):
        errors = errors_for({AGENTS: BASE_AGENTS + "\nSee [gone](MISSING.md).\n"})
        self.assertTrue(any("[link] missing target: MISSING.md" in e for e in errors), errors)

    def test_broken_anchor_fails(self):
        errors = errors_for({AGENTS: BASE_AGENTS + "\nSee [x](SKILL.md#no-such-heading).\n"})
        self.assertTrue(any("[anchor] no heading '#no-such-heading'" in e for e in errors), errors)

    def test_valid_cross_document_anchor_passes(self):
        errors = errors_for({AGENTS: BASE_AGENTS + "\nSee [x](SKILL.md#91-bounded-ci-failure-recovery).\n"})
        self.assertEqual(errors, [])

    def test_external_links_are_not_fetched(self):
        errors = errors_for({SPEC: "# Spec\n\n[site](https://example.invalid/page)\n"})
        self.assertEqual(errors, [])

    def test_link_inside_code_fence_is_ignored(self):
        text = "# Spec\n\n```md\n[gone](MISSING.md)\n```\n"
        self.assertEqual(errors_for({SPEC: text}), [])


class ConsistencyTests(unittest.TestCase):
    def test_retry_limit_drift_detected(self):
        drifted = BASE_SKILL.replace("at most two no-change retries", "at most five no-change retries")
        errors = errors_for({SKILL: drifted})
        self.assertTrue(any("[invariant:transient-retry-limit]" in e for e in errors), errors)

    def test_monitoring_budget_drift_detected(self):
        drifted = BASE_AGENTS.replace("10 checks or 15 minutes", "50 checks or 90 minutes")
        errors = errors_for({AGENTS: drifted})
        self.assertTrue(any("[invariant:monitoring-budget]" in e for e in errors), errors)

    def test_obsolete_instruction_detected(self):
        stale = BASE_AGENTS + "\nEI-01 approval/scaffold is the next activity.\n"
        errors = errors_for({AGENTS: stale})
        self.assertTrue(any("[forbidden:stale-next-activity]" in e for e in errors), errors)


class EntrypointTests(unittest.TestCase):
    def test_main_returns_nonzero_on_invalid_fixture(self):
        root, cfg = build_repo({SKILL: None})
        (root / ".github").mkdir(exist_ok=True)
        (root / ".github" / "doc-validation.json").write_text(json.dumps(cfg), encoding="utf-8")
        self.assertEqual(validate_docs.main(["--root", str(root)]), 1)

    def test_main_returns_zero_on_valid_fixture(self):
        root, cfg = build_repo()
        (root / ".github").mkdir(exist_ok=True)
        (root / ".github" / "doc-validation.json").write_text(json.dumps(cfg), encoding="utf-8")
        self.assertEqual(validate_docs.main(["--root", str(root)]), 0)


if __name__ == "__main__":
    unittest.main()
