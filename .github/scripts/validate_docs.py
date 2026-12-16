#!/usr/bin/env python3
"""Validate BANTAY governance documentation.

Standard library only. Exit status 0 means every check passed; 1 means at
least one check failed. The checks are deterministic structural assertions
(files, fences, links, anchors, headings, invariant phrases and forbidden
phrases). They do not judge the meaning or legal sufficiency of a document.
"""
import argparse
import json
import re
import sys
from pathlib import Path

LINK_RE = re.compile(r"\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
HEADING_RE = re.compile(r"^(#{1,6})\s+(.*\S)\s*$")
FENCE_RE = re.compile(r"^\s*```")
EXTERNAL_RE = re.compile(r"^(https?:|mailto:|tel:)", re.IGNORECASE)
SKIP_DIRS = {".git"}


def github_slug(heading_text):
    """Approximate GitHub's heading anchor algorithm."""
    text = heading_text.strip().lower()
    text = re.sub(r"[^\w\- ]", "", text)
    return text.replace(" ", "-")


def prose_lines(lines):
    """Yield (line_number, text) for lines outside fenced code blocks."""
    in_fence = False
    for number, line in enumerate(lines, start=1):
        if FENCE_RE.match(line):
            in_fence = not in_fence
            continue
        if not in_fence:
            yield number, line


def heading_anchors(lines):
    anchors = set()
    counts = {}
    for _, line in prose_lines(lines):
        match = HEADING_RE.match(line)
        if not match:
            continue
        slug = github_slug(match.group(2))
        index = counts.get(slug, 0)
        counts[slug] = index + 1
        anchors.add(slug if index == 0 else f"{slug}-{index}")
    return anchors


def markdown_files(root):
    for path in sorted(root.rglob("*.md")):
        relative = path.relative_to(root)
        if any(part in SKIP_DIRS or part.startswith(".") for part in relative.parts[:-1]):
            continue
        yield path


def check_fences(rel, lines, errors):
    open_line = None
    for number, line in enumerate(lines, start=1):
        if FENCE_RE.match(line):
            open_line = None if open_line else number
    if open_line is not None:
        errors.append(f"{rel}:{open_line}: [fence] unclosed fenced code block")


def check_links(root, path, lines, anchor_cache, errors):
    rel = path.relative_to(root).as_posix()
    for number, line in prose_lines(lines):
        for match in LINK_RE.finditer(line):
            target = match.group(1)
            if EXTERNAL_RE.match(target):
                continue
            file_part, _, anchor = target.partition("#")
            if file_part:
                resolved = (path.parent / file_part).resolve()
                try:
                    resolved.relative_to(root.resolve())
                except ValueError:
                    errors.append(f"{rel}:{number}: [link] target escapes repository: {target}")
                    continue
                if not resolved.exists():
                    errors.append(f"{rel}:{number}: [link] missing target: {target}")
                    continue
                target_path = resolved
            else:
                target_path = path
            if anchor and target_path.suffix.lower() == ".md":
                key = target_path.as_posix()
                if key not in anchor_cache:
                    anchor_cache[key] = heading_anchors(target_path.read_text(encoding="utf-8").split("\n"))
                if anchor not in anchor_cache[key]:
                    errors.append(f"{rel}:{number}: [anchor] no heading '#{anchor}' in {target_path.relative_to(root).as_posix()}")


def check_required_headings(root, config, texts, errors):
    for rel, headings in config.get("required_headings", {}).items():
        if rel not in texts:
            errors.append(f"{rel}: [heading] file missing, cannot verify required headings")
            continue
        present = {line.strip() for _, line in prose_lines(texts[rel].split("\n"))}
        for heading in headings:
            if heading not in present:
                errors.append(f"{rel}: [heading] required heading not found: '{heading}'")


def check_invariants(config, texts, errors):
    for invariant in config.get("consistency_invariants", []):
        for rel, pattern in invariant["patterns"].items():
            if rel not in texts:
                errors.append(f"{rel}: [invariant:{invariant['id']}] file missing")
            elif not re.search(pattern, texts[rel]):
                errors.append(f"{rel}: [invariant:{invariant['id']}] expected pattern not found: /{pattern}/")


def check_forbidden(config, texts, errors):
    for rule in config.get("forbidden_patterns", []):
        for rel in rule["files"]:
            if rel not in texts:
                continue
            for number, line in prose_lines(texts[rel].split("\n")):
                if re.search(rule["pattern"], line):
                    errors.append(f"{rel}:{number}: [forbidden:{rule['id']}] obsolete instruction present")


def check_required_files(root, config, errors):
    for rel in config.get("required_files", []):
        if not (root / rel).is_file():
            errors.append(f"{rel}: [required] file missing")


def check_root_markdown(root, config, errors):
    allowed = set(config.get("allowed_root_markdown", []))
    if not allowed:
        return
    present = {p.name for p in root.glob("*.md")}
    for name in sorted(present - allowed):
        errors.append(f"{name}: [root] unexpected root document; only {sorted(allowed)} are permitted")
    for name in sorted(allowed - present):
        errors.append(f"{name}: [root] permitted root document missing")


def validate(root, config):
    """Return a list of human-readable error strings (empty means pass)."""
    root = Path(root)
    errors = []
    check_required_files(root, config, errors)
    check_root_markdown(root, config, errors)

    texts = {}
    anchor_cache = {}
    for path in markdown_files(root):
        rel = path.relative_to(root).as_posix()
        text = path.read_text(encoding="utf-8")
        texts[rel] = text
        lines = text.split("\n")
        check_fences(rel, lines, errors)
        check_links(root, path, lines, anchor_cache, errors)

    check_required_headings(root, config, texts, errors)
    check_invariants(config, texts, errors)
    check_forbidden(config, texts, errors)
    return errors


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", default=".", help="repository root")
    parser.add_argument("--config", default=".github/doc-validation.json",
                        help="validation configuration, relative to --root")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    config_path = (root / args.config).resolve()
    try:
        config = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"FAIL: cannot load configuration {args.config}: {exc}")
        return 1

    errors = validate(root, config)
    checked = sum(1 for _ in markdown_files(root))
    if errors:
        for error in errors:
            print(error)
        print(f"FAIL: {len(errors)} documentation check(s) failed across {checked} Markdown file(s).")
        return 1
    print(f"PASS: documentation validation succeeded for {checked} Markdown file(s).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
