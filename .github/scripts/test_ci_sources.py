# ruff: noqa: PT009, PT027

import subprocess
import unittest
from unittest.mock import patch

import ci_sources

SOURCE = "a" * 40
SECOND = "b" * 40
BEFORE = "c" * 40


class SourcesTests(unittest.TestCase):
    def test_local_history_is_bounded_and_follows_only_first_parents(self) -> None:
        with patch.object(
            ci_sources, "git_output", return_value=f"{SECOND}\n{SOURCE}\n{BEFORE}\n"
        ) as git:
            self.assertEqual(ci_sources.main_history(BEFORE), [SOURCE, SECOND])
            git.assert_called_once_with("rev-list", "--first-parent", "--max-count=1001", "HEAD")
            for value in (f"{SOURCE}\n{SECOND}", f"{BEFORE}\n{BEFORE}", f"bad\n{BEFORE}"):
                git.return_value = value
                with self.assertRaises(ValueError):
                    ci_sources.main_history(BEFORE)
        with patch.object(ci_sources, "git_output") as git, self.assertRaises(ValueError):
            ci_sources.main_history("--all")
        git.assert_not_called()

    def test_multi_commit_push_checks_each_main_commit_in_order(self) -> None:
        result = subprocess.CompletedProcess[str]([], 0, f"{SOURCE}\n{SECOND}\n", "")
        with patch.object(ci_sources.subprocess, "run", return_value=result) as git:
            self.assertEqual(
                ci_sources.sources("push", {"before": BEFORE, "after": SECOND}, SECOND),
                [SOURCE, SECOND],
            )
        self.assertEqual(
            git.call_args.args[0][-4:],
            ["rev-list", "--first-parent", "--reverse", f"{BEFORE}..{SECOND}"],
        )

    def test_pull_request_keeps_the_merge_source_and_does_not_enumerate_history(self) -> None:
        with patch.object(ci_sources.subprocess, "run") as git:
            self.assertEqual(ci_sources.sources("pull_request", {}, SOURCE), [SOURCE])
        git.assert_not_called()

    def test_invalid_missing_truncated_or_oversized_sources_fail(self) -> None:
        for output in ("", SOURCE + "\n", (SECOND + "\n") * 81, "invalid\n" + SECOND + "\n"):
            result = subprocess.CompletedProcess[str]([], 0, output, "")
            with (
                self.subTest(output=output[:50]),
                patch.object(ci_sources.subprocess, "run", return_value=result),
                self.assertRaises(ValueError),
            ):
                ci_sources.sources("push", {"before": BEFORE, "after": SECOND}, SECOND)
        with patch.object(ci_sources.subprocess, "run") as git, self.assertRaises(ValueError):
            ci_sources.sources("push", {"before": "--all", "after": SECOND}, SECOND)
        git.assert_not_called()


if __name__ == "__main__":
    unittest.main()
