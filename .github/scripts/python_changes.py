"""Classify the complete NUL-delimited Git diff without workflow path-filter limits."""

import os
import sys
from collections.abc import Iterable
from pathlib import Path

PYTHON_INPUTS = {
    ".editorconfig",
    ".gitignore",
    "LICENSE",
    ".github/workflows/python-ci.yml",
    ".github/workflows/python-publish.yml",
    ".github/scripts/python_changes.py",
    ".github/scripts/python_release.py",
    ".github/scripts/test_python_changes.py",
    ".github/scripts/test_python_release.py",
    ".github/scripts/pyrightconfig.json",
    ".github/scripts/ruff.toml",
}


def affects_python(paths: Iterable[str]) -> bool:
    return any(path.startswith("python/") or path in PYTHON_INPUTS for path in paths)


def main() -> None:
    paths = sys.stdin.buffer.read().decode("utf-8", errors="surrogateescape").split("\0")
    required = str(affects_python(paths)).lower()
    with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as output:
        output.write(f"python={required}\n")
    print(f"Python build inputs changed: {required}")


if __name__ == "__main__":
    main()
