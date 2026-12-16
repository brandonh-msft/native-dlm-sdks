"""Run .NET build checks only for .NET and shared release inputs."""

import os
import sys
from pathlib import Path

import release_changes


def main() -> None:
    paths = sys.stdin.buffer.read().decode("utf-8", errors="surrogateescape").split("\0")
    changed = str(release_changes.dotnet_release_eligible(paths)).lower()
    with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as output:
        output.write(f"checks={changed}\nrelease={changed}\n")


if __name__ == "__main__":
    main()
