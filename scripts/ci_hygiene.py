#!/usr/bin/env python3
"""Repository hygiene checks for CI.

Checks:
- UTF-8 decodable text files
- LF line endings only (no CRLF/CR)
- No UTF-8 BOM
- No trailing whitespace
- No merge conflict markers
- No obvious secret/private-key patterns
- No tracked local-only files (.env, credential JSON, pickle files)

Reports file paths, line numbers, and rule names only (never secret values).
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

SKIP_DIRS = {
    ".git",
    "node_modules",
    ".next",
    "dist",
    "build",
    "out",
    "__pycache__",
    ".venv",
    "venv",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".tox",
    "htmlcov",
}

TEXT_EXTENSIONS = {
    ".py",
    ".md",
    ".txt",
    ".yml",
    ".yaml",
    ".toml",
    ".json",
    ".ini",
    ".cfg",
    ".sql",
    ".sh",
    ".ps1",
    ".example",
    ".gitignore",
    ".gitattributes",
    ".editorconfig",
    ".dockerignore",
}

TEXT_NAMES = {
    "Dockerfile",
    "LICENSE",
    "Makefile",
}

FORBIDDEN_TRACKED_NAMES = {
    ".env",
    "gmail_credentials.json",
    "gmail_token.json",
    "gmail_token.pickle",
    "production/k8s/secrets.yaml",
}

SECRET_REGEXES = [
    ("OpenRouter/OpenAI-style API key", re.compile(r"\bsk-(?:or-v1-|proj-)?[A-Za-z0-9_-]{24,}\b")),
    ("GitHub token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,})\b")),
    ("Slack token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b")),
    ("AWS access key id", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("Google API key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    (
        "Private key block",
        re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |ENCRYPTED )?PRIVATE KEY-----"),
    ),
]

PLACEHOLDER_MARKERS = (
    "your-",
    "your_",
    "replace-",
    "replace_",
    "change-me",
    "change_me",
    "placeholder",
    "example",
    "dummy",
    "test-",
    "xxxx",
)


def is_text_file(path: Path) -> bool:
    name = path.name
    if name in TEXT_NAMES or name.startswith("Dockerfile"):
        return True
    if name.startswith(".env"):
        return True
    return path.suffix.lower() in TEXT_EXTENSIONS


def iter_files(root: Path) -> list[Path]:
    files: list[Path] = []
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        # Local environment files are ignored by git and never belong in CI.
        if path.name == ".env" or (
            path.name.startswith(".env.") and path.name != ".env.example"
        ):
            continue
        files.append(path)
    return files


def has_conflict_marker(line: str) -> bool:
    if line == "<<<<<<< HEAD" or line == "=======":
        return True
    if line.startswith("<<<<<<< ") and len(line) > 8:
        return True
    if line.startswith(">>>>>>> ") and len(line) > 8:
        return True
    return False


def line_is_placeholder(line: str) -> bool:
    lower = line.lower()
    return any(marker in lower for marker in PLACEHOLDER_MARKERS)


def scan_secret_patterns(text: str, path: Path) -> list[str]:
    issues: list[str] = []
    # Skip this script itself (it contains the detection regexes).
    if path.resolve() == Path(__file__).resolve():
        return issues
    # Lockfiles are not part of this repository.
    for i, line in enumerate(text.split("\n"), start=1):
        if not line.strip() or line_is_placeholder(line):
            continue
        for label, regex in SECRET_REGEXES:
            if regex.search(line):
                issues.append(f"{path.relative_to(ROOT)}:{i}: possible secret ({label})")
                break
    return issues


def tracked_forbidden_files() -> list[str]:
    """Return tracked paths that must never be committed."""
    try:
        result = subprocess.run(
            ["git", "ls-files", "-z"],
            cwd=ROOT,
            capture_output=True,
            check=True,
        )
    except (OSError, subprocess.CalledProcessError):
        return []
    tracked = [p for p in result.stdout.decode("utf-8", errors="replace").split("\0") if p]
    bad: list[str] = []
    for path in tracked:
        name = Path(path).name
        if path in FORBIDDEN_TRACKED_NAMES or path.startswith(".env.") and path != ".env.example":
            bad.append(f"{path}: local secret/environment file must not be tracked")
        elif name.endswith(".pickle") or name.endswith(".pem") or name.endswith(".key"):
            bad.append(f"{path}: credential/secret artifact must not be tracked")
    return bad


def main() -> int:
    issues: list[str] = []
    checked = 0

    for path in iter_files(ROOT):
        if not is_text_file(path):
            continue
        rel = path.relative_to(ROOT)
        data = path.read_bytes()
        if not data:
            continue
        if b"\x00" in data[:4096]:
            continue

        checked += 1

        if data.startswith(b"\xef\xbb\xbf"):
            issues.append(f"{rel}: contains UTF-8 BOM")

        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            issues.append(f"{rel}: not valid UTF-8")
            continue

        if "\r" in text:
            issues.append(f"{rel}: contains CRLF/CR line endings")

        if text and not text.endswith("\n"):
            issues.append(f"{rel}: missing final newline")

        for i, line in enumerate(text.split("\n"), start=1):
            if line != line.rstrip(" \t"):
                issues.append(f"{rel}:{i}: trailing whitespace")
            if has_conflict_marker(line):
                issues.append(f"{rel}:{i}: merge conflict marker")

        issues.extend(scan_secret_patterns(text, path))

    issues.extend(tracked_forbidden_files())

    if issues:
        print(
            f"Hygiene check failed ({len(issues)} issue(s), {checked} text file(s) checked):"
        )
        for issue in issues[:200]:
            print(f"- {issue}")
        if len(issues) > 200:
            print(f"- ... and {len(issues) - 200} more")
        return 1

    print(f"Hygiene check passed ({checked} text file(s) checked).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
