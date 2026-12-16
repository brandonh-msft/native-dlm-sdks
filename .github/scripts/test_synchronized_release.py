# ruff: noqa: PT009, PT027

import base64
import hashlib
import json
import os
import tempfile
import unittest
from collections.abc import Callable
from pathlib import Path
from typing import Any
from unittest.mock import patch

import synchronized_release as release

SOURCE = "a" * 40
OTHER = "b" * 40


def package_record(version: str, source: str) -> dict[str, str]:
    return {"version": version, "source": source}


def synced_receipt(version: str = "0.1.1", source: str = SOURCE) -> dict[str, Any]:
    ts_content = b"npm package"
    return {
        "schema": 1,
        "project": "native-dlm",
        "version": version,
        "source": source,
        "artifact_run": 123,
        "artifact": f"synchronized-release-{source}-123-1",
        "ci_runs": {
            "python": {"id": 100, "attempt": 1},
            "typescript": {"id": 200, "attempt": 1},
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
        },
    }


class SynchronizedReleaseTests(unittest.TestCase):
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
                    self.assertRaises(release.ReleaseError),
                ):
                    release.wait_for_package(receipt, package)
                self.assertEqual(py.call_count, int(package == "python"))
                self.assertEqual(ts.call_count, int(package == "typescript"))
                self.assertEqual([call.args[0] for call in sleep.call_args_list], delays)

    def test_planner_reads_each_tested_manifest_bump_and_assigns_both_packages(self) -> None:
        python_text = '[project]\nname = "native-dlm"\nversion = "0.1.0"\n'
        typescript_text = json.dumps({"name": "@brandonh-msft/native-dlm", "version": "0.1.0"})
        for changed in ("python", "typescript"):
            py_manifest = python_text
            ts_manifest = typescript_text
            if changed == "python":
                py_manifest = py_manifest.replace('version = "0.1.0"', 'version = "0.1.7"', 1)
            else:
                package = json.loads(ts_manifest)
                package["version"] = "0.1.7"
                ts_manifest = json.dumps(package)

            def github(
                path: str,
                _payload: dict[str, Any] | None = None,
                py_text: str = py_manifest,
                ts_text: str = ts_manifest,
            ) -> dict[str, Any]:
                if "/compare/" in path:
                    return {"status": "identical"}
                text = py_text if "/python/pyproject.toml?" in path else ts_text
                content = text.encode("utf-8")
                return {
                    "type": "file",
                    "encoding": "base64",
                    "size": len(content),
                    "content": base64.b64encode(content).decode(),
                }

            python_run = {"id": 100, "run_attempt": 1}
            typescript_run = {"id": 200, "run_attempt": 1}
            states = [(changed == "python", True), (changed == "typescript", True)]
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
                patch.object(release, "paired_ci_runs", return_value=(python_run, typescript_run)),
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
                    {"python": True, "typescript": False},
                    SOURCE,
                    [{"version": "0.1.2", "source": OTHER}],
                    [],
                    [],
                    current,
                    previous,
                )

    def test_unchanged_source_versions_continue_automatic_patch(self) -> None:
        versions = {"python": "0.1.2", "typescript": "0.1.0"}
        chosen = release.plan_packages(
            {"python": False, "typescript": True},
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
            {"python": True, "typescript": False},
            SOURCE,
            [],
            [],
            [],
            {"python": "1.0.0", "typescript": "0.1.0"},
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
            [(True, True), (False, False)],
            [(False, False), (True, True)],
        ):
            with (
                self.subTest(states=states),
                patch.object(release, "paired_ci_runs", return_value=({}, {})),
                patch.object(release, "ci_state", side_effect=states),
                patch.object(release, "github") as github,
                self.assertRaisesRegex(release.ReleaseError, "matrix checks must execute"),
            ):
                release.plan("owner/repo", {"head_sha": SOURCE})
            github.assert_not_called()

    def test_planner_skips_unrelated_changes_without_requiring_matrix_or_inventory(self) -> None:
        with (
            patch.object(release, "paired_ci_runs", return_value=({}, {})),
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

    def test_tag_inventory_uses_real_list_capable_wrapper(self) -> None:
        receipt = synced_receipt()
        refs = [
            {"ref": "refs/tags/synchronized-v0.1.1", "object": {"type": "tag", "sha": "c" * 40}}
        ]
        tag = {"message": json.dumps(receipt), "object": {"type": "commit", "sha": SOURCE}}
        with patch.object(
            release.python_release, "https_json", side_effect=[json.dumps(refs), json.dumps(tag)]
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

        with patch.object(release.python_release, "pages", side_effect=pages):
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
                    "owner/repo", "python", {"workflow_id": 7, "run_number": 2}, [], [], []
                )

    def test_python_only_change_assigns_the_same_version_to_both_packages(self) -> None:
        chosen = release.plan_packages({"python": True, "typescript": False}, SOURCE, [], [], [])
        self.assertIsNotNone(chosen)
        self.assertEqual(chosen["version"], "0.1.1")
        self.assertEqual({item["version"] for item in chosen["packages"].values()}, {"0.1.1"})
        self.assertEqual(set(chosen["packages"]), {"python", "typescript"})

    def test_typescript_only_change_assigns_the_same_version_to_both_packages(self) -> None:
        chosen = release.plan_packages({"python": False, "typescript": True}, SOURCE, [], [], [])
        self.assertIsNotNone(chosen)
        self.assertEqual(chosen["version"], "0.1.1")
        self.assertEqual({item["version"] for item in chosen["packages"].values()}, {"0.1.1"})

    def test_version_advances_after_maximum_independent_historical_release(self) -> None:
        chosen = release.plan_packages(
            {"python": True, "typescript": False},
            SOURCE,
            [package_record("0.1.4", OTHER)],
            [package_record("0.1.2", "c" * 40)],
            [],
        )
        self.assertIsNotNone(chosen)
        self.assertEqual(chosen["version"], "0.1.5")
        self.assertEqual({item["version"] for item in chosen["packages"].values()}, {"0.1.5"})

    def test_no_package_change_is_a_noop(self) -> None:
        self.assertIsNone(
            release.plan_packages({"python": False, "typescript": False}, SOURCE, [], [], [])
        )

    def test_same_source_retry_reuses_existing_synchronized_receipt(self) -> None:
        receipt = synced_receipt()
        self.assertIs(
            release.plan_packages({"python": True, "typescript": False}, SOURCE, [], [], [receipt]),
            receipt,
        )

    def test_conflicting_release_lines_and_invalid_eligibility_fail_closed(self) -> None:
        cases = [
            (
                {"python": True, "typescript": False},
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
            release.plan_packages({"python": True, "typescript": False}, "not-a-sha", [], [], [])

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
            self.assertEqual(release.github_package_metadata("0.1.1"), {"versions": {}})
        self.assertEqual(calls[0][0:2], ("GET", "/@brandonh-msft%2fnative-dlm"))
        self.assertEqual(calls[1][0:2], ("GET", "/@brandonh-msft%2fnative-dlm/0.1.1"))
        self.assertEqual(
            [call[2]["Authorization"] for call in calls],
            ["Bearer masked-test-token", "Bearer masked-test-token"],
        )

    def test_synchronized_npm_verification_uses_scoped_github_package_metadata(self) -> None:
        receipt = synced_receipt()
        metadata = {
            "name": "@brandonh-msft/native-dlm",
            "version": receipt["version"],
            "dist": {"integrity": receipt["packages"]["typescript"]["integrity"]},
        }
        with patch.object(release, "github_package_metadata", return_value=metadata) as request:
            self.assertTrue(release.synchronized_typescript_remote(receipt))
        request.assert_called_once_with("0.1.1")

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
                release, "github_package_metadata", return_value={"versions": {"0.1.2": {}}}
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
                release, "github_package_metadata", return_value={"versions": {"0.1.3": {}}}
            ),
            self.assertRaisesRegex(release.ReleaseError, "GitHub Packages"),
        ):
            release.registry_inventory([], [], [receipt])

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
            for package in ("python", "typescript"):
                for name, digest in receipt["packages"][package]["files"].items():
                    content = {
                        hashlib.sha256(b"wheel").hexdigest(): b"wheel",
                        hashlib.sha256(b"sdist").hexdigest(): b"sdist",
                        hashlib.sha256(b"npm package").hexdigest(): b"npm package",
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
