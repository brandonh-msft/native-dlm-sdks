# ruff: noqa: PT009

import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import dotnet_changes
import release_changes


class DotnetChangesTests(unittest.TestCase):
    def test_merge_queue_uses_its_base_and_head_for_change_detection(self) -> None:
        workflow = (Path(__file__).parent.parent / "workflows" / "dotnet-ci.yml").read_text(
            encoding="utf-8"
        )
        self.assertIn("  merge_group:\n    types: [checks_requested]", workflow)
        self.assertIn("github.event.merge_group.base_sha", workflow)
        self.assertIn("github.event.merge_group.head_sha", workflow)
        self.assertIn('git diff --name-only --no-renames -z "$BASE_SHA" "$HEAD_SHA"', workflow)
        self.assertTrue(
            release_changes.dotnet_release_eligible(["dotnet/src/NativeDlm/Decider.cs"])
        )
        self.assertFalse(release_changes.dotnet_release_eligible(["README.md"]))

    def test_only_dotnet_or_shared_release_inputs_run_dotnet_checks(self) -> None:
        for path in [
            "dotnet/src/NativeDlm/Decider.cs",
            "dotnet/Directory.Packages.props",
            *release_changes.DOTNET_RELEASE_INPUTS,
            *release_changes.SYNCHRONIZATION_INPUTS,
            "LICENSE",
        ]:
            with self.subTest(path=path):
                self.assertTrue(release_changes.dotnet_release_eligible([path]))
                self.assertTrue(release_changes.needs_sdk_checks([path]))
        for path in ["python/src/native_dlm/client.py", "typescript/src/client.ts", "README.md"]:
            with self.subTest(path=path):
                self.assertFalse(release_changes.dotnet_release_eligible([path]))

    def test_classifier_emits_path_filtered_flags(self) -> None:
        with tempfile.TemporaryDirectory() as root:
            output = Path(root) / "output"
            with (
                patch.dict(os.environ, {"GITHUB_OUTPUT": str(output)}),
                io.TextIOWrapper(io.BytesIO(b"dotnet/src/NativeDlm/Decider.cs\0")) as stdin,
                patch("sys.stdin", stdin),
            ):
                dotnet_changes.main()
            self.assertEqual(output.read_text(), "checks=true\nrelease=true\n")
