# ruff: noqa: PT009

import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import typescript_changes as changes


class TypeScriptChangesTests(unittest.TestCase):
    def test_merge_queue_uses_merge_group_base_and_head(self) -> None:
        workflow = (Path(__file__).parent.parent / "workflows" / "typescript-ci.yml").read_text(
            encoding="utf-8"
        )
        self.assertIn("  merge_group:\n    types: [checks_requested]", workflow)
        self.assertIn("github.event.merge_group.base_sha", workflow)
        self.assertIn("github.event.merge_group.head_sha", workflow)

    def test_coverage_runs_for_every_supported_node_version(self) -> None:
        workflow = (Path(__file__).parent.parent / "workflows" / "typescript-ci.yml").read_text(
            encoding="utf-8"
        )
        self.assertIn(
            "      - run: pnpm --dir typescript coverage\n"
            "      - run: pnpm --dir typescript build\n",
            workflow,
        )
        self.assertRegex(
            workflow,
            r"(?m)^      - uses: actions/upload-artifact@[^\n]+\n        with:\n",
        )

    def test_typescript_distribution_changes_are_release_eligible(self) -> None:
        self.assertTrue(changes.affects_typescript(["typescript/src/client.ts"]))
        self.assertTrue(changes.needs_checks(["typescript/src/client.ts"]))

    def test_historical_typescript_inputs_remain_release_eligible(self) -> None:
        for path in [
            ".github/workflows/typescript-ci.yml",
            ".github/workflows/typescript-publish.yml",
            ".github/scripts/typescript_release.py",
            ".github/scripts/typescript_any_helper.py",
            ".github/scripts/test_typescript_release.py",
            ".github/scripts/test_typescript_other.py",
            "typescript/package.json",
        ]:
            with self.subTest(path=path):
                self.assertTrue(changes.affects_typescript([path]))
                self.assertTrue(changes.needs_checks([path]))

    def test_python_and_sync_inputs_run_typescript_matrix_without_eligibility(self) -> None:
        for path in [
            "python/src/native_dlm/client.py",
            "dotnet/src/NativeDlm/Decider.cs",
            ".github/workflows/dotnet-ci.yml",
            "LICENSE",
            ".github/scripts/python_release.py",
            ".github/scripts/release_changes.py",
            ".github/scripts/typescript_changes.py",
            ".github/scripts/test_typescript_changes.py",
            ".github/workflows/synchronized-publish.yml",
        ]:
            with self.subTest(path=path):
                self.assertTrue(changes.needs_checks([path]))
                self.assertFalse(changes.affects_typescript([path]))
        self.assertFalse(changes.needs_checks(["README.md", "docs/context/testing.md"]))

    def test_classifier_emits_checks_and_release_flags(self) -> None:
        with tempfile.TemporaryDirectory() as root:
            output = Path(root) / "output"
            with (
                patch.dict(os.environ, {"GITHUB_OUTPUT": str(output)}),
                io.TextIOWrapper(io.BytesIO(b"typescript/src/client.ts\0")) as stdin,
                patch("sys.stdin", stdin),
            ):
                changes.main()
            self.assertEqual(output.read_text(), "checks=true\nrelease=true\n")
