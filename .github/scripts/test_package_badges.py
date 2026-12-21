# ruff: noqa: PT009, PT027

import base64
import json
import os
import unittest
from unittest.mock import patch

import package_badges as badges
import release_changes
import synchronized_release as release
from test_synchronized_release import SOURCE, synced_receipt


class PackageBadgesTests(unittest.TestCase):
    def setUp(self) -> None:
        token = patch.dict(os.environ, {"RELEASE_APP_TOKEN": "test-token"})
        token.start()
        self.addCleanup(token.stop)

    def test_badge_inputs_trigger_validation_without_changing_release_eligibility(self) -> None:
        paths = {
            ".github/scripts/package_badges.py",
            ".github/scripts/test_package_badges.py",
            ".github/workflows/package-badges.yml",
        }
        for path in paths:
            with self.subTest(path=path):
                self.assertTrue(release_changes.needs_sdk_checks([path]))
                self.assertFalse(release_changes.python_release_eligible([path]))
                self.assertFalse(release_changes.typescript_release_eligible([path]))
                self.assertFalse(release_changes.dotnet_release_eligible([path]))

    def test_latest_completed_skips_an_unreleased_receipt(self) -> None:
        completed = synced_receipt("0.1.9")
        pending = synced_receipt("0.1.10", "b" * 40)
        metadata = release.github_release_metadata(completed)
        with (
            patch.object(release, "records", return_value=[completed, pending]),
            patch.object(
                badges.python_release, "https_json", side_effect=[None, json.dumps(metadata)]
            ),
        ):
            self.assertEqual(badges.latest_completed_receipt(badges.REPOSITORY), completed)

    def test_verified_and_failed_packages_have_distinct_badges(self) -> None:
        receipt = synced_receipt("0.1.9")
        with patch.object(release, "remote_package", side_effect=[True, False]) as remote:
            values, failed = badges.snapshots(receipt, "2026-12-21T20:00:00+00:00")
        self.assertTrue(failed)
        self.assertEqual(remote.call_count, 2)
        self.assertEqual(values["typescript"]["message"], "v0.1.9")
        self.assertEqual(values["dotnet"]["message"], "verification failed")
        self.assertTrue(values["dotnet"]["isError"])
        self.assertEqual(
            values["metadata"]["packages"], {"typescript": "verified", "dotnet": "failed"}
        )

    def test_registry_exception_writes_error_not_a_version(self) -> None:
        with patch.object(
            release, "remote_package", side_effect=[release.ReleaseError("unavailable"), True]
        ):
            values, failed = badges.snapshots(synced_receipt(), "2026-12-21T20:00:00+00:00")
        self.assertTrue(failed)
        self.assertEqual(values["typescript"]["message"], "verification failed")
        self.assertNotIn("0.1.1", json.dumps(values["typescript"]))
        self.assertEqual(values["dotnet"]["message"], "v0.1.1")

    def test_main_verifies_and_publishes_both_packages(self) -> None:
        receipt = synced_receipt("0.1.9")
        with (
            patch.dict(os.environ, {"GITHUB_REPOSITORY": badges.REPOSITORY, "GITHUB_SHA": SOURCE}),
            patch.object(badges, "latest_completed_receipt", return_value=receipt),
            patch.object(release, "remote_package", return_value=True) as remote,
            patch.object(badges, "publish") as publish,
        ):
            badges.main()
        self.assertEqual(remote.call_count, 2)
        published = publish.call_args.args[2]
        self.assertEqual(published["typescript"]["message"], "v0.1.9")
        self.assertEqual(published["dotnet"]["message"], "v0.1.9")

    def test_main_reports_failure_after_publishing_error_badge(self) -> None:
        with (
            patch.dict(os.environ, {"GITHUB_REPOSITORY": badges.REPOSITORY, "GITHUB_SHA": SOURCE}),
            patch.object(badges, "latest_completed_receipt", return_value=synced_receipt()),
            patch.object(release, "remote_package", side_effect=[False, True]),
            patch.object(badges, "publish") as publish,
            self.assertRaises(release.ReleaseError),
        ):
            badges.main()
        self.assertTrue(publish.call_args.args[2]["typescript"]["isError"])

    def test_end_to_end_produces_verified_badges_on_snapshot_branch(self) -> None:
        receipt = synced_receipt("0.1.9")
        metadata = release.github_release_metadata(receipt)
        commit = {"data": {"createCommitOnBranch": {"commit": {"oid": "c" * 40}}}}
        with (
            patch.dict(os.environ, {"GITHUB_REPOSITORY": badges.REPOSITORY, "GITHUB_SHA": SOURCE}),
            patch.object(release, "records", return_value=[receipt]),
            patch.object(
                badges.python_release,
                "https_json",
                side_effect=[json.dumps(metadata), json.dumps({"object": {"sha": SOURCE}})],
            ),
            patch.object(release, "remote_package", return_value=True),
            patch.object(release, "github_tag_write", return_value=commit) as write,
        ):
            badges.main()
        payload = write.call_args.args[1]["variables"]["input"]
        decoded = {
            entry["path"]: json.loads(base64.b64decode(entry["contents"]))
            for entry in payload["fileChanges"]["additions"]
        }
        self.assertEqual(payload["branch"]["branchName"], badges.BRANCH)
        self.assertEqual(decoded["badges/typescript.json"]["message"], "v0.1.9")
        self.assertEqual(decoded["badges/dotnet.json"]["message"], "v0.1.9")
        self.assertEqual(decoded["badges/metadata.json"]["release"], "synchronized-v0.1.9")

    def test_publish_uses_separate_branch_atomic_commit_and_expected_head(self) -> None:
        values = {"typescript": {"message": "v0.1.9"}, "dotnet": {"message": "v0.1.9"}}
        response = {"data": {"createCommitOnBranch": {"commit": {"oid": "c" * 40}}}}
        with (
            patch.object(
                badges.python_release,
                "https_json",
                return_value=json.dumps({"object": {"sha": SOURCE}}),
            ),
            patch.object(release, "github_tag_write", return_value=response) as write,
        ):
            badges.publish(badges.REPOSITORY, SOURCE, values)
        payload = write.call_args.args[1]["variables"]["input"]
        self.assertEqual(payload["branch"]["branchName"], badges.BRANCH)
        self.assertEqual(payload["expectedHeadOid"], SOURCE)
        additions = payload["fileChanges"]["additions"]
        self.assertEqual(
            {item["path"] for item in additions}, {"badges/typescript.json", "badges/dotnet.json"}
        )
        self.assertEqual(
            json.loads(base64.b64decode(additions[0]["contents"])), values["typescript"]
        )

    def test_publish_rejects_graphql_error_and_wrong_repository(self) -> None:
        with self.assertRaises(release.ReleaseError):
            badges.publish("other/repo", SOURCE, {})
        with (
            patch.object(
                badges.python_release,
                "https_json",
                return_value=json.dumps({"object": {"sha": SOURCE}}),
            ),
            patch.object(
                release, "github_tag_write", return_value={"errors": [{"message": "denied"}]}
            ),
            self.assertRaises(release.ReleaseError),
        ):
            badges.publish(badges.REPOSITORY, SOURCE, {})

    def test_create_branch_uses_fixed_ref_before_snapshot_commit(self) -> None:
        response = {"data": {"createCommitOnBranch": {"commit": {"oid": "c" * 40}}}}
        with (
            patch.object(badges.python_release, "https_json", return_value=None),
            patch.object(release, "github_tag_write", side_effect=[{}, response]) as write,
        ):
            badges.publish(badges.REPOSITORY, SOURCE, {})
        self.assertEqual(
            write.call_args_list[0].args[1],
            {"ref": f"refs/heads/{badges.BRANCH}", "sha": SOURCE},
        )


if __name__ == "__main__":
    unittest.main()
