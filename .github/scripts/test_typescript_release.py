# Standard-library unittest keeps TypeScript CI independent of Python dependencies.
# ruff: noqa: PT009, PT027
import base64
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import typescript_release as release

SOURCE = "a" * 40
OTHER = "b" * 40


def receipt(content: bytes = b"package") -> dict:
    return {
        "schema": 1,
        "project": "native-dlm",
        "version": "0.1.1",
        "source": SOURCE,
        "artifact_run": 123,
        "artifact": f"typescript-release-{SOURCE}-1",
        "filename": "native-dlm-0.1.1.tgz",
        "sha256": hashlib.sha256(content).hexdigest(),
        "integrity": "sha512-" + base64.b64encode(hashlib.sha512(content).digest()).decode(),
    }


class ReleaseTests(unittest.TestCase):
    def test_artifact_integrity_and_exact_contents(self) -> None:
        item = receipt()
        with tempfile.TemporaryDirectory() as root:
            directory = Path(root)
            (directory / item["filename"]).write_bytes(b"package")
            (directory / "release.json").write_text(json.dumps(item))
            release.verify_local(directory, item)
            (directory / item["filename"]).write_bytes(b"different")
            with self.assertRaises(release.ReleaseError):
                release.verify_local(directory, item)

    def test_reserve_tag_and_retry_verify_use_recorded_artifact(self) -> None:
        item = receipt()
        run = {"head_sha": SOURCE}
        with tempfile.TemporaryDirectory() as root:
            directory = Path(root)
            (directory / item["filename"]).write_bytes(b"package")
            (directory / "release.json").write_text(json.dumps(item))
            with (
                patch.object(release, "context", return_value=("owner/repo", run)),
                patch.object(release, "plan", return_value={"version": "0.1.1", "source": SOURCE}),
                patch.object(release, "github", side_effect=[{"sha": "tag-object"}, {}]) as api,
                patch.dict("os.environ", {"GITHUB_RUN_ID": "123"}),
                patch("sys.argv", ["typescript_release.py", "reserve", root]),
            ):
                release.main()
            self.assertEqual(api.call_args_list[0].args[1]["object"], SOURCE)
            self.assertEqual(api.call_args_list[1].args[1]["ref"], "refs/tags/typescript-v0.1.1")
            with (
                patch.object(release, "context", return_value=("owner/repo", run)),
                patch.object(release, "records", return_value=[item]),
                patch.object(release, "remote", return_value=True),
                patch.object(release, "output") as output,
                patch("sys.argv", ["typescript_release.py", "verify", root]),
            ):
                release.main()
            output.assert_called_once_with({"published": "true", "filename": item["filename"]})

    def test_mismatched_artifact_source_is_rejected(self) -> None:
        item = receipt()
        item["artifact"] = f"typescript-release-{OTHER}-1"
        with self.assertRaises(release.ReleaseError):
            release.validate_receipt(item)

    def test_conflicting_npm_integrity_is_rejected(self) -> None:
        item = receipt()
        with (
            patch.object(
                release,
                "request",
                return_value={
                    "name": "native-dlm",
                    "version": "0.1.1",
                    "dist": {"integrity": "wrong"},
                },
            ),
            self.assertRaises(release.ReleaseError),
        ):
            release.remote(item)

    def test_matching_npm_integrity_is_idempotent(self) -> None:
        item = receipt()
        with patch.object(
            release,
            "request",
            return_value={
                "name": "native-dlm",
                "version": "0.1.1",
                "dist": {"integrity": item["integrity"]},
            },
        ):
            self.assertTrue(release.remote(item))
        with patch.object(release, "request", return_value=None):
            self.assertFalse(release.remote(item))

    def test_existing_source_reuses_immutable_artifact(self) -> None:
        item = receipt()
        with patch.object(release, "records", return_value=[item]):
            self.assertEqual(release.plan("owner/repo", {"head_sha": SOURCE}), item)

    def test_unknown_existing_package_is_rejected(self) -> None:
        run = {"head_sha": SOURCE, "workflow_id": 1, "run_number": 1}
        with (
            patch.object(release, "records", return_value=[]),
            patch.object(release, "github", return_value={"workflow_runs": []}),
            patch.object(release, "request", return_value={"versions": {"0.1.0": {}}}),
            self.assertRaises(release.ReleaseError),
        ):
            release.plan("owner/repo", run)

    def test_prior_successful_run_must_be_released(self) -> None:
        run = {"head_sha": SOURCE, "workflow_id": 1, "run_number": 2}
        prior = {"head_sha": OTHER, "run_number": 1, "status": "completed", "conclusion": "success"}
        with (
            patch.object(release, "records", return_value=[]),
            patch.object(release, "github", return_value={"workflow_runs": [prior]}),
            self.assertRaises(release.ReleaseError),
        ):
            release.plan("owner/repo", run)

    def test_release_can_be_replanned_after_earlier_release_completes(self) -> None:
        run = {"head_sha": SOURCE, "workflow_id": 1, "run_number": 2}
        prior = {"head_sha": OTHER, "run_number": 1, "status": "in_progress"}
        ledger_item = receipt()
        ledger_item["source"] = OTHER

        def github(path: str) -> dict:
            return {"workflow_runs": [prior]} if "/runs?" in path else {"status": "ahead"}

        with (
            patch.object(release, "records", return_value=[]),
            patch.object(release, "github", side_effect=github),
            self.assertRaisesRegex(release.ReleaseError, "CI has not completed"),
        ):
            release.plan("owner/repo", run)
        prior.update(status="completed", conclusion="success")
        with (
            patch.object(release, "records", return_value=[ledger_item]),
            patch.object(release, "github", side_effect=github),
            patch.object(release, "remote", return_value=True),
            patch.object(release, "request", return_value=None),
        ):
            self.assertEqual(release.plan("owner/repo", run)["version"], "0.1.2")

    def test_bootstrap_release_needs_verified_integrity(self) -> None:
        run = {"head_sha": SOURCE, "workflow_id": 1, "run_number": 1}
        integrity = receipt()["integrity"]
        metadata = {"versions": {"0.1.0": {"dist": {"integrity": integrity}}}}

        def github(path: str) -> dict:
            return {"workflow_runs": []} if "/runs?" in path else {"status": "ahead"}

        with (
            patch.object(release, "records", return_value=[]),
            patch.object(release, "github", side_effect=github),
            patch.object(release, "request", return_value=metadata),
            patch.dict("os.environ", {"NPM_BASELINE_INTEGRITY": integrity}),
        ):
            self.assertEqual(release.plan("owner/repo", run)["version"], "0.1.1")

    def test_first_release_uses_tested_source(self) -> None:
        run = {"head_sha": SOURCE, "workflow_id": 1, "run_number": 1}

        def github(path: str) -> dict:
            return {"workflow_runs": []} if "/runs?" in path else {"status": "ahead"}

        with (
            patch.object(release, "records", return_value=[]),
            patch.object(release, "github", side_effect=github),
            patch.object(release, "request", return_value=None),
        ):
            self.assertEqual(
                release.plan("owner/repo", run), {"version": "0.1.1", "source": SOURCE}
            )

    def test_only_annotated_release_tags_are_accepted(self) -> None:
        with (
            patch.object(release, "github", return_value=[{"object": {"type": "commit"}}]),
            self.assertRaises(release.ReleaseError),
        ):
            release.records("owner/repo")

    def test_only_successful_ci_for_the_exact_attempt_is_accepted(self) -> None:
        run = {
            "id": 13,
            "head_sha": SOURCE,
            "workflow_id": 25,
            "run_attempt": 2,
            "event": "push",
            "conclusion": "success",
            "head_branch": "main",
            "head_repository": {"full_name": "owner/repo"},
        }
        live = run | {"path": ".github/workflows/typescript-ci.yml"}
        check = {
            "name": "TypeScript checks",
            "head_sha": SOURCE,
            "run_id": 13,
            "run_attempt": 2,
            "status": "completed",
            "conclusion": "success",
            "steps": [{"name": "TypeScript release eligible", "conclusion": "success"}],
        }
        with tempfile.TemporaryDirectory() as root:
            event = Path(root) / "event.json"
            event.write_text(json.dumps({"workflow_run": run}))
            with (
                patch.dict(
                    "os.environ",
                    {"GITHUB_REPOSITORY": "owner/repo", "GITHUB_EVENT_PATH": str(event)},
                ),
                patch.object(
                    release, "github", side_effect=[live, {"total_count": 1, "jobs": [check]}]
                ),
            ):
                self.assertEqual(release.context(), ("owner/repo", run))
            check["run_attempt"] = 1
            with (
                patch.dict(
                    "os.environ",
                    {"GITHUB_REPOSITORY": "owner/repo", "GITHUB_EVENT_PATH": str(event)},
                ),
                patch.object(
                    release, "github", side_effect=[live, {"total_count": 1, "jobs": [check]}]
                ),
                self.assertRaises(release.ReleaseError),
            ):
                release.context()

    def test_typescript_ci_uses_shared_release_eligibility_without_path_filters(self) -> None:
        workflow = (Path(__file__).parent.parent / "workflows" / "typescript-ci.yml").read_text()
        self.assertIn("typescript_changes.py", workflow)
        self.assertIn("needs.changes.outputs.release == 'true'", workflow)
        self.assertNotIn("paths:", workflow)
        self.assertNotIn("typescript-publish.yml", workflow)


if __name__ == "__main__":
    unittest.main()
