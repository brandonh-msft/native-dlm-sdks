"""List every first-parent main commit in a push for independent SDK checks."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path


def sources(event_name: str, event: dict[str, object], default: str) -> list[str]:
    if event_name != "push":
        return [default]
    before, after = event.get("before"), event.get("after")
    if not all(
        isinstance(value, str) and re.fullmatch(r"[a-f0-9]{40}", value) for value in (before, after)
    ):
        raise ValueError("Push sources require full commit SHAs.")
    revision = str(after) if before == "0" * 40 else f"{before}..{after}"
    git = shutil.which("git")
    if git is None:
        raise RuntimeError("Git is required to enumerate push sources.")
    result = subprocess.run(  # noqa: S603 - fixed Git command with validated hexadecimal SHAs.
        [git, "rev-list", "--first-parent", "--reverse", revision],
        check=True,
        capture_output=True,
        text=True,
    )
    commits = result.stdout.splitlines()
    if (
        not commits
        or len(commits) > 80
        or commits[-1] != after
        or any(not re.fullmatch(r"[a-f0-9]{40}", commit) for commit in commits)
    ):
        raise ValueError("Push must contain 1-80 first-parent commits; do not skip missing CI.")
    return commits


def main() -> None:
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))
    commits = sources(os.environ["GITHUB_EVENT_NAME"], event, os.environ["GITHUB_SHA"])
    with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as output:
        output.write(f"sources={json.dumps(commits)}\n")


if __name__ == "__main__":
    main()
