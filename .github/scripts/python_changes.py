"""Classify the complete NUL-delimited Git diff without workflow path-filter limits."""

import os
import sys
from collections.abc import Iterable
from pathlib import Path

import release_changes


def affects_python(paths: Iterable[str]) -> bool:
    return release_changes.needs_sdk_checks(paths)


def release_eligible(paths: Iterable[str]) -> bool:
    return release_changes.python_release_eligible(paths)


def main() -> None:
    paths = sys.stdin.buffer.read().decode("utf-8", errors="surrogateescape").split("\0")
    required = str(affects_python(paths)).lower()
    eligible = str(release_eligible(paths)).lower()
    with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as output:
        output.write(f"python={required}\nrelease={eligible}\n")
    print(f"Python checks required: {required}; release eligible: {eligible}")


if __name__ == "__main__":
    main()
