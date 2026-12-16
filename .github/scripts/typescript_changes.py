"""Classify SDK source changes separately from synchronized-release test inputs."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable

import release_changes


def affects_typescript(paths: Iterable[str]) -> bool:
    return release_changes.typescript_release_eligible(paths)


def needs_checks(paths: Iterable[str]) -> bool:
    return release_changes.needs_sdk_checks(paths)


def main() -> None:
    paths = sys.stdin.buffer.read().decode("utf-8", errors="surrogateescape").split("\0")
    values = {
        "checks": str(needs_checks(paths)).lower(),
        "release": str(affects_typescript(paths)).lower(),
    }
    with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as output:
        output.writelines(f"{key}={value}\n" for key, value in values.items())
    print(f"TypeScript checks required: {values['checks']}; release eligible: {values['release']}")


if __name__ == "__main__":
    main()
