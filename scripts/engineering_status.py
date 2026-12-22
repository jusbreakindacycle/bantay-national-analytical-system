#!/usr/bin/env python3
"""Read-only engineering status for BANTAY.

Reads engineering/checkpoint.json and compares its recorded commit identifiers
with live Git and GitHub state. It never writes files, never pushes, never
changes a branch or PR, and never prints credentials.

Usage:
    python3 scripts/engineering_status.py              # checkpoint + live drift
    python3 scripts/engineering_status.py --offline    # checkpoint only

Exit status: 0 = checkpoint valid and no drift; 1 = invalid checkpoint or drift;
2 = cannot read the checkpoint.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

REQUIRED_KEYS = {
    "schema_version", "updated_utc", "canonical_main_sha", "mode", "milestone",
    "active_task", "next_eligible_task", "completed", "blocked",
    "owner_decisions", "branches_and_prs", "test_results", "agentic_qa",
    "authorization_record",
}
ALLOWED_MODES = {"synthetic-only"}
TASK_LIST_KEYS = ("completed", "blocked", "owner_decisions", "branches_and_prs",
                  "test_results", "agentic_qa", "authorization_record")


def validate_checkpoint(data: object) -> list[str]:
    """Return a list of schema errors. An empty list means the checkpoint is valid."""
    if not isinstance(data, dict):
        return ["checkpoint root must be a JSON object"]
    errors: list[str] = []
    missing = sorted(REQUIRED_KEYS - data.keys())
    if missing:
        errors.append(f"missing keys: {', '.join(missing)}")
    if data.get("schema_version") != 1:
        errors.append("schema_version must be 1")
    if data.get("mode") not in ALLOWED_MODES:
        errors.append("mode must be 'synthetic-only' while identity, custody and oversight controls are unresolved")
    sha = data.get("canonical_main_sha", "")
    # The repository uses SHA-256 object ids (64 hex characters); SHA-1 ids (40) are also accepted.
    if not (isinstance(sha, str) and len(sha) in (40, 64) and all(c in "0123456789abcdef" for c in sha)):
        errors.append("canonical_main_sha must be a full 40- or 64-character lowercase hex commit id")
    for key in TASK_LIST_KEYS:
        if key in data and not isinstance(data[key], list):
            errors.append(f"{key} must be a list")
    for item in data.get("blocked", []) if isinstance(data.get("blocked"), list) else []:
        if not (isinstance(item, dict) and item.get("blocker") and item.get("decision_ref")):
            errors.append("every blocked task needs a blocker and a decision_ref")
    if isinstance(data.get("agentic_qa"), list):
        for item in data["agentic_qa"]:
            if isinstance(item, dict) and item.get("reviewer_context") == "same-environment" and item.get("independence_claimed"):
                errors.append("agentic QA must not claim independence when reviewer_context is same-environment")
    return errors


def compare_with_live(data: dict, live: dict[str, str]) -> list[str]:
    """Return drift messages where recorded commit ids differ from live ones.

    `live` maps a branch name to its current full commit id. A branch missing
    from `live` is reported, not ignored.
    """
    drift: list[str] = []
    if "main" in live and live["main"] != data.get("canonical_main_sha"):
        drift.append(f"main is {live['main'][:7]}, checkpoint records {str(data.get('canonical_main_sha'))[:7]}")
    for entry in data.get("branches_and_prs", []):
        ref = entry.get("ref")
        recorded = str(entry.get("sha", ""))
        if not recorded:
            drift.append(f"{ref}: no commit id recorded; cannot verify")
        elif len(recorded) < 7:
            drift.append(f"{ref}: recorded commit id '{recorded}' is too short to verify (need at least 7 characters)")
        elif ref not in live:
            drift.append(f"{ref}: not found live (recorded {recorded[:7]})")
        elif not live[ref].startswith(recorded):
            drift.append(f"{ref}: live {live[ref][:7]}, recorded {recorded[:7]}")
    return drift


def summarize(data: dict) -> str:
    lines = [
        f"Milestone : {data.get('milestone')}",
        f"Active    : {data.get('active_task')}",
        f"Next      : {data.get('next_eligible_task')}",
        f"Completed : {len(data.get('completed', []))} task(s)",
        f"Blockers  : {len(data.get('blocked', []))} blocker record(s)",
    ]
    open_decisions = [d for d in data.get("owner_decisions", []) if d.get("status") == "open"]
    lines.append(f"Owner decisions open: {len(open_decisions)}")
    for d in open_decisions:
        lines.append(f"  - {d.get('id')}: {d.get('question')}")
    return "\n".join(lines)


def live_branch_heads(repo: Path) -> dict[str, str]:
    """Read remote branch heads with `git ls-remote`. Read-only."""
    result = subprocess.run(
        ["git", "-C", str(repo), "ls-remote", "--heads", "origin"],
        capture_output=True, text=True, timeout=60, check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(f"git ls-remote failed: {result.stderr.strip()[:200]}")
    heads: dict[str, str] = {}
    for line in result.stdout.splitlines():
        sha, _, ref = line.partition("\t")
        if ref.startswith("refs/heads/"):
            heads[ref[len("refs/heads/"):]] = sha
    return heads


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repo", default=".", help="repository root")
    parser.add_argument("--offline", action="store_true", help="do not contact the remote")
    args = parser.parse_args(argv)
    repo = Path(args.repo).resolve()
    path = repo / "engineering" / "checkpoint.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"Cannot read checkpoint {path}: {exc}")
        return 2

    status = 0
    errors = validate_checkpoint(data)
    print("== Checkpoint ==")
    print(summarize(data) if isinstance(data, dict) else "(invalid)")
    if errors:
        status = 1
        print("Schema errors:")
        for e in errors:
            print(f"  - {e}")
    if not args.offline:
        print("== Live drift (read-only ls-remote) ==")
        try:
            drift = compare_with_live(data, live_branch_heads(repo))
        except (RuntimeError, OSError, subprocess.TimeoutExpired) as exc:
            print(f"  cannot read live state: {exc}")
            return 1 if status else 2
        if drift:
            status = 1
            for d in drift:
                print(f"  - {d}")
        else:
            print("  none; recorded commits match live remote heads")
    return status


if __name__ == "__main__":
    sys.exit(main())
