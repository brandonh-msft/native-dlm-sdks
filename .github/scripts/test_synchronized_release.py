# ruff: noqa: PT009, PT027

import base64
import hashlib
import json
import os
import re
import tempfile
import unittest
from collections.abc import Callable
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import synchronized_release as release

SOURCE = "a" * 40
OTHER = "b" * 40


def package_record(version: str, source: str) -> dict[str, str]:
    return {"version": version, "source": source}


def eligibility(**values: bool) -> dict[str, bool]:
    return dict.fromkeys(release.PACKAGES, False) | values


def synced_receipt(
    version: str = "0.1.1", source: str = SOURCE, *, legacy: bool = False
) -> dict[str, Any]:
    ts_content = b"npm package"
    receipt: dict[str, Any] = {
        "schema": 2,
        "project": "native-dlm",
        "version": version,
        "source": source,
        "artifact_run": 123,
        "artifact": f"synchronized-release-{source}-123-1",
        "ci_runs": {
            "python": {"id": 100, "attempt": 1},
            "typescript": {"id": 200, "attempt": 1},
            "dotnet": {"id": 300, "attempt": 1},
        },
        "packages": {
            "python": {
                "files": {
                    f"native_dlm-{version}-py3-none-any.whl": hashlib.sha256(b"wheel").hexdigest(),
                    f"native_dlm-{version}.tar.gz": hashlib.sha256(b"sdist").hexdigest(),
                }
            },
            "typescript": {
                "files": {
                    "brandonh-msft-native-dlm-" + version + ".tgz": hashlib.sha256(
                        ts_content
                    ).hexdigest()
                },
                "name": "@brandonh-msft/native-dlm",
                "integrity": "sha512-"
                + base64.b64encode(hashlib.sha512(ts_content).digest()).decode(),
            },
            "dotnet": {
                "name": "NativeDlm",
                "files": {f"NativeDlm.{version}.nupkg": hashlib.sha256(b"nuget").hexdigest()},
            },
        },
    }
    if legacy:
        receipt["schema"] = 1
        del receipt["packages"]["dotnet"]
        del receipt["ci_runs"]["dotnet"]
    return receipt


class SynchronizedReleaseTests(unittest.TestCase):
    def setUp(self) -> None:
        release.records.cache_clear()
        release.release_inventory.cache_clear()
        release.automatic_commits.cache_clear()
        for name, result in (("versions", set()), ("remote", True)):
            mock = patch.object(release.nuget_release, name, return_value=result)
            mock.start()
            self.addCleanup(mock.stop)

    def test_automatic_history_uses_first_parent_order_and_requires_explicit_boundary(self) -> None:
        boundary = "c" * 40
        with (
            patch.dict(
                os.environ,
                {
                    "SYNC_AUTOMATIC_START_SHA": boundary,
                    "GITHUB_REPOSITORY": "owner/repo",
                    "GITHUB_SHA": OTHER,
                },
            ),
            patch.object(
                release.ci_sources,
                "git_output",
                side_effect=[OTHER + "\n", f"{OTHER}\n{SOURCE}\n{boundary}\n"],
            ),
            patch.object(release, "github") as github,
        ):
            self.assertEqual(release.automatic_commits("owner/repo"), [SOURCE, OTHER])
            self.assertEqual(release.automatic_commits("owner/repo"), [SOURCE, OTHER])
            github.assert_not_called()
        release.automatic_commits.cache_clear()
        for value in ("", "main", "abc", "--all"):
            with (
                patch.dict(
                    os.environ,
                    {"SYNC_AUTOMATIC_START_SHA": value, "GITHUB_REPOSITORY": "owner/repo"},
                ),
                patch.object(release, "github") as github,
                self.assertRaises(release.ReleaseError),
            ):
                release.automatic_commits("owner/repo")
            github.assert_not_called()

    def test_schedule_and_downstream_jobs_require_main_and_the_planned_source(self) -> None:
        with tempfile.TemporaryDirectory() as root:
            event = Path(root) / "event.json"
            event.write_text("{}", encoding="utf-8")
            with patch.dict(
                os.environ,
                {
                    "GITHUB_REPOSITORY": "owner/repo",
                    "GITHUB_EVENT_PATH": str(event),
                    "GITHUB_EVENT_NAME": "schedule",
                    "GITHUB_REF": "refs/heads/main",
                    "RELEASE_SOURCE": SOURCE,
                },
            ):
                repo, trigger = release.trigger_context()
                self.assertEqual(repo, "owner/repo")
                self.assertEqual(trigger, {"automatic": True})
                self.assertEqual(
                    release.planned_trigger(trigger), {"head_sha": SOURCE, "automatic": True}
                )
                with (
                    patch.dict(os.environ, {"RELEASE_SOURCE": ""}),
                    self.assertRaises(release.ReleaseError),
                ):
                    release.planned_trigger(trigger)
                with (
                    patch.dict(os.environ, {"GITHUB_REF": "refs/heads/feature"}),
                    self.assertRaises(release.ReleaseError),
                ):
                    release.trigger_context()

    def test_completion_requires_a_public_release_for_the_exact_tag(self) -> None:
        receipt = synced_receipt()
        published = release.github_release_metadata(receipt) | {
            "published_at": "2026-12-21T16:51:47Z",
        }
        tag = published["tag_name"]
        with patch.object(release, "release_inventory", return_value={}) as request:
            self.assertFalse(release.completed_release("owner/repo", receipt))
            request.return_value = {tag: published}
            self.assertTrue(release.completed_release("owner/repo", receipt))
            for changes in (
                {"draft": True},
                {"published_at": None},
                {"tag_name": "other"},
                {"name": "conflict"},
                {"body": "conflict"},
                {"target_commitish": OTHER},
            ):
                request.return_value = {tag: published | changes}
                with self.assertRaises(release.ReleaseError):
                    release.completed_release("owner/repo", receipt)

    def test_idle_100_release_scan_batches_metadata_without_registry_downloads(self) -> None:
        history = [synced_receipt(f"0.2.{index}", f"{index:040x}") for index in range(100)]
        refs = [
            {
                "ref": f"refs/tags/synchronized-v{item['version']}",
                "object": {"type": "tag", "sha": f"{index + 100:040x}"},
            }
            for index, item in enumerate(history)
        ]
        tags = {
            "data": {
                "repository": {
                    f"t{index}": {
                        "message": json.dumps(item),
                        "target": {"__typename": "Commit", "oid": item["source"]},
                    }
                    for index, item in enumerate(history)
                }
            }
        }
        releases = [
            release.github_release_metadata(item) | {"published_at": "2026-12-21T18:00:00Z"}
            for item in history
        ]
        with (
            patch.object(
                release.python_release,
                "https_json",
                side_effect=[json.dumps(refs), json.dumps(tags), json.dumps(releases), "[]"],
            ) as api,
            patch.object(
                release, "automatic_commits", return_value=[item["source"] for item in history]
            ),
            patch.object(release, "verify_history") as verify,
            patch.object(release.python_release, "remote_files") as registry,
        ):
            self.assertIsNone(release.automatic_source("owner/repo"))
            self.assertIsNone(release.automatic_source("owner/repo"))
            self.assertEqual(api.call_count, 4)
            verify.assert_not_called()
            registry.assert_not_called()

    def test_incremental_containing_ci_finds_newest_run_before_loading_archive(self) -> None:
        run = {
            "id": 100,
            "run_number": 1001,
            "run_attempt": 2,
            "head_sha": OTHER,
            "event": "push",
            "head_branch": "main",
            "head_repository": {"full_name": "owner/repo"},
            "path": release.WORKFLOWS["python"][0],
            "status": "completed",
        }
        source_job = {"name": f"Python source {SOURCE}"}
        with (
            patch.object(release, "automatic_commits", return_value=[SOURCE, OTHER]),
            patch.object(release, "github", return_value={"workflow_runs": [run] * 100}) as api,
            patch.object(release.python_release, "pages", return_value=[source_job]) as jobs,
        ):
            self.assertEqual(release.containing_ci_run("owner/repo", "python", SOURCE), run)
            api.assert_called_once()
            jobs.assert_called_once()
        with (
            patch.object(release, "automatic_commits", return_value=[SOURCE, OTHER]),
            patch.object(
                release, "github", return_value={"workflow_runs": [run | {"head_sha": "c" * 40}]}
            ),
            patch.object(release.python_release, "pages") as jobs,
        ):
            self.assertIsNone(release.containing_ci_run("owner/repo", "python", SOURCE))
            jobs.assert_not_called()

    def test_reserved_rerun_reuses_original_attempts_and_artifacts_after_activation(self) -> None:
        for legacy, automatic in ((True, False), (False, False), (False, True)):
            receipt = synced_receipt("0.1.8", legacy=legacy)
            packages = release.receipt_packages(receipt)
            runs = {
                f"repos/owner/repo/actions/runs/{item['id']}/attempts/{item['attempt']}": {
                    "id": item["id"],
                    "run_attempt": item["attempt"],
                    "head_sha": SOURCE,
                    "event": "push",
                    "head_branch": "main",
                    "head_repository": {"full_name": "owner/repo"},
                    "path": release.WORKFLOWS[package][0],
                    "status": "completed",
                    "conclusion": "success",
                }
                for package, item in receipt["ci_runs"].items()
            }
            jobs = {
                item["id"]: [
                    {
                        "name": release.WORKFLOWS[package][1],
                        "run_id": item["id"],
                        "run_attempt": item["attempt"],
                        "head_sha": SOURCE,
                        "status": "completed",
                        "conclusion": "success",
                        "steps": [
                            {
                                "name": release.WORKFLOWS[package][2],
                                "status": "completed",
                                "conclusion": "success",
                            },
                            {
                                "name": release.WORKFLOWS[package][1].removesuffix(" checks")
                                + " matrix checks executed",
                                "status": "completed",
                                "conclusion": "success",
                            },
                        ],
                    }
                ]
                for package, item in receipt["ci_runs"].items()
            }

            def github(path: str, inventory: dict[str, Any] = runs) -> dict[str, Any]:
                return {"status": "ahead"} if "/compare/" in path else inventory[path]

            def pages(
                path: str, _key: str, inventory: dict[int, list[dict[str, Any]]] = jobs
            ) -> list[dict[str, Any]]:
                return inventory[int(path.split("/runs/")[1].split("/")[0])]

            with (
                self.subTest(legacy=legacy, automatic=automatic),
                patch.dict(os.environ, {"SYNC_AUTOMATIC_START_SHA": OTHER}),
                patch.object(release, "records", return_value=[receipt]),
                patch.object(release, "automatic_commits", return_value=[SOURCE]),
                patch.object(release, "release_inventory", return_value={}),
                patch.object(release, "github", side_effect=github),
                patch.object(release.python_release, "pages", side_effect=pages),
                patch.object(release.python_release, "records", return_value=[]),
                patch.object(release.typescript_release, "records", return_value=[]),
                patch.object(release.python_release, "remote_files", return_value=False) as remote,
                patch.object(release, "synchronized_typescript_remote", return_value=False),
                patch.object(release.nuget_release, "remote", return_value=False),
                patch.object(release, "registry_inventory"),
                patch.object(release, "latest_ci_run") as latest,
                patch.object(release, "output") as output,
                patch.object(
                    release,
                    "check_npm_attempts",
                    side_effect=release.ReleaseError("An npm upload may already have occurred."),
                ),
            ):
                release.plan_command("owner/repo", {"head_sha": SOURCE, "automatic": automatic})
                self.assertEqual(output.call_args.args[0]["artifact_run"], receipt["artifact_run"])
                self.assertEqual(output.call_args.args[0]["artifact"], receipt["artifact"])
                self.assertEqual(output.call_args.args[0]["existing"], "true")
                latest.assert_not_called()
                remote.assert_called_with(release.package_record(receipt, "python"))
                with self.assertRaisesRegex(release.ReleaseError, "may already have occurred"):
                    release.verify_command("owner/repo", receipt, "prepublish-typescript")
                for package in packages:
                    key = (
                        f"repos/owner/repo/actions/runs/"
                        f"{receipt['ci_runs'][package]['id']}/attempts/1"
                    )
                    original = runs[key]["run_attempt"]
                    runs[key]["run_attempt"] = 2
                    with self.assertRaisesRegex(release.ReleaseError, "no longer matches"):
                        release.recorded_ci_runs("owner/repo", receipt, packages)
                    runs[key]["run_attempt"] = original

    def test_automatic_queue_drains_in_order_despite_duplicate_or_reordered_events(self) -> None:
        history: list[dict[str, Any]] = []
        complete: set[str] = set()
        with (
            patch.object(release, "records", return_value=history),
            patch.object(release.python_release, "records", return_value=[]),
            patch.object(release.typescript_release, "records", return_value=[]),
            patch.object(release, "verify_history") as verify,
            patch.object(release, "automatic_commits", return_value=[SOURCE, OTHER]),
            patch.object(
                release,
                "completed_release",
                side_effect=lambda _repo, item: item["source"] in complete,
            ),
        ):
            self.assertEqual(release.automatic_source("owner/repo"), SOURCE)
            self.assertEqual(release.automatic_source("owner/repo"), SOURCE)
            history.append(synced_receipt("0.1.8"))
            # A reserved tag is not a completed release.
            self.assertEqual(release.automatic_source("owner/repo"), SOURCE)
            complete.add(SOURCE)
            self.assertEqual(release.automatic_source("owner/repo"), OTHER)
            history.append(synced_receipt("0.1.9", OTHER))
            complete.add(OTHER)
            self.assertIsNone(release.automatic_source("owner/repo"))
            verify.assert_not_called()

    def test_automatic_queue_rejects_missing_earlier_commit_and_unfinished_baseline(self) -> None:
        receipt = synced_receipt("0.1.8", OTHER)
        with (
            patch.object(release, "records", return_value=[receipt]),
            patch.object(release.python_release, "records", return_value=[]),
            patch.object(release.typescript_release, "records", return_value=[]),
            patch.object(release, "verify_history"),
            patch.object(release, "automatic_commits", return_value=[SOURCE, OTHER]) as commits,
            patch.object(release, "completed_release", return_value=True) as complete,
        ):
            with self.assertRaisesRegex(release.ReleaseError, "skipped an earlier"):
                release.automatic_source("owner/repo")
            commits.return_value = [SOURCE]
            complete.return_value = False
            with self.assertRaisesRegex(release.ReleaseError, "unfinished"):
                release.automatic_source("owner/repo")

    def test_automatic_documentation_commit_releases_all_sdks_only_after_real_ci(self) -> None:
        runs = tuple({"id": index, "run_attempt": 2} for index in (100, 200, 300))
        with (
            patch.object(release, "automatic_ci_ready", return_value=True),
            patch.object(release, "records", return_value=[]),
            patch.object(release, "paired_ci_runs", return_value=runs),
            patch.object(release, "ci_state", return_value=(False, True)) as state,
            patch.object(release, "github", return_value={"status": "ahead"}),
            patch.object(release.python_release, "records", return_value=[]),
            patch.object(release.typescript_release, "records", return_value=[]),
            patch.object(release, "verify_history"),
            patch.object(release, "registry_inventory"),
            patch.object(
                release, "source_versions", return_value=dict.fromkeys(release.PACKAGES, "0.1.0")
            ),
        ):
            chosen = release.plan("owner/repo", {"head_sha": SOURCE, "automatic": True})
            self.assertIsNotNone(chosen)
            assert chosen is not None
            self.assertEqual(set(chosen["packages"]), set(release.PACKAGES))
            self.assertEqual(chosen["source"], SOURCE)
            state.return_value = (False, False)
            with self.assertRaisesRegex(release.ReleaseError, "must execute"):
                release.plan("owner/repo", {"head_sha": SOURCE, "automatic": True})

    def test_automatic_pending_or_failed_ci_cannot_advance_to_later_success(self) -> None:
        with (
            patch.object(release, "automatic_source", return_value=SOURCE),
            patch.object(release, "latest_ci_run", return_value=None),
            patch.object(release, "records", return_value=[]) as records,
        ):
            self.assertIsNone(release.plan("owner/repo", {"head_sha": SOURCE, "automatic": True}))
            records.assert_called_once_with("owner/repo")
            with self.assertRaisesRegex(release.ReleaseError, "no longer next"):
                release.plan("owner/repo", {"head_sha": OTHER, "automatic": True})
        with (
            patch.object(release, "automatic_ci_ready", return_value=True),
            patch.object(release, "records", return_value=[]),
            patch.object(
                release, "paired_ci_runs", side_effect=release.ReleaseError("CI did not pass.")
            ),
            patch.object(release, "plan_packages") as assign,
            self.assertRaisesRegex(release.ReleaseError, "did not pass"),
        ):
            release.plan("owner/repo", {"head_sha": SOURCE, "automatic": True})
        assign.assert_not_called()

    def test_automatic_plan_uses_selected_source_not_the_waking_event(self) -> None:
        receipt = synced_receipt("0.1.8")
        with (
            patch.object(release, "automatic_source", return_value=SOURCE) as select,
            patch.object(release, "plan", return_value=receipt) as plan,
            patch.object(release, "output") as output,
        ):
            release.plan_command("owner/repo", {"head_sha": OTHER, "automatic": True})
            plan.assert_called_once_with("owner/repo", {"head_sha": SOURCE, "automatic": True})
            self.assertEqual(output.call_args.args[0]["source"], SOURCE)
            select.return_value = None
            plan.reset_mock()
            release.plan_command("owner/repo", {"head_sha": OTHER, "automatic": True})
            plan.assert_not_called()
            self.assertEqual(output.call_args.args[0], {"release": "false"})

    def test_multi_commit_ci_discovery_requires_a_source_specific_job(self) -> None:
        path, job_name, marker = release.WORKFLOWS["python"]
        run = {
            "id": 100,
            "run_number": 10,
            "run_attempt": 2,
            "head_sha": OTHER,
            "path": path,
            "event": "push",
            "head_branch": "main",
            "head_repository": {"full_name": "owner/repo"},
            "status": "completed",
            "conclusion": "success",
        }
        aggregate = {
            "name": job_name,
            "status": "completed",
            "conclusion": "success",
            "head_sha": OTHER,
            "run_id": 100,
            "run_attempt": 2,
        }
        source_check = aggregate | {
            "name": f"Python source {SOURCE}",
            "steps": [
                {"name": marker, "status": "completed", "conclusion": "success"},
                {
                    "name": "Python matrix checks executed",
                    "status": "completed",
                    "conclusion": "success",
                },
            ],
        }
        with (
            patch.object(release, "list_ci_runs", return_value=[]),
            patch.object(release, "ci_run_pages", return_value=iter([[run]])),
            patch.object(release, "automatic_commits", return_value=[SOURCE, OTHER]),
            patch.object(release.python_release, "pages", return_value=[aggregate, source_check]),
        ):
            selected = release.latest_ci_run("owner/repo", "python", SOURCE, {}, all_commits=True)
            assert selected is not None
            self.assertEqual(selected["head_sha"], OTHER)
            self.assertEqual(selected["tested_source"], SOURCE)
            self.assertEqual(release.ci_state("owner/repo", "python", selected), (True, True))
            source_check["run_attempt"] = 1
            with self.assertRaisesRegex(release.ReleaseError, "tested CI attempt"):
                release.ci_state("owner/repo", "python", selected)

    def test_legacy_receipt_keeps_exact_two_package_inventory_and_artifacts(self) -> None:
        receipt = synced_receipt(legacy=True)
        release.validate_receipt(receipt)
        with tempfile.TemporaryDirectory() as root:
            directory = Path(root)
            for package in release.LEGACY_PACKAGES:
                (directory / package).mkdir()
                for filename in receipt["packages"][package]["files"]:
                    content = (
                        b"npm package"
                        if package == "typescript"
                        else b"wheel"
                        if filename.endswith(".whl")
                        else b"sdist"
                    )
                    (directory / package / filename).write_bytes(content)
            (directory / "release.json").write_text(json.dumps(receipt), encoding="utf-8")
            release.verify_local(directory, receipt)
            (directory / "dotnet").mkdir()
            with self.assertRaises(release.ReleaseError):
                release.verify_local(directory, receipt)
        with self.assertRaises(release.ReleaseError):
            release.validate_receipt(receipt | {"schema": 2})
        with self.assertRaises(release.ReleaseError):
            release.validate_receipt(synced_receipt() | {"schema": 1})

    def test_legacy_recovery_waits_only_for_original_sdk_ci_and_keeps_receipt(self) -> None:
        receipt = synced_receipt(legacy=True)
        with (
            patch.object(release, "records", return_value=[receipt]),
            patch.object(release, "paired_ci_runs", return_value=({}, {})) as ci,
            patch.object(release, "ci_state", return_value=(True, True)),
            patch.object(release, "github", return_value={"status": "identical"}),
            patch.object(release.python_release, "records", return_value=[]),
            patch.object(release.typescript_release, "records", return_value=[]),
            patch.object(release, "verify_history"),
            patch.object(release, "registry_inventory") as inventory,
            patch.object(release, "source_versions") as versions,
        ):
            trigger = {"head_sha": SOURCE}
            self.assertIs(release.plan("owner/repo", trigger), receipt)
        ci.assert_called_once_with("owner/repo", trigger, release.LEGACY_PACKAGES, receipt)
        versions.assert_not_called()
        inventory.assert_called_once_with([], [], [receipt], include_dotnet=False)

    def test_release_finalization_requires_matching_nuget_upload(self) -> None:
        receipt = synced_receipt()
        with (
            patch.object(
                release, "trigger_context", return_value=("owner/repo", {"head_sha": SOURCE})
            ),
            patch.object(release, "read_receipt", return_value=receipt),
            patch.object(release, "records", return_value=[receipt]),
            patch.object(release.python_release, "remote_files", return_value=True),
            patch.object(release, "synchronized_typescript_remote", return_value=True),
            patch.object(release.nuget_release, "remote", return_value=False) as nuget,
            patch.object(release, "create_github_release") as create,
            patch("sys.argv", ["synchronized_release.py", "github-release", "dist"]),
        ):
            with self.assertRaisesRegex(release.ReleaseError, "dotnet upload is incomplete"):
                release.main()
            create.assert_not_called()
            nuget.return_value = True
            release.main()
            create.assert_called_once_with("owner/repo", receipt)

    def test_dotnet_preflight_reports_verified_receipt_inventory(self) -> None:
        for legacy, published in ((True, True), (False, True), (False, False)):
            receipt = synced_receipt(legacy=legacy)
            with (
                self.subTest(legacy=legacy, published=published),
                patch.object(
                    release, "trigger_context", return_value=("owner/repo", {"head_sha": SOURCE})
                ),
                patch.object(release, "read_receipt", return_value=receipt),
                patch.object(release, "records", return_value=[receipt]),
                patch.object(release, "remote_package", return_value=published),
                patch.object(release, "output") as output,
                patch("sys.argv", ["synchronized_release.py", "verify-dotnet", "dist"]),
            ):
                release.main()
                output.assert_called_once_with(
                    {"published": str(published).lower(), "present": str(not legacy).lower()}
                )

    def test_legacy_release_finalization_checks_only_receipt_packages(self) -> None:
        receipt = synced_receipt(legacy=True)
        with (
            patch.object(
                release, "trigger_context", return_value=("owner/repo", {"head_sha": SOURCE})
            ),
            patch.object(release, "read_receipt", return_value=receipt),
            patch.object(release, "records", return_value=[receipt]),
            patch.object(release, "remote_package", return_value=True) as remote,
            patch.object(release, "create_github_release") as create,
            patch("sys.argv", ["synchronized_release.py", "github-release", "dist"]),
        ):
            release.main()
        self.assertEqual(
            [call.args[1] for call in remote.call_args_list], list(release.LEGACY_PACKAGES)
        )
        create.assert_called_once_with("owner/repo", receipt)

    def test_new_release_after_legacy_history_adds_dotnet_without_reading_missing_manifest(
        self,
    ) -> None:
        legacy = synced_receipt("0.1.1", OTHER, legacy=True)
        current_versions = dict.fromkeys(release.PACKAGES, "0.1.0")
        previous_versions = dict.fromkeys(release.LEGACY_PACKAGES, "0.1.0")
        runs = tuple(
            {"id": 100 + index, "run_attempt": 1} for index, _ in enumerate(release.PACKAGES)
        )
        with (
            patch.object(release, "records", return_value=[legacy]),
            patch.object(release, "paired_ci_runs", return_value=runs),
            patch.object(
                release, "ci_state", side_effect=[(True, True), (False, True), (False, False)]
            ),
            patch.object(release, "github", return_value={"status": "identical"}),
            patch.object(release.python_release, "records", return_value=[]),
            patch.object(release.typescript_release, "records", return_value=[]),
            patch.object(release, "verify_history"),
            patch.object(release, "registry_inventory"),
            patch.object(release, "prior_ci_history"),
            patch.object(
                release, "source_versions", side_effect=[current_versions, previous_versions]
            ) as versions,
        ):
            chosen = release.plan("owner/repo", {"head_sha": SOURCE})
        self.assertIsNotNone(chosen)
        self.assertEqual(chosen["version"], "0.1.2")
        self.assertEqual(set(chosen["packages"]), set(release.PACKAGES))
        self.assertEqual(
            versions.call_args_list[1].args, ("owner/repo", OTHER, release.LEGACY_PACKAGES)
        )

    def test_ci_wait_requires_dotnet_and_rejects_failed_dotnet_before_planning(self) -> None:
        success = {"status": "completed", "conclusion": "success"}
        for dotnet in (None, success | {"conclusion": "failure"}):
            with (
                self.subTest(dotnet=dotnet),
                patch.object(
                    release, "latest_ci_run", side_effect=[success, success, dotnet]
                ) as latest,
                patch.object(release.time, "monotonic", side_effect=[0, 1501]),
                self.assertRaises(release.ReleaseError),
            ):
                release.paired_ci_runs("owner/repo", {"head_sha": SOURCE})
            self.assertEqual(latest.call_args_list[-1].args[1], "dotnet")

    def test_three_package_release_cannot_advance_past_missing_previous_nuget(self) -> None:
        receipt = synced_receipt()
        with (
            patch.object(release.python_release, "remote_files", return_value=True),
            patch.object(release, "synchronized_typescript_remote", return_value=True),
            patch.object(release.nuget_release, "remote", return_value=False),
        ):
            release.verify_history([], [], [receipt], receipt)
            with self.assertRaisesRegex(release.ReleaseError, "NuGet release is incomplete"):
                release.verify_history([], [], [receipt], None)

    def test_inventory_rejects_unrecorded_nuget_versions(self) -> None:
        with (
            patch.object(release.python_release, "pypi", return_value=None),
            patch.object(release, "github_package_metadata", return_value=None),
            patch.object(release.nuget_release, "versions", return_value={"0.1.1"}),
        ):
            with self.assertRaisesRegex(release.ReleaseError, "NuGet contains an unrecorded"):
                release.registry_inventory([], [], [])
            with self.assertRaises(release.ReleaseError):
                release.registry_inventory([], [], [synced_receipt(legacy=True)])
            release.registry_inventory([], [], [synced_receipt()])

    def test_each_publisher_waits_for_every_preflight_and_publishing_flags(self) -> None:
        workflow = (
            Path(__file__).parent.parent / "workflows" / "synchronized-publish.yml"
        ).read_text(encoding="utf-8")
        plan = workflow.split("\n  plan:", 1)[1].split("\n  build:", 1)[0]
        condition = " ".join(plan.split("if: >-", 1)[1].split("runs-on:", 1)[0].split())
        self.assertEqual(
            condition,
            " && ".join(
                [
                    *(
                        f"vars.SYNC_{registry}_PUBLISH_ENABLED == 'true'"
                        for registry in ("PYPI", "NPM", "NUGET")
                    ),
                    "vars.PYPI_PUBLISH_ENABLED != 'true'",
                    "vars.NPM_PUBLISH_ENABLED != 'true'",
                    "(vars.SYNC_RECOVERY_ONLY != 'true' || "
                    "(github.event_name == 'workflow_dispatch' && inputs.recover_0_1_7))",
                    "((github.event_name == 'workflow_dispatch' && "
                    "github.ref == 'refs/heads/main') || "
                    "(github.event_name == 'schedule' && "
                    "vars.SYNC_AUTOMATIC_PUBLISH_ENABLED == 'true') || "
                    "(github.event_name == 'workflow_run' && "
                    "vars.SYNC_AUTOMATIC_PUBLISH_ENABLED == 'true' && "
                    "github.event.workflow_run.conclusion == 'success' && "
                    "github.event.workflow_run.event == 'push' && "
                    "github.event.workflow_run.head_branch == 'main' && "
                    "github.event.workflow_run.head_repository.full_name == github.repository))",
                ]
            ),
        )
        self.assertIn("  workflow_dispatch:\n    inputs:\n      source_sha:", workflow)
        self.assertIn("        required: true\n        type: string", workflow)
        self.assertIn("https://nuget.pkg.github.com/brandonh-msft/index.json", workflow)
        self.assertNotIn("api.nuget.org", workflow)
        for package in release.PACKAGES:
            job = re.split(
                r"\n  [a-z][\w-]*:", workflow.split(f"\n  publish-{package}:", 1)[1], maxsplit=1
            )[0]
            for required in release.PACKAGES:
                self.assertIn(f"needs.verify-{required}.result == 'success'", job)
            self.assertIn("!cancelled()", job)
            self.assertIn("needs.build.result != 'cancelled'", job)
            self.assertIn("needs.reserve.result != 'cancelled'", job)
        dotnet_job = workflow.split("\n  publish-dotnet:", 1)[1].split("\n  verify-dotnet:", 1)[0]
        self.assertIn("needs.verify-dotnet.outputs.present == 'true'", dotnet_job)
        verify_dotnet = workflow.split("\n  verify-dotnet:", 1)[1].split(
            "\n  verify-typescript:", 1
        )[0]
        self.assertIn("present: ${{ steps.verify.outputs.present }}", verify_dotnet)
        final_job = workflow.split("\n  github-release:", 1)[1]
        self.assertIn("!cancelled()", final_job)
        self.assertIn("needs.build.result != 'cancelled'", final_job)
        self.assertIn("needs.reserve.result != 'cancelled'", final_job)
        self.assertIn("needs.publish-dotnet.result == 'success'", final_job)
        self.assertIn("needs.publish-dotnet.result == 'skipped'", final_job)
        self.assertIn("needs.verify-dotnet.result == 'success'", final_job)
        self.assertIn("needs.verify-dotnet.outputs.present == 'false'", final_job)

    def test_manual_trigger_requires_full_source_sha_and_main(self) -> None:
        with tempfile.TemporaryDirectory() as root:
            event = Path(root) / "event.json"
            env = {
                "GITHUB_REPOSITORY": "owner/repo",
                "GITHUB_EVENT_PATH": str(event),
                "GITHUB_EVENT_NAME": "workflow_dispatch",
                "GITHUB_REF": "refs/heads/main",
            }
            with patch.dict(os.environ, env):
                event.write_text(
                    json.dumps({"inputs": {"source_sha": release.SYNC_RELEASE_START}}),
                    encoding="utf-8",
                )
                self.assertEqual(
                    release.trigger_context(),
                    ("owner/repo", {"head_sha": release.SYNC_RELEASE_START}),
                )
                for source in ("", "624f237", "A" * 40, "a" * 39 + "\n", "../main", None):
                    with self.subTest(source=source):
                        event.write_text(json.dumps({"inputs": {"source_sha": source}}))
                        with self.assertRaises(release.ReleaseError):
                            release.trigger_context()
                event.write_text(json.dumps({"inputs": {"source_sha": SOURCE}}))
                with (
                    patch.dict(os.environ, {"GITHUB_REF": "refs/heads/other"}),
                    self.assertRaisesRegex(release.ReleaseError, "require main"),
                ):
                    release.trigger_context()

    def test_recovery_trigger_requires_original_repository_and_source(self) -> None:
        with tempfile.TemporaryDirectory() as root:
            event = Path(root) / "event.json"
            env = {
                "GITHUB_REPOSITORY": release.RECOVERY_REPO,
                "GITHUB_EVENT_PATH": str(event),
                "GITHUB_EVENT_NAME": "workflow_dispatch",
                "GITHUB_REF": "refs/heads/main",
            }
            inputs = {"source_sha": release.SYNC_RELEASE_START, "recover_0_1_7": "true"}
            with patch.dict(os.environ, env):
                event.write_text(json.dumps({"inputs": inputs}), encoding="utf-8")
                self.assertEqual(
                    release.trigger_context(),
                    (
                        release.RECOVERY_REPO,
                        {"head_sha": release.SYNC_RELEASE_START, "recovery": True},
                    ),
                )
                for changed in (
                    inputs | {"source_sha": SOURCE},
                    inputs | {"recover_0_1_7": "yes"},
                    inputs | {"recover_0_1_7": []},
                ):
                    event.write_text(json.dumps({"inputs": changed}), encoding="utf-8")
                    with self.assertRaises(release.ReleaseError):
                        release.trigger_context()
                event.write_text(json.dumps({"inputs": inputs}), encoding="utf-8")
                with (
                    patch.dict(os.environ, {"GITHUB_REPOSITORY": "owner/repo"}),
                    self.assertRaises(release.ReleaseError),
                ):
                    release.trigger_context()

    def test_recovery_checks_original_receipt_artifact_and_run(self) -> None:
        receipt = synced_receipt("0.1.7", release.SYNC_RELEASE_START)
        receipt["artifact_run"] = release.RECOVERY_RUN
        receipt["artifact"] = release.artifact_name(
            release.SYNC_RELEASE_START, release.RECOVERY_RUN, 1
        )
        run = {
            "id": release.RECOVERY_RUN,
            "run_attempt": 1,
            "path": ".github/workflows/synchronized-publish.yml",
            "event": "workflow_dispatch",
            "head_branch": "main",
            "head_sha": release.RECOVERY_WORKFLOW_SHA,
            "head_repository": {"full_name": release.RECOVERY_REPO},
            "status": "completed",
            "conclusion": "failure",
        }
        artifact = {
            "id": release.RECOVERY_ARTIFACT_ID,
            "name": receipt["artifact"],
            "digest": release.RECOVERY_ARTIFACT_DIGEST,
            "expired": False,
            "workflow_run": {
                "id": release.RECOVERY_RUN,
                "head_sha": release.RECOVERY_WORKFLOW_SHA,
                "repository_id": 1,
                "head_repository_id": 1,
            },
        }
        results = {
            "plan": "success",
            "build": "success",
            "reserve": "failure",
            **dict.fromkeys(
                (
                    "verify-python",
                    "verify-typescript",
                    "verify-dotnet",
                    "publish-python",
                    "Publish npm ${{ needs.plan.outputs.version }}",
                    "publish-dotnet",
                    "github-release",
                ),
                "skipped",
            ),
        }
        jobs = {
            "jobs": [
                {"name": name, "status": "completed", "conclusion": conclusion}
                for name, conclusion in results.items()
            ]
        }
        with tempfile.TemporaryDirectory() as root:
            directory = Path(root)
            for package in release.PACKAGES:
                (directory / package).mkdir()
                for filename in receipt["packages"][package]["files"]:
                    content = (
                        b"npm package"
                        if package == "typescript"
                        else b"nuget"
                        if package == "dotnet"
                        else b"wheel"
                        if filename.endswith(".whl")
                        else b"sdist"
                    )
                    (directory / package / filename).write_bytes(content)
            receipt_path = directory / "release.json"
            receipt_path.write_text(json.dumps(receipt), encoding="utf-8")
            digest = hashlib.sha256(receipt_path.read_bytes()).hexdigest()
            with patch.object(release, "RECOVERY_RECEIPT_SHA256", digest):
                verified = release.read_receipt(directory)
                for responses in (
                    [run, artifact, jobs],
                    [run | {"head_sha": OTHER}, artifact, jobs],
                    [run, artifact | {"digest": "sha256:" + "0" * 64}, jobs],
                    [run, artifact | {"expired": True}, jobs],
                    [run, artifact, {"jobs": jobs["jobs"][:-1]}],
                ):
                    with (
                        self.subTest(responses=responses),
                        patch.object(release, "github", side_effect=responses),
                    ):
                        if responses == [run, artifact, jobs]:
                            release.verify_recovery(release.RECOVERY_REPO, directory, verified)
                        else:
                            with self.assertRaises(release.ReleaseError):
                                release.verify_recovery(release.RECOVERY_REPO, directory, verified)
                receipt_path.write_text(json.dumps(receipt) + " ", encoding="utf-8")
                with self.assertRaisesRegex(release.ReleaseError, "exact original"):
                    release.verify_recovery(release.RECOVERY_REPO, directory, receipt)
                (directory / "dotnet" / "NativeDlm.0.1.7.nupkg").write_bytes(b"changed")
                with self.assertRaisesRegex(release.ReleaseError, "bytes do not match"):
                    release.read_receipt(directory)

    def test_recovery_tag_writes_use_scoped_token_and_restore_read_token(self) -> None:
        def verify_token(*_args: object) -> dict[str, str]:
            self.assertEqual(os.environ["GH_TOKEN"], "app-token")
            return {"sha": "c" * 40}

        with (
            patch.dict(os.environ, {"GH_TOKEN": "read-token", "RELEASE_APP_TOKEN": "app-token"}),
            patch.object(release, "github", side_effect=verify_token),
        ):
            release.github_tag_write("repos/owner/repo/git/tags", {})
            self.assertEqual(os.environ["GH_TOKEN"], "read-token")
            with (
                patch.object(release, "github", side_effect=release.ReleaseError("failed")),
                self.assertRaises(release.ReleaseError),
            ):
                release.github_tag_write("repos/owner/repo/git/refs", {})
            self.assertEqual(os.environ["GH_TOKEN"], "read-token")

    def test_recovery_plan_uses_original_artifact_and_rejects_changed_assignment(self) -> None:
        receipt = synced_receipt("0.1.7", release.SYNC_RELEASE_START)
        receipt["artifact_run"] = release.RECOVERY_RUN
        receipt["artifact"] = release.artifact_name(
            release.SYNC_RELEASE_START, release.RECOVERY_RUN, 1
        )
        trigger = {"head_sha": release.SYNC_RELEASE_START, "recovery": True}
        chosen = {
            "source": receipt["source"],
            "version": receipt["version"],
            "ci_runs": receipt["ci_runs"],
        }
        with (
            patch.object(release, "trigger_context", return_value=(release.RECOVERY_REPO, trigger)),
            patch.object(release, "read_receipt", return_value=receipt),
            patch.object(release, "verify_recovery"),
            patch.object(release, "plan", return_value=chosen) as plan,
            patch.object(release, "output") as output,
            patch("sys.argv", ["synchronized_release.py", "plan", "dist"]),
        ):
            release.main()
            self.assertEqual(output.call_args.args[0]["artifact"], receipt["artifact"])
            self.assertEqual(output.call_args.args[0]["artifact_run"], release.RECOVERY_RUN)
            self.assertEqual(output.call_args.args[0]["recovery"], "true")
            plan.return_value = chosen | {"version": "0.1.8"}
            with self.assertRaisesRegex(release.ReleaseError, "no longer matches"):
                release.main()

    def test_interrupted_bootstrap_cannot_build_a_replacement_artifact(self) -> None:
        runs = tuple({"id": index, "run_attempt": 1} for index in range(1, 4))
        assignment = {"source": release.SYNC_RELEASE_START, "version": "0.1.7"}
        with (
            patch.object(release, "records", return_value=[]),
            patch.object(release, "paired_ci_runs", return_value=runs),
            patch.object(release, "ci_state", return_value=(True, True)),
            patch.object(release, "github", return_value={"status": "identical"}),
            patch.object(release.python_release, "records", return_value=[]),
            patch.object(release.typescript_release, "records", return_value=[]),
            patch.object(release, "verify_history"),
            patch.object(release, "registry_inventory"),
            patch.object(release, "prior_ci_history"),
            patch.object(
                release, "source_versions", return_value=dict.fromkeys(release.PACKAGES, "0.1.0")
            ),
            patch.object(release, "plan_packages", return_value=assignment),
        ):
            with self.assertRaisesRegex(release.ReleaseError, "must use its original artifact"):
                release.plan(release.RECOVERY_REPO, {"head_sha": release.SYNC_RELEASE_START})
            selected = release.plan(
                release.RECOVERY_REPO, {"head_sha": release.SYNC_RELEASE_START, "recovery": True}
            )
            self.assertEqual(selected["version"], "0.1.7")

    def test_reserved_original_release_requires_explicit_recovery(self) -> None:
        receipt = synced_receipt("0.1.7", release.SYNC_RELEASE_START)
        with (
            patch.object(release, "records", return_value=[receipt]),
            patch.object(release, "paired_ci_runs") as ci,
            self.assertRaisesRegex(release.ReleaseError, "requires explicit recovery"),
        ):
            release.plan(release.RECOVERY_REPO, {"head_sha": release.SYNC_RELEASE_START})
        ci.assert_not_called()

        with (
            patch.object(release, "records", return_value=[receipt]),
            patch.object(release, "paired_ci_runs", return_value=({}, {}, {})) as ci,
            patch.object(release, "ci_state", return_value=(False, False)),
        ):
            self.assertIsNone(
                release.plan(
                    release.RECOVERY_REPO,
                    {"head_sha": release.SYNC_RELEASE_START, "recovery": True},
                )
            )
        ci.assert_called_once()

    def test_recovery_requires_app_token_before_reservation(self) -> None:
        receipt = synced_receipt("0.1.7", release.SYNC_RELEASE_START)
        trigger = {"head_sha": release.SYNC_RELEASE_START, "recovery": True}
        with (
            patch.object(release, "trigger_context", return_value=(release.RECOVERY_REPO, trigger)),
            patch.object(release, "read_receipt", return_value=receipt),
            patch.object(release, "verify_recovery"),
            patch.object(release, "reserve") as reserve,
            patch.dict(os.environ, {"RELEASE_APP_TOKEN": ""}),
            patch("sys.argv", ["synchronized_release.py", "reserve", "dist"]),
            self.assertRaisesRegex(release.ReleaseError, "App token is required"),
        ):
            release.main()
        reserve.assert_not_called()

    def test_recovery_workflow_reuses_artifact_and_scopes_app_token(self) -> None:
        workflow = (
            Path(__file__).parent.parent / "workflows" / "synchronized-publish.yml"
        ).read_text(encoding="utf-8")
        plan = workflow.split("\n  plan:", 1)[1].split("\n  build:", 1)[0]
        build = workflow.split("\n  build:", 1)[1].split("\n  reserve:", 1)[0]
        reserve = workflow.split("\n  reserve:", 1)[1].split("\n  publish-python:", 1)[0]
        self.assertIn("run-id: 50224793010", plan)
        self.assertIn("needs.plan.outputs.recovery != 'true'", build)
        self.assertIn("needs.build.result == 'success'", reserve)
        self.assertIn(
            "needs.plan.outputs.recovery == 'true' && needs.build.result == 'skipped'", reserve
        )
        self.assertIn("run-id: ${{ needs.plan.outputs.artifact_run }}", reserve)
        self.assertIn("permission-contents: write", reserve)
        self.assertIn("permission-workflows: write", reserve)
        self.assertIn("RELEASE_APP_TOKEN: ${{ steps.recovery-token.outputs.token }}", reserve)
        self.assertEqual(workflow.count("actions/create-github-app-token@"), 3)

    def test_recovery_requires_both_remote_packages_to_match(self) -> None:
        receipt = synced_receipt("0.1.7", release.SYNC_RELEASE_START)
        for package, command in (
            ("typescript", "verify-typescript"),
            ("typescript", "prepublish-typescript"),
            ("dotnet", "verify-dotnet"),
        ):
            for result in (True, False, release.ReleaseError("Package bytes do not match.")):
                with (
                    self.subTest(command=command, result=result),
                    patch.object(release, "remote_package", side_effect=[result]) as remote,
                    patch.object(release, "output") as output,
                    patch.object(release, "check_npm_attempts") as attempts,
                ):
                    if result is True:
                        release.verify_command("owner/repo", receipt, command, recovery=True)
                        self.assertEqual(output.call_args.args[0]["published"], "true")
                    else:
                        with self.assertRaises(release.ReleaseError):
                            release.verify_command("owner/repo", receipt, command, recovery=True)
                        output.assert_not_called()
                    remote.assert_called_once_with(receipt, package)
                    attempts.assert_not_called()
        with (
            patch.object(release, "remote_package") as remote,
            self.assertRaisesRegex(release.ReleaseError, "must include NuGet"),
        ):
            release.verify_command(
                "owner/repo", synced_receipt(legacy=True), "verify-dotnet", recovery=True
            )
        remote.assert_not_called()

    def test_recovery_never_records_npm_upload_attempt(self) -> None:
        with (
            patch.object(release, "mark_npm_attempt") as mark,
            self.assertRaisesRegex(release.ReleaseError, "prohibited"),
        ):
            release.verify_command(
                "owner/repo", synced_receipt(), "mark-npm-attempt", recovery=True
            )
        mark.assert_not_called()

    def test_recovery_main_rejects_missing_packages_after_receipt_checks(self) -> None:
        receipt = synced_receipt("0.1.7", release.SYNC_RELEASE_START)
        trigger = {"head_sha": release.SYNC_RELEASE_START, "recovery": True}
        for package in ("typescript", "dotnet"):
            with (
                self.subTest(package=package),
                patch.object(
                    release, "trigger_context", return_value=(release.RECOVERY_REPO, trigger)
                ),
                patch.object(release, "read_receipt", return_value=receipt),
                patch.object(release, "verify_recovery") as verify,
                patch.object(release, "records", return_value=[receipt]),
                patch.object(release, "remote_package", return_value=False),
                patch.object(release, "output") as output,
                patch("sys.argv", ["synchronized_release.py", f"verify-{package}", "dist"]),
                self.assertRaises(release.ReleaseError),
            ):
                release.main()
            verify.assert_called_once()
            output.assert_not_called()

    def test_recovery_workflow_blocks_uploads_and_requires_verified_packages(self) -> None:
        workflow = (
            Path(__file__).parent.parent / "workflows" / "synchronized-publish.yml"
        ).read_text(encoding="utf-8")
        python = workflow.split("\n  publish-python:", 1)[1].split("\n  publish-typescript:", 1)[0]
        npm = workflow.split("\n  publish-typescript:", 1)[1].split("\n  publish-dotnet:", 1)[0]
        dotnet = workflow.split("\n  publish-dotnet:", 1)[1].split("\n  verify-dotnet:", 1)[0]
        for required in (
            "typescript.outputs.published",
            "dotnet.outputs.present",
            "dotnet.outputs.published",
        ):
            self.assertIn(f"needs.verify-{required} == 'true'", python)
        for step in ("Record npm upload attempt", "Publish with scoped GitHub Packages token"):
            self.assertIn(
                "if: needs.plan.outputs.recovery != 'true' && "
                "steps.recheck.outputs.published == 'false'",
                npm.split(f"- name: {step}", 1)[1].split("\n      - ", 1)[0],
            )
        recording = npm.split("- name: Record npm upload attempt", 1)[1].split("\n      - ", 1)[0]
        self.assertIn(
            "run: python3 .github/scripts/synchronized_release.py mark-npm-attempt dist", recording
        )
        self.assertNotIn("uses: actions/create-github-app-token@", recording)
        self.assertIn(
            "if: needs.plan.outputs.recovery != 'true' && "
            "needs.verify-dotnet.outputs.published == 'false'",
            dotnet.split("- name: Publish NuGet package to GitHub Packages", 1)[1],
        )

    def test_workflow_run_trigger_still_requires_matching_live_ci(self) -> None:
        run = {
            "id": 123,
            "head_sha": SOURCE,
            "workflow_id": 7,
            "run_attempt": 1,
            "event": "push",
            "conclusion": "success",
            "head_branch": "main",
            "head_repository": {"full_name": "owner/repo"},
            "path": release.WORKFLOWS["python"][0],
        }
        with tempfile.TemporaryDirectory() as root:
            event = Path(root) / "event.json"
            event.write_text(json.dumps({"workflow_run": run}), encoding="utf-8")
            with (
                patch.dict(
                    os.environ,
                    {
                        "GITHUB_REPOSITORY": "owner/repo",
                        "GITHUB_EVENT_PATH": str(event),
                        "GITHUB_EVENT_NAME": "workflow_run",
                    },
                ),
                patch.object(release, "github", return_value=run) as github,
            ):
                self.assertEqual(
                    release.trigger_context(), ("owner/repo", run | {"automatic": True})
                )
                github.return_value = run | {"run_attempt": 2}
                with self.assertRaisesRegex(release.ReleaseError, "live CI run"):
                    release.trigger_context()

    def test_pre_tag_retry_uses_distinct_artifact_names_for_each_attempt(self) -> None:
        receipt = synced_receipt()
        chosen = {
            "version": receipt["version"],
            "source": SOURCE,
            "ci_runs": receipt["ci_runs"],
            "packages": {name: {"version": receipt["version"]} for name in release.PACKAGES},
        }
        with (
            patch.object(
                release, "trigger_context", return_value=("owner/repo", {"head_sha": SOURCE})
            ),
            patch.object(release, "plan", return_value=chosen),
            patch.object(release, "output") as output,
            patch.dict(os.environ, {"GITHUB_RUN_ID": "123", "GITHUB_RUN_ATTEMPT": "1"}),
            patch("sys.argv", ["synchronized_release.py", "plan"]),
        ):
            release.main()
            first = output.call_args.args[0]
            os.environ["GITHUB_RUN_ATTEMPT"] = "2"
            release.main()
            second = output.call_args.args[0]
        self.assertEqual(first["artifact"], f"synchronized-release-{SOURCE}-123-1")
        self.assertEqual(second["artifact"], f"synchronized-release-{SOURCE}-123-2")
        self.assertEqual(first["artifact_run"], second["artifact_run"])

        receipt["artifact"] = second["artifact"]
        with (
            patch.object(release, "plan", return_value=chosen),
            patch.object(release, "github", side_effect=[{"sha": "c" * 40}, {}]) as github,
            patch.dict(
                os.environ,
                {
                    "GITHUB_RUN_ID": "123",
                    "GITHUB_RUN_ATTEMPT": "2",
                    "ARTIFACT_NAME": second["artifact"],
                },
            ),
        ):
            release.reserve("owner/repo", {"head_sha": SOURCE}, receipt)
        self.assertEqual(github.call_count, 2)
        receipt["artifact"] = first["artifact"]
        with (
            patch.object(release, "plan", return_value=chosen),
            patch.object(release, "github") as github,
            patch.dict(
                os.environ,
                {
                    "GITHUB_RUN_ID": "123",
                    "GITHUB_RUN_ATTEMPT": "2",
                    "ARTIFACT_NAME": second["artifact"],
                },
            ),
            self.assertRaises(release.ReleaseError),
        ):
            release.reserve("owner/repo", {"head_sha": SOURCE}, receipt)
        github.assert_not_called()

    def test_failed_build_rerun_reserves_original_planned_artifact(self) -> None:
        receipt = synced_receipt()
        chosen = {
            "version": receipt["version"],
            "source": SOURCE,
            "ci_runs": receipt["ci_runs"],
            "packages": {name: {"version": receipt["version"]} for name in release.PACKAGES},
        }
        with (
            patch.object(release, "plan", return_value=chosen),
            patch.object(release, "github", side_effect=[{"sha": "c" * 40}, {}]) as github,
            patch.dict(
                os.environ,
                {
                    "GITHUB_RUN_ID": "123",
                    "GITHUB_RUN_ATTEMPT": "2",
                    "ARTIFACT_NAME": receipt["artifact"],
                },
            ),
        ):
            release.reserve("owner/repo", {"head_sha": SOURCE}, receipt)
        self.assertEqual(json.loads(github.call_args_list[0].args[1]["message"]), receipt)

    def test_tagged_retry_keeps_original_artifact_name_and_run(self) -> None:
        for artifact in (
            f"synchronized-release-{SOURCE}-123-1",
            f"synchronized-release-{SOURCE}-123",
        ):
            receipt = synced_receipt() | {"artifact": artifact}
            release.validate_receipt(receipt)
            with (
                self.subTest(artifact=artifact),
                patch.object(
                    release, "trigger_context", return_value=("owner/repo", {"head_sha": SOURCE})
                ),
                patch.object(release, "plan", return_value=receipt),
                patch.object(release, "output") as output,
                patch.dict(os.environ, {"GITHUB_RUN_ID": "999", "GITHUB_RUN_ATTEMPT": "3"}),
                patch("sys.argv", ["synchronized_release.py", "plan"]),
            ):
                release.main()
            self.assertEqual(output.call_args.args[0]["artifact"], artifact)
            self.assertEqual(output.call_args.args[0]["artifact_run"], 123)
            self.assertEqual(output.call_args.args[0]["existing"], "true")
            with (
                patch.object(release, "plan", return_value=receipt),
                patch.object(release, "github") as github,
                patch.dict(os.environ, {"GITHUB_RUN_ID": "999", "GITHUB_RUN_ATTEMPT": "3"}),
            ):
                release.reserve("owner/repo", {"head_sha": SOURCE}, receipt)
            github.assert_not_called()

    def test_receipt_rejects_invalid_attempt_suffix(self) -> None:
        for attempt in ("0", "01", "-1", "x", ""):
            receipt = synced_receipt() | {
                "artifact": f"synchronized-release-{SOURCE}-123-{attempt}"
            }
            with self.subTest(attempt=attempt), self.assertRaises(release.ReleaseError):
                release.validate_receipt(receipt)

    def test_wait_for_package_does_not_read_at_or_after_deadline(self) -> None:
        receipt = synced_receipt()
        for package in release.PACKAGES:
            for times, delays in [([0, 118, 120], [2]), ([0, 121], [])]:
                with (
                    self.subTest(package=package, times=times),
                    patch.object(release.time, "monotonic", side_effect=times),
                    patch.object(release.time, "sleep") as sleep,
                    patch.object(release.python_release, "remote_files", return_value=False) as py,
                    patch.object(
                        release, "synchronized_typescript_remote", return_value=False
                    ) as ts,
                    patch.object(release.nuget_release, "remote", return_value=False) as nuget,
                    self.assertRaises(release.ReleaseError),
                ):
                    release.wait_for_package(receipt, package)
                self.assertEqual(py.call_count, int(package == "python"))
                self.assertEqual(ts.call_count, int(package == "typescript"))
                self.assertEqual(nuget.call_count, int(package == "dotnet"))
                self.assertEqual([call.args[0] for call in sleep.call_args_list], delays)

    def test_planner_reads_each_tested_manifest_bump_and_assigns_both_packages(self) -> None:
        python_text = '[project]\nname = "native-dlm"\nversion = "0.1.0"\n'
        typescript_text = json.dumps({"name": "@brandonh-msft/native-dlm", "version": "0.1.0"})
        dotnet_text = (
            "<Project><PropertyGroup><PackageId>NativeDlm</PackageId>"
            "<Version>0.1.0</Version></PropertyGroup></Project>"
        )
        for changed in release.PACKAGES:
            py_manifest = python_text
            ts_manifest = typescript_text
            if changed == "python":
                py_manifest = py_manifest.replace('version = "0.1.0"', 'version = "0.1.7"', 1)
            elif changed == "typescript":
                package = json.loads(ts_manifest)
                package["version"] = "0.1.7"
                ts_manifest = json.dumps(package)
            net_manifest = dotnet_text
            if changed == "dotnet":
                net_manifest = dotnet_text.replace(
                    "<Version>0.1.0</Version>", "<Version>0.1.7</Version>"
                )

            def github(
                path: str,
                _payload: dict[str, Any] | None = None,
                py_text: str = py_manifest,
                ts_text: str = ts_manifest,
                net_text: str = net_manifest,
            ) -> dict[str, Any]:
                if "/compare/" in path:
                    return {"status": "identical"}
                text = (
                    py_text
                    if "/python/pyproject.toml?" in path
                    else net_text
                    if "/dotnet/" in path
                    else ts_text
                )
                content = text.encode("utf-8")
                return {
                    "type": "file",
                    "encoding": "base64",
                    "size": len(content),
                    "content": base64.b64encode(content).decode(),
                }

            python_run = {"id": 100, "run_attempt": 1}
            typescript_run = {"id": 200, "run_attempt": 1}
            dotnet_run = {"id": 300, "run_attempt": 1}
            states = [(package == changed, True) for package in release.PACKAGES]
            actual_plan = release.plan
            captured: list[dict[str, Any] | None] = []

            def capture_plan(
                repo: str,
                run: dict[str, Any],
                call: Callable[[str, dict[str, Any]], dict[str, Any] | None] = actual_plan,
                sink: list[dict[str, Any] | None] = captured,
            ) -> dict[str, Any] | None:
                chosen = call(repo, run)
                sink.append(chosen)
                return chosen

            with (
                self.subTest(changed=changed),
                patch.object(
                    release, "paired_ci_runs", return_value=(python_run, typescript_run, dotnet_run)
                ),
                patch.object(release, "ci_state", side_effect=states),
                patch.object(release, "github", side_effect=github),
                patch.object(release.python_release, "records", return_value=[]),
                patch.object(release.typescript_release, "records", return_value=[]),
                patch.object(release, "records", return_value=[]),
                patch.object(release, "verify_history"),
                patch.object(release, "registry_inventory"),
                patch.object(release, "prior_ci_history"),
                patch.object(
                    release, "trigger_context", return_value=("owner/repo", {"head_sha": SOURCE})
                ),
                patch.object(release, "plan", side_effect=capture_plan),
                patch.object(release, "output") as output,
                patch.dict(os.environ, {"GITHUB_RUN_ID": "123", "GITHUB_RUN_ATTEMPT": "1"}),
                patch("sys.argv", ["synchronized_release.py", "plan"]),
            ):
                release.main()
            chosen = captured[0]
            self.assertIsNotNone(chosen)
            self.assertEqual(chosen["version"], "0.1.7")
            self.assertEqual({p["version"] for p in chosen["packages"].values()}, {"0.1.7"})
            self.assertEqual(chosen["source_versions"][changed], "0.1.7")
            values = output.call_args.args[0]
            self.assertEqual(values["version"], "0.1.7")
            self.assertEqual(values[f"{changed}_source_version"], "0.1.7")

    def test_list_ci_runs_uses_workflow_filename(self) -> None:
        with patch.object(release, "github", return_value={"workflow_runs": []}) as github:
            self.assertEqual(
                release.list_ci_runs("owner/repo", ".github/workflows/python-ci.yml", SOURCE),
                [],
            )
        github.assert_called_once_with(
            f"repos/owner/repo/actions/workflows/python-ci.yml/runs"
            f"?head_sha={SOURCE}&event=push&branch=main&per_page=100&page=1"
        )

    def test_explicit_bumps_reject_conflict_downgrade_and_existing_version(self) -> None:
        cases = [
            ({"python": "0.1.3", "typescript": "0.1.4"}, None),
            (
                {"python": "0.1.1", "typescript": "0.1.0"},
                {"python": "0.1.2", "typescript": "0.1.0"},
            ),
            ({"python": "0.1.2", "typescript": "0.1.0"}, None),
        ]
        for current, previous in cases:
            with self.subTest(current=current), self.assertRaises(release.ReleaseError):
                release.plan_packages(
                    eligibility(python=True),
                    SOURCE,
                    [{"version": "0.1.2", "source": OTHER}],
                    [],
                    [],
                    current | {"dotnet": "0.1.0"},
                    previous | {"dotnet": "0.1.0"} if previous else None,
                )

    def test_unchanged_source_versions_continue_automatic_patch(self) -> None:
        versions = {"python": "0.1.2", "typescript": "0.1.0", "dotnet": "0.1.0"}
        chosen = release.plan_packages(
            eligibility(typescript=True),
            SOURCE,
            [{"version": "0.1.4", "source": OTHER}],
            [],
            [],
            versions,
            versions,
        )
        self.assertIsNotNone(chosen)
        self.assertEqual(chosen["version"], "0.1.5")

    def test_explicit_major_bump_is_assigned_without_overriding_it(self) -> None:
        chosen = release.plan_packages(
            eligibility(python=True),
            SOURCE,
            [],
            [],
            [],
            {"python": "1.0.0", "typescript": "0.1.0", "dotnet": "0.1.0"},
        )
        self.assertIsNotNone(chosen)
        self.assertEqual(chosen["version"], "1.0.0")
        self.assertEqual({p["version"] for p in chosen["packages"].values()}, {"1.0.0"})
        release.validate_receipt(synced_receipt("1.0.0"))

    def test_versioned_build_guards_match_planned_manifest_versions(self) -> None:
        workflow = (
            Path(__file__).parent.parent / "workflows" / "synchronized-publish.yml"
        ).read_text(encoding="utf-8")
        self.assertIn(
            'test "$(uv version --directory python --short)" = "$PYTHON_SOURCE_VERSION"', workflow
        )
        self.assertIn("v.version!==process.env.TYPESCRIPT_SOURCE_VERSION", workflow)
        self.assertIn(
            "PYTHON_SOURCE_VERSION: ${{ needs.plan.outputs.python_source_version }}", workflow
        )
        self.assertIn(
            "TYPESCRIPT_SOURCE_VERSION: ${{ needs.plan.outputs.typescript_source_version }}",
            workflow,
        )

    def test_planner_rejects_successful_noop_matrix_for_either_sdk(self) -> None:
        for states in (
            [(True, True), (False, False), (False, False)],
            [(False, False), (True, True), (False, False)],
            [(False, True), (False, True), (True, False)],
        ):
            with (
                self.subTest(states=states),
                patch.object(release, "paired_ci_runs", return_value=({}, {}, {})),
                patch.object(release, "records", return_value=[]),
                patch.object(release, "ci_state", side_effect=states),
                patch.object(release, "github") as github,
                self.assertRaisesRegex(release.ReleaseError, "matrix checks must execute"),
            ):
                release.plan("owner/repo", {"head_sha": SOURCE})
            github.assert_not_called()

    def test_planner_skips_unrelated_changes_without_requiring_matrix_or_inventory(self) -> None:
        with (
            patch.object(release, "paired_ci_runs", return_value=({}, {}, {})),
            patch.object(release, "records", return_value=[]),
            patch.object(release, "ci_state", return_value=(False, False)),
            patch.object(release, "github") as github,
        ):
            self.assertIsNone(release.plan("owner/repo", {"head_sha": SOURCE}))
        github.assert_not_called()

    def test_ci_state_reports_executed_matrix_and_rejects_attempt_mismatch(self) -> None:
        for package in release.PACKAGES:
            path, job_name, eligibility = release.WORKFLOWS[package]
            run = {
                "id": 100,
                "run_attempt": 2,
                "head_sha": SOURCE,
                "event": "push",
                "head_branch": "main",
                "head_repository": {"full_name": "owner/repo"},
                "path": path,
                "status": "completed",
                "conclusion": "success",
            }
            job = {
                "name": job_name,
                "run_id": 100,
                "run_attempt": 2,
                "head_sha": SOURCE,
                "status": "completed",
                "conclusion": "success",
                "steps": [
                    {"name": eligibility, "status": "completed", "conclusion": "success"},
                    {
                        "name": f"{job_name.removesuffix(' checks')} matrix checks executed",
                        "status": "completed",
                        "conclusion": "skipped",
                    },
                ],
            }
            with (
                self.subTest(package=package),
                patch.object(release.python_release, "pages", return_value=[job]),
            ):
                self.assertEqual(release.ci_state("owner/repo", package, run), (True, False))
                job["steps"][1]["conclusion"] = "success"
                self.assertEqual(release.ci_state("owner/repo", package, run), (True, True))
                job["run_attempt"] = 1
                with self.assertRaises(release.ReleaseError):
                    release.ci_state("owner/repo", package, run)

    def test_pypi_publish_action_uses_verify_job_output(self) -> None:
        workflow = (
            Path(__file__).parent.parent / "workflows" / "synchronized-publish.yml"
        ).read_text(encoding="utf-8")
        job = workflow.split("  publish-python:", 1)[1].split("  publish-typescript:", 1)[0]
        action = job.split("- uses: pypa/gh-action-pypi-publish@", 1)[1]
        self.assertIn("if: needs.verify-python.outputs.published == 'false'", action)
        self.assertNotIn("steps.verify.outputs.published", action)

    def test_npm_checks_use_current_registry_state_and_block_uncertain_uploads(self) -> None:
        receipt = synced_receipt()
        for command in ("verify-typescript", "prepublish-typescript"):
            with (
                self.subTest(command=command),
                patch.object(
                    release, "trigger_context", return_value=("owner/repo", {"head_sha": SOURCE})
                ),
                patch.object(release, "read_receipt", return_value=receipt),
                patch.object(release, "records", return_value=[receipt]),
                patch.object(release, "remote_package", return_value=True) as remote,
                patch.object(release, "npm_attempts", return_value={"attempt"}),
                patch.dict(os.environ, {"NPM_CONFIRMED_ABSENT_ATTEMPTS": ""}),
                patch.object(release, "output") as output,
                patch("sys.argv", ["synchronized_release.py", command, "dist"]),
            ):
                release.main()
                output.assert_called_once_with({"published": "true"})
                remote.return_value = False
                with self.assertRaisesRegex(release.ReleaseError, "may already have occurred"):
                    release.main()
                os.environ["NPM_CONFIRMED_ABSENT_ATTEMPTS"] = "attempt"
                release.main()
                self.assertEqual(output.call_args.args[0], {"published": "false"})

    def test_npm_attempts_are_scoped_to_version_and_bound_to_receipt(self) -> None:
        receipt = synced_receipt()
        name = "synchronized-npm-attempt-v0.1.1-100-1"
        refs = [{"ref": f"refs/tags/{name}", "object": {"type": "tag", "sha": "c" * 40}}]
        tag = {
            "message": json.dumps(receipt, sort_keys=True),
            "object": {"type": "commit", "sha": SOURCE},
        }
        with (
            patch.object(
                release.python_release, "https_json", return_value=json.dumps(refs)
            ) as request,
            patch.object(release, "github", return_value=tag),
            patch.dict(os.environ, {"NPM_CONFIRMED_ABSENT_ATTEMPTS": ""}),
        ):
            self.assertEqual(release.npm_attempts("owner/repo", receipt), {name})
            self.assertIn(
                "matching-refs/tags/synchronized-npm-attempt-v0.1.1-", request.call_args.args[1]
            )
            with self.assertRaisesRegex(release.ReleaseError, "may already have occurred"):
                release.check_npm_attempts("owner/repo", receipt)
            os.environ["NPM_CONFIRMED_ABSENT_ATTEMPTS"] = name
            release.check_npm_attempts("owner/repo", receipt)
            tag["object"]["sha"] = OTHER
            with self.assertRaisesRegex(release.ReleaseError, "does not match"):
                release.npm_attempts("owner/repo", receipt)
            tag["object"]["sha"] = SOURCE
            tag["message"] = json.dumps(receipt | {"artifact_run": True})
            with self.assertRaises(release.ReleaseError):
                release.npm_attempts("owner/repo", receipt)

    def test_npm_attempt_marker_is_created_only_after_authorization(self) -> None:
        receipt = synced_receipt()
        with (
            patch.dict(os.environ, {"GITHUB_RUN_ID": "123", "GITHUB_RUN_ATTEMPT": "2"}),
            patch.object(release, "check_npm_attempts") as check,
            patch.object(release, "github", side_effect=[{"sha": "c" * 40}, {}]) as github,
        ):
            release.mark_npm_attempt("owner/repo", receipt)
            check.assert_called_once_with("owner/repo", receipt)
            self.assertEqual(
                github.call_args_list[1].args[1]["ref"],
                "refs/tags/synchronized-npm-attempt-v0.1.1-123-2",
            )

    def test_npm_recovery_approval_does_not_cover_new_attempts_or_legacy_runs(self) -> None:
        receipt = synced_receipt()
        first = "synchronized-npm-attempt-v0.1.1-123-1"
        second = "synchronized-npm-attempt-v0.1.1-123-2"
        third = "synchronized-npm-attempt-v0.1.1-123-3"
        with (
            patch.object(release, "npm_attempts", return_value={third, first, second}),
            patch.dict(os.environ, {"NPM_CONFIRMED_ABSENT_ATTEMPTS": first}),
        ):
            with self.assertRaises(release.ReleaseError) as error:
                release.check_npm_attempts("owner/repo", receipt)
            self.assertIn(f"Unconfirmed attempts: {second},{third}", str(error.exception))
            self.assertNotIn(first, str(error.exception))
        legacy = synced_receipt(legacy=True)
        sentinel = f"synchronized-npm-legacy-v0.1.1-{SOURCE}"
        with (
            patch.object(release, "npm_attempts", return_value={first}),
            patch.dict(os.environ, {"NPM_CONFIRMED_ABSENT_ATTEMPTS": ""}),
        ):
            with self.assertRaises(release.ReleaseError) as error:
                release.check_npm_attempts("owner/repo", legacy)
            self.assertIn(f"Unconfirmed attempts: {first},{sentinel}", str(error.exception))
            os.environ["NPM_CONFIRMED_ABSENT_ATTEMPTS"] = f"{first},{sentinel}"
            release.check_npm_attempts("owner/repo", legacy)

    def test_npm_publisher_uses_recheck_output(self) -> None:
        workflow = (
            Path(__file__).parent.parent / "workflows" / "synchronized-publish.yml"
        ).read_text(encoding="utf-8")
        job = workflow.split("  publish-typescript:", 1)[1].split("  publish-dotnet:", 1)[0]
        self.assertIn("name: Publish npm ${{ needs.plan.outputs.version }}", job)
        self.assertIn("synchronized_release.py prepublish-typescript dist", job)
        self.assertIn("steps.recheck.outputs.published == 'false'", job)
        self.assertIn("synchronized_release.py mark-npm-attempt dist", job)
        self.assertLess(job.index("npm config set"), job.index("prepublish-typescript"))
        self.assertLess(job.index("prepublish-typescript"), job.index("mark-npm-attempt"))
        self.assertLess(job.index("mark-npm-attempt"), job.index('npm publish "dist/'))
        self.assertLess(job.index("prepublish-typescript"), job.index('npm publish "dist/'))

    def test_tag_inventory_uses_real_list_capable_wrapper(self) -> None:
        receipt = synced_receipt()
        refs = [
            {"ref": "refs/tags/synchronized-v0.1.1", "object": {"type": "tag", "sha": "c" * 40}}
        ]
        tags = {
            "data": {
                "repository": {
                    "t0": {
                        "message": json.dumps(receipt),
                        "target": {"__typename": "Commit", "oid": SOURCE},
                    }
                }
            }
        }
        with patch.object(
            release.python_release, "https_json", side_effect=[json.dumps(refs), json.dumps(tags)]
        ):
            self.assertEqual(release.records("owner/repo"), [receipt])

    def test_reservation_rejects_stale_version_or_ci_attempt_before_creating_tags(self) -> None:
        receipt = synced_receipt()
        plan = {
            "version": receipt["version"],
            "source": SOURCE,
            "ci_runs": receipt["ci_runs"],
            "packages": {name: {"version": receipt["version"]} for name in release.PACKAGES},
        }
        cases = [
            plan | {"version": "0.1.2"},
            plan | {"ci_runs": receipt["ci_runs"] | {"python": {"id": 100, "attempt": 2}}},
        ]
        for stale in cases:
            with (
                self.subTest(stale=stale),
                patch.object(release, "plan", return_value=stale),
                patch.object(release, "github") as github,
                patch.dict(os.environ, {"GITHUB_RUN_ID": "123"}),
                self.assertRaises(release.ReleaseError),
            ):
                release.reserve("owner/repo", {"head_sha": SOURCE}, receipt)
            github.assert_not_called()

    def test_reservation_write_failures_identify_operation_without_replaying(self) -> None:
        receipt = synced_receipt()
        chosen = {
            "version": receipt["version"],
            "source": SOURCE,
            "ci_runs": receipt["ci_runs"],
        }
        for fail_reference in (False, True):
            tag_connection = MagicMock()
            tag_response = tag_connection.getresponse.return_value
            tag_response.status = 201 if fail_reference else 422
            tag_response.read.return_value = json.dumps({"sha": "c" * 40}).encode()
            ref_connection = MagicMock()
            ref_response = ref_connection.getresponse.return_value
            ref_response.status = 403
            with (
                self.subTest(fail_reference=fail_reference),
                patch.object(release, "plan", return_value=chosen),
                patch.dict(
                    os.environ,
                    {
                        "GH_TOKEN": "private-token",
                        "GITHUB_RUN_ID": "123",
                        "ARTIFACT_NAME": receipt["artifact"],
                    },
                ),
                patch.object(
                    release.python_release.http.client,
                    "HTTPSConnection",
                    side_effect=[tag_connection, ref_connection],
                ) as connections,
                self.assertRaises(release.python_release.ReleaseError) as error,
            ):
                release.reserve("owner/repo", {"head_sha": SOURCE}, receipt)
            operation = "reference" if fail_reference else "annotated-tag"
            status = 403 if fail_reference else 422
            self.assertEqual(
                str(error.exception),
                f"Release metadata API failed (GitHub {operation} creation, HTTP {status}); "
                "reconcile remote state before retrying.",
            )
            self.assertEqual(connections.call_count, 2 if fail_reference else 1)
            tag_connection.request.assert_called_once()
            tag_connection.close.assert_called_once()
            if fail_reference:
                ref_connection.request.assert_called_once()
                ref_connection.close.assert_called_once()
                ref_response.read.assert_not_called()
            else:
                tag_response.read.assert_not_called()
                ref_connection.request.assert_not_called()

    def test_prior_python_history_accepts_legacy_checks_without_eligibility_marker(self) -> None:
        prior = {
            "id": 100,
            "run_number": 1,
            "run_attempt": 1,
            "head_sha": OTHER,
            "event": "push",
            "head_branch": "main",
            "head_repository": {"full_name": "owner/repo"},
            "path": ".github/workflows/python-ci.yml",
            "status": "completed",
            "conclusion": "success",
        }
        job = {
            "name": "Python checks",
            "run_id": 100,
            "run_attempt": 1,
            "head_sha": OTHER,
            "status": "completed",
            "conclusion": "success",
            "steps": [
                {
                    "name": "Require every supported Python version",
                    "status": "completed",
                    "conclusion": "success",
                }
            ],
        }

        def pages(path: str, _key: str) -> list[dict[str, Any]]:
            return [job] if "/jobs?" in path else [prior]

        with (
            patch.object(release.python_release, "pages", side_effect=pages),
            patch.object(release, "github", return_value={"status": "identical"}),
        ):
            release.prior_ci_history(
                "owner/repo",
                "python",
                {"workflow_id": 7, "run_number": 2},
                [{"source": OTHER}],
                [],
                [],
            )
            with self.assertRaises(release.ReleaseError):
                release.prior_ci_history(
                    "owner/repo",
                    "python",
                    {"workflow_id": 7, "run_number": 2, "head_sha": SOURCE},
                    [],
                    [],
                    [],
                )

    def test_unreleased_ci_is_exempt_only_before_release_boundary(self) -> None:
        prior = {
            "id": 100,
            "run_number": 1,
            "head_sha": OTHER,
            "event": "push",
            "head_branch": "main",
            "head_repository": {"full_name": "owner/repo"},
            "path": ".github/workflows/typescript-ci.yml",
            "status": "completed",
            "conclusion": "success",
        }
        current = {"workflow_id": 7, "run_number": 2, "head_sha": SOURCE}
        with (
            patch.object(release.python_release, "pages", return_value=[prior]),
            patch.object(release, "ci_eligibility", return_value=True),
            patch.object(release, "github", return_value={"status": "ahead"}),
        ):
            release.prior_ci_history("owner/repo", "typescript", current, [], [], [])
        for historical in ("identical", "behind", "diverged"):
            with (
                self.subTest(historical=historical),
                patch.object(release.python_release, "pages", return_value=[prior]),
                patch.object(release, "ci_eligibility", return_value=True),
                patch.object(release, "github", return_value={"status": historical}),
                self.assertRaises(release.ReleaseError),
            ):
                release.prior_ci_history("owner/repo", "typescript", current, [], [], [])

    def test_prior_ci_history_compares_each_unreleased_source_to_boundary(self) -> None:
        prior = {
            "id": 100,
            "run_number": 1,
            "head_sha": OTHER,
            "event": "push",
            "head_branch": "main",
            "head_repository": {"full_name": "owner/repo"},
            "path": ".github/workflows/typescript-ci.yml",
            "status": "completed",
            "conclusion": "success",
        }
        with (
            patch.object(
                release.python_release, "pages", return_value=[prior, prior | {"id": 101}]
            ),
            patch.object(release, "ci_eligibility", return_value=True),
            patch.object(release, "github", return_value={"status": "ahead"}) as github,
        ):
            release.prior_ci_history(
                "owner/repo",
                "typescript",
                {"workflow_id": 7, "run_number": 2, "head_sha": SOURCE},
                [],
                [],
                [],
            )
        history_comparison = f"repos/owner/repo/compare/{OTHER}...{release.SYNC_RELEASE_START}"
        self.assertEqual(
            [call.args[0] for call in github.call_args_list],
            [history_comparison, history_comparison],
        )

    def test_new_release_before_boundary_is_rejected_even_without_prior_ci(self) -> None:
        runs = tuple(
            {"id": 100 + index, "run_attempt": 1} for index, _ in enumerate(release.PACKAGES)
        )
        with (
            patch.object(release, "records", return_value=[]),
            patch.object(release, "paired_ci_runs", return_value=runs),
            patch.object(release, "ci_state", return_value=(True, True)),
            patch.object(
                release, "github", side_effect=[{"status": "ahead"}, {"status": "behind"}]
            ) as github,
            patch.object(release.python_release, "records", return_value=[]),
            patch.object(release.typescript_release, "records", return_value=[]),
            patch.object(release, "verify_history"),
            patch.object(release, "registry_inventory"),
            patch.object(release, "prior_ci_history") as history,
            self.assertRaisesRegex(release.ReleaseError, "boundary is not an ancestor"),
        ):
            release.plan("owner/repo", {"head_sha": SOURCE})
        self.assertEqual(
            github.call_args_list[-1].args[0],
            f"repos/owner/repo/compare/{release.SYNC_RELEASE_START}...{SOURCE}",
        )
        history.assert_not_called()

    def test_bootstrap_release_uses_boundary_source_and_checks_each_sdk_history(self) -> None:
        source = release.SYNC_RELEASE_START
        runs = tuple(
            {"id": 100 + index, "run_attempt": 1} for index, _ in enumerate(release.PACKAGES)
        )
        with (
            patch.object(release, "records", return_value=[]),
            patch.object(release, "paired_ci_runs", return_value=runs),
            patch.object(release, "ci_state", return_value=(True, True)),
            patch.object(release, "github", return_value={"status": "identical"}) as github,
            patch.object(release.python_release, "records", return_value=[]),
            patch.object(release.typescript_release, "records", return_value=[]),
            patch.object(release, "verify_history"),
            patch.object(release, "registry_inventory"),
            patch.object(release, "prior_ci_history") as history,
            patch.object(
                release, "source_versions", return_value=dict.fromkeys(release.PACKAGES, "0.1.0")
            ),
        ):
            chosen = release.plan("owner/repo", {"head_sha": source})
        self.assertIsNotNone(chosen)
        self.assertEqual(chosen["source"], source)
        self.assertEqual([call.args[1] for call in history.call_args_list], list(release.PACKAGES))
        boundary = f"repos/owner/repo/compare/{release.SYNC_RELEASE_START}...{source}"
        self.assertEqual(
            sum(call.args[0] == boundary for call in github.call_args_list),
            1,
        )

    def test_python_only_change_assigns_the_same_version_to_both_packages(self) -> None:
        chosen = release.plan_packages(eligibility(python=True), SOURCE, [], [], [])
        self.assertIsNotNone(chosen)
        self.assertEqual(chosen["version"], "0.1.1")
        self.assertEqual({item["version"] for item in chosen["packages"].values()}, {"0.1.1"})
        self.assertEqual(set(chosen["packages"]), set(release.PACKAGES))

    def test_typescript_only_change_assigns_the_same_version_to_both_packages(self) -> None:
        chosen = release.plan_packages(eligibility(typescript=True), SOURCE, [], [], [])
        self.assertIsNotNone(chosen)
        self.assertEqual(chosen["version"], "0.1.1")
        self.assertEqual({item["version"] for item in chosen["packages"].values()}, {"0.1.1"})

    def test_version_advances_after_maximum_independent_historical_release(self) -> None:
        chosen = release.plan_packages(
            eligibility(python=True),
            SOURCE,
            [package_record("0.1.4", OTHER)],
            [package_record("0.1.2", "c" * 40)],
            [],
        )
        self.assertIsNotNone(chosen)
        self.assertEqual(chosen["version"], "0.1.5")
        self.assertEqual({item["version"] for item in chosen["packages"].values()}, {"0.1.5"})

    def test_no_package_change_is_a_noop(self) -> None:
        self.assertIsNone(release.plan_packages(eligibility(), SOURCE, [], [], []))

    def test_same_source_retry_reuses_existing_synchronized_receipt(self) -> None:
        receipt = synced_receipt()
        self.assertIs(
            release.plan_packages(eligibility(python=True), SOURCE, [], [], [receipt]),
            receipt,
        )

    def test_conflicting_release_lines_and_invalid_eligibility_fail_closed(self) -> None:
        cases = [
            (
                eligibility(python=True),
                "0.1.01",
            ),
            (
                {"python": True},
                "0.1.0",
            ),
        ]
        for eligible, historical_version in cases:
            with self.subTest(eligible=eligible), self.assertRaises(release.ReleaseError):
                release.plan_packages(
                    eligible,
                    SOURCE,
                    [package_record(historical_version, OTHER)],
                    [],
                    [],
                )
        with self.assertRaises(release.ReleaseError):
            release.plan_packages(eligibility(python=True), "not-a-sha", [], [], [])

    def test_receipt_requires_both_packages_and_exact_artifact_hashes(self) -> None:
        receipt = synced_receipt()
        release.validate_receipt(receipt)
        for invalid in [
            receipt | {"packages": {"python": receipt["packages"]["python"]}},
            receipt
            | {
                "packages": receipt["packages"]
                | {"typescript": receipt["packages"]["typescript"] | {"integrity": "wrong"}}
            },
            receipt | {"artifact": "untrusted"},
        ]:
            with self.subTest(invalid=invalid), self.assertRaises(release.ReleaseError):
                release.validate_receipt(invalid)

    def test_partial_current_upload_is_retryable_but_previous_partial_is_not(self) -> None:
        current = synced_receipt()
        python_remote = {
            "version": current["version"],
            "files": current["packages"]["python"]["files"],
        }
        with (
            patch.object(release.python_release, "remote_files", return_value=False) as py_remote,
            patch.object(
                release, "synchronized_typescript_remote", return_value=False
            ) as ts_remote_check,
        ):
            release.verify_history([], [], [current], current)
            py_remote.assert_called_once_with(python_remote)
            ts_remote_check.assert_called_once_with(current)

        with (
            patch.object(
                release.python_release,
                "remote_files",
                side_effect=release.python_release.ReleaseError("incomplete"),
            ),
            patch.object(release, "synchronized_typescript_remote", return_value=True),
            self.assertRaises(release.python_release.ReleaseError),
        ):
            release.verify_history([], [], [current], None)

    def test_scoped_github_packages_registry_request_uses_bearer_token(self) -> None:
        calls: list[tuple[str, str, dict[str, str]]] = []

        class FakeResponse:
            status = 200

            def read(self, _limit: int) -> bytes:
                return b'{"versions":{}}'

        class FakeConnection:
            def __init__(self, host: str, timeout: int) -> None:
                self.host = host
                self.timeout = timeout

            def request(self, method: str, path: str, headers: dict[str, str]) -> None:
                self.assert_connection()
                calls.append((method, path, headers))

            def getresponse(self) -> FakeResponse:
                return FakeResponse()

            def close(self) -> None:
                return None

            def assert_connection(self) -> None:
                if self.host != "npm.pkg.github.com" or self.timeout != 30:
                    raise AssertionError("Unexpected registry connection.")

        with (
            patch.dict("os.environ", {"GH_TOKEN": "masked-test-token"}),
            patch.object(release.http.client, "HTTPSConnection", FakeConnection),
        ):
            self.assertEqual(release.github_package_metadata(), {"versions": {}})
        self.assertEqual(calls[0][0:2], ("GET", "/@brandonh-msft%2fnative-dlm"))
        self.assertEqual(
            [call[2]["Authorization"] for call in calls],
            ["Bearer masked-test-token"],
        )

    def test_scoped_github_packages_registry_failure_reports_only_status(self) -> None:
        class FakeResponse:
            status = 405

            def read(self, _limit: int) -> bytes:
                raise AssertionError("Error response body must not be read.")

        class FakeConnection:
            def __init__(self, host: str, timeout: int) -> None:
                self.host = host
                self.timeout = timeout

            def request(self, method: str, path: str, headers: dict[str, str]) -> None:
                if method != "GET" or path != "/@brandonh-msft%2fnative-dlm" or not headers:
                    raise AssertionError("Unexpected metadata request.")

            def getresponse(self) -> FakeResponse:
                return FakeResponse()

            def close(self) -> None:
                return None

        with (
            patch.dict("os.environ", {"GH_TOKEN": "masked-test-token"}),
            patch.object(release.http.client, "HTTPSConnection", FakeConnection),
            self.assertRaisesRegex(release.ReleaseError, r"HTTP status 405\.$"),
        ):
            release.github_package_metadata()

    def test_synchronized_npm_verification_uses_scoped_github_package_metadata(self) -> None:
        receipt = synced_receipt()
        metadata = {
            "name": "@brandonh-msft/native-dlm",
            "versions": {
                receipt["version"]: {
                    "name": "@brandonh-msft/native-dlm",
                    "version": receipt["version"],
                    "dist": {"integrity": receipt["packages"]["typescript"]["integrity"]},
                }
            },
        }
        with patch.object(release, "github_package_metadata", return_value=metadata) as request:
            self.assertTrue(release.synchronized_typescript_remote(receipt))
        request.assert_called_once_with()

    def test_synchronized_npm_verification_rejects_conflicting_version_metadata(self) -> None:
        receipt = synced_receipt()
        metadata = {
            "name": "@brandonh-msft/native-dlm",
            "versions": {
                receipt["version"]: {
                    "name": "other-package",
                    "version": receipt["version"],
                    "dist": {"integrity": receipt["packages"]["typescript"]["integrity"]},
                }
            },
        }
        with (
            patch.object(release, "github_package_metadata", return_value=metadata),
            self.assertRaisesRegex(release.ReleaseError, "conflicting synchronized release"),
        ):
            release.synchronized_typescript_remote(receipt)

    def test_synchronized_npm_verification_rejects_conflicting_receipt_integrity(self) -> None:
        receipt = synced_receipt()
        metadata = {
            "name": "@brandonh-msft/native-dlm",
            "versions": {
                receipt["version"]: {
                    "name": "@brandonh-msft/native-dlm",
                    "version": receipt["version"],
                    "dist": {"integrity": "wrong"},
                }
            },
        }
        with (
            patch.object(release, "github_package_metadata", return_value=metadata),
            self.assertRaisesRegex(release.ReleaseError, "conflicting synchronized release"),
        ):
            release.synchronized_typescript_remote(receipt)

    def test_synchronized_npm_verification_rejects_null_selected_version(self) -> None:
        receipt = synced_receipt()
        metadata = {
            "name": "@brandonh-msft/native-dlm",
            "versions": {receipt["version"]: None},
        }
        with (
            patch.object(release, "github_package_metadata", return_value=metadata),
            self.assertRaisesRegex(release.ReleaseError, "Invalid GitHub Packages version"),
        ):
            release.synchronized_typescript_remote(receipt)

    def test_inventory_keeps_legacy_npmjs_and_new_github_package_versions_separate(self) -> None:
        receipt = synced_receipt()
        with (
            patch.object(release.python_release, "pypi", return_value=None),
            patch.object(
                release.typescript_release,
                "request",
                return_value={"versions": {"0.1.1": {}}},
            ) as legacy_request,
            patch.object(
                release,
                "github_package_metadata",
                return_value={
                    "name": "@brandonh-msft/native-dlm",
                    "versions": {
                        "0.1.2": {
                            "name": "@brandonh-msft/native-dlm",
                            "version": "0.1.2",
                            "dist": {"integrity": receipt["packages"]["typescript"]["integrity"]},
                        }
                    },
                },
            ) as github_request,
        ):
            release.registry_inventory(
                [],
                [{"version": "0.1.1"}],
                [receipt | {"version": "0.1.2"}],
            )
        legacy_request.assert_called_once_with("registry.npmjs.org", "/native-dlm")
        github_request.assert_called_once_with()
        with (
            patch.object(release.python_release, "pypi", return_value=None),
            patch.object(release.typescript_release, "request", return_value=None),
            patch.object(
                release,
                "github_package_metadata",
                return_value={
                    "name": "@brandonh-msft/native-dlm",
                    "versions": {
                        "0.1.3": {
                            "name": "@brandonh-msft/native-dlm",
                            "version": "0.1.3",
                            "dist": {"integrity": "unrecorded"},
                        }
                    },
                },
            ),
            self.assertRaisesRegex(release.ReleaseError, "GitHub Packages"),
        ):
            release.registry_inventory([], [], [receipt])

    def test_inventory_rejects_conflicting_github_package_receipt(self) -> None:
        receipt = synced_receipt()
        metadata = {
            "name": "@brandonh-msft/native-dlm",
            "versions": {
                receipt["version"]: {
                    "name": "@brandonh-msft/native-dlm",
                    "version": receipt["version"],
                    "dist": {"integrity": "wrong"},
                }
            },
        }
        with (
            patch.object(release.python_release, "pypi", return_value=None),
            patch.object(release.typescript_release, "request", return_value=None),
            patch.object(release, "github_package_metadata", return_value=metadata),
            self.assertRaisesRegex(release.ReleaseError, "conflicting synchronized release"),
        ):
            release.registry_inventory([], [], [receipt], include_dotnet=False)

    def test_inventory_ignores_unrelated_npmjs_package_without_legacy_tags(self) -> None:
        with (
            patch.object(release.python_release, "pypi", return_value=None),
            patch.object(release.typescript_release, "request") as npmjs,
            patch.object(release, "github_package_metadata", return_value=None),
        ):
            release.registry_inventory([], [], [])
        npmjs.assert_not_called()

    def test_workflow_uses_packages_permissions_and_never_targets_npmjs_for_new_releases(
        self,
    ) -> None:
        workflow = (
            Path(__file__).parent.parent / "workflows" / "synchronized-publish.yml"
        ).read_text()
        self.assertIn("packages: read", workflow)
        self.assertIn("packages: write", workflow)
        self.assertIn("https://npm.pkg.github.com", workflow)
        self.assertIn("NODE_AUTH_TOKEN: ${{ github.token }}", workflow)
        self.assertEqual(workflow.count("ARTIFACT_NAME: ${{ needs.plan.outputs.artifact }}"), 2)
        self.assertIn("brandonh-msft-native-dlm-$PACKAGE.tgz", workflow)
        self.assertIn("name: Verify the shared release record and GitHub Packages state", workflow)
        self.assertNotIn("registry.npmjs.org", workflow)
        self.assertNotIn("npmjs.com/package", workflow)
        workflows = Path(__file__).parent.parent / "workflows"
        self.assertFalse((workflows / "python-publish.yml").exists())
        self.assertFalse((workflows / "typescript-publish.yml").exists())

    def test_artifact_validation_rejects_modified_or_extra_files(self) -> None:
        receipt = synced_receipt()
        with tempfile.TemporaryDirectory() as root:
            directory = Path(root)
            (directory / "python").mkdir()
            (directory / "typescript").mkdir()
            (directory / "dotnet").mkdir()
            for package in release.PACKAGES:
                for name, digest in receipt["packages"][package]["files"].items():
                    content = {
                        hashlib.sha256(b"wheel").hexdigest(): b"wheel",
                        hashlib.sha256(b"sdist").hexdigest(): b"sdist",
                        hashlib.sha256(b"npm package").hexdigest(): b"npm package",
                        hashlib.sha256(b"nuget").hexdigest(): b"nuget",
                    }[digest]
                    (directory / package / name).write_bytes(content)
            (directory / "release.json").write_text(json.dumps(receipt), encoding="utf-8")
            release.verify_local(directory, receipt)
            (directory / "typescript" / "extra.tgz").write_bytes(b"unexpected")
            with self.assertRaises(release.ReleaseError):
                release.verify_local(directory, receipt)

    def test_manifest_records_scoped_package_name_and_expected_tarball(self) -> None:
        with tempfile.TemporaryDirectory() as root:
            directory = Path(root)
            (directory / "python").mkdir()
            (directory / "typescript").mkdir()
            (directory / "dotnet").mkdir()
            (directory / "dotnet" / "NativeDlm.0.1.1.nupkg").write_bytes(b"nuget")
            (directory / "python" / "native_dlm-0.1.1-py3-none-any.whl").write_bytes(b"wheel")
            (directory / "python" / "native_dlm-0.1.1.tar.gz").write_bytes(b"sdist")
            (directory / "python" / ".gitignore").write_text("*", encoding="utf-8")
            (directory / "typescript" / "brandonh-msft-native-dlm-0.1.1.tgz").write_bytes(b"npm")
            for attempt, planned_attempt in (("1", "1"), ("2", "2"), ("2", "1")):
                with patch.dict(
                    os.environ,
                    {
                        "SOURCE_SHA": SOURCE,
                        "RELEASE_VERSION": "0.1.1",
                        "GITHUB_RUN_ID": "123",
                        "GITHUB_RUN_ATTEMPT": attempt,
                        "ARTIFACT_NAME": f"synchronized-release-{SOURCE}-123-{planned_attempt}",
                        "PYTHON_CI_RUN_ID": "100",
                        "PYTHON_CI_RUN_ATTEMPT": "1",
                        "TYPESCRIPT_CI_RUN_ID": "200",
                        "TYPESCRIPT_CI_RUN_ATTEMPT": "1",
                        "DOTNET_CI_RUN_ID": "300",
                        "DOTNET_CI_RUN_ATTEMPT": "1",
                    },
                ):
                    release.manifest(directory)
                record = json.loads((directory / "release.json").read_text(encoding="utf-8"))
                self.assertEqual(
                    record["artifact"], f"synchronized-release-{SOURCE}-123-{planned_attempt}"
                )
                self.assertNotIn(".gitignore", record["packages"]["python"]["files"])
                self.assertEqual(
                    record["packages"]["typescript"]["name"], "@brandonh-msft/native-dlm"
                )
                self.assertEqual(
                    set(record["packages"]["typescript"]["files"]),
                    {"brandonh-msft-native-dlm-0.1.1.tgz"},
                )
                release.verify_local(directory, record)


if __name__ == "__main__":
    unittest.main()
