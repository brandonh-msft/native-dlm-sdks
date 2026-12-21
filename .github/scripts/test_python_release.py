from __future__ import annotations

import copy
import hashlib
import http.client
import json
import os
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

import python_release as release

REPO = "example/sdk"
SHA = "a" * 40


def run(number: int = 1, sha: str = SHA) -> dict[str, Any]:
    return {
        "id": number * 100,
        "run_number": number,
        "run_attempt": 1,
        "head_sha": sha,
        "conclusion": "success",
        "event": "push",
        "head_branch": "main",
        "head_repository": {"full_name": REPO},
        "status": "completed",
        "workflow_id": 7,
        "path": ".github/workflows/python-ci.yml",
    }


def receipt(version: str = "0.1.1", sha: str = SHA) -> dict[str, Any]:
    return {
        "schema": 1,
        "project": release.PROJECT,
        "version": version,
        "source": sha,
        "ci_run": 100,
        "ci_number": 1,
        "artifact_run": 123,
        "artifact": f"python-release-{sha}-1",
        "files": {
            f"native_dlm-{version}-py3-none-any.whl": hashlib.sha256(b"wheel").hexdigest(),
            f"native_dlm-{version}.tar.gz": hashlib.sha256(b"sdist").hexdigest(),
        },
    }


def metadata(record: dict[str, Any], names: list[str] | None = None) -> dict[str, Any]:
    return {
        "urls": [
            {"filename": name, "digests": {"sha256": digest}}
            for name, digest in record["files"].items()
            if names is None or name in names
        ]
    }


def check_job(marker: str | None = "success") -> dict[str, Any]:
    return {
        "name": "Python checks",
        "run_id": 100,
        "run_attempt": 1,
        "head_sha": SHA,
        "status": "completed",
        "conclusion": "success",
        "steps": (
            [
                {
                    "name": "Require every supported Python version",
                    "status": "completed",
                    "conclusion": "success",
                }
            ]
            if marker is None
            else [{"name": "Python release eligible", "status": "completed", "conclusion": marker}]
        ),
    }


class ReleaseTests(unittest.TestCase):
    def test_historical_reader_validates_source_check_and_keeps_stable_gate(self) -> None:
        stable = check_job()
        stable["steps"] = []
        source: dict[str, Any] = check_job() | {"name": f"Python source {SHA}"}
        with patch.object(release, "pages", return_value=[stable, source]):
            assert release.ci_requires_release(REPO, run()) is True
            source["steps"][0]["conclusion"] = "skipped"
            assert release.ci_requires_release(REPO, run()) is False
            source["run_attempt"] = 2
            with pytest.raises(release.ReleaseError, match="Source-specific"):
                release.ci_requires_release(REPO, run())
            source["run_attempt"] = 1
            stable["conclusion"] = "failure"
            with pytest.raises(release.ReleaseError, match="Required Python check"):
                release.ci_requires_release(REPO, run())

    def test_metadata_http_failures_report_only_operation_and_status(self) -> None:
        cases = [
            ("git/tags", {"message": "private-payload"}, "GitHub annotated-tag creation"),
            ("git/refs", {"ref": "private-payload"}, "GitHub reference creation"),
            ("releases", {"body": "private-payload"}, "GitHub release creation"),
            ("actions/runs/private-run", None, "GitHub CI metadata read"),
            ("compare/private-source...main", None, "GitHub comparison read"),
            ("contents/private-file?ref=private-source", None, "GitHub source metadata read"),
            ("git/matching-refs/tags/private-tag", None, "GitHub tag inventory read"),
            ("releases/tags/private-tag", None, "GitHub release metadata read"),
        ]
        for resource, payload, category in cases:
            for status in (401, 403, 404, 409, 422, 429, 500, 503):
                connection = MagicMock()
                response = connection.getresponse.return_value
                response.status = status
                response.read.return_value = b"private-response-body"
                with (
                    self.subTest(resource=resource, status=status),
                    patch.dict(os.environ, {"GH_TOKEN": "private-token"}),
                    patch.object(release.http.client, "HTTPSConnection", return_value=connection),
                    pytest.raises(release.ReleaseError) as error,
                ):
                    release.https_json(
                        "api.github.com", f"/repos/private-owner/private-repo/{resource}", payload
                    )
                assert str(error.value) == (
                    f"Release metadata API failed ({category}, HTTP {status}); "
                    "reconcile remote state before retrying."
                )
                response.read.assert_not_called()
                connection.request.assert_called_once()
                connection.close.assert_called_once()

    def test_metadata_transport_failure_does_not_leak_or_retry(self) -> None:
        for failure, status in (
            (OSError("private-token"), None),
            (http.client.HTTPException("private-payload"), None),
            (http.client.IncompleteRead(b"private-response-body"), 201),
        ):
            connection = MagicMock()
            if status is None:
                connection.getresponse.side_effect = failure
            else:
                response = connection.getresponse.return_value
                response.status = status
                response.read.side_effect = failure
            with (
                self.subTest(failure=type(failure)),
                patch.dict(os.environ, {"GH_TOKEN": "private-token"}),
                patch.object(release.http.client, "HTTPSConnection", return_value=connection),
                pytest.raises(release.ReleaseError) as error,
            ):
                release.https_json(
                    "api.github.com", "/repos/private-owner/private-repo/git/refs", {"ref": "data"}
                )
            status_detail = "HTTP status unavailable" if status is None else f"HTTP {status}"
            assert str(error.value) == (
                "Release metadata transport failed (GitHub reference creation, "
                f"{status_detail}); reconcile remote state before retrying."
            )
            assert error.value.__suppress_context__
            connection.request.assert_called_once()
            connection.close.assert_called_once()

    def test_metadata_optional_missing_and_success_behavior_is_preserved(self) -> None:
        for status, missing_ok, expected in ((404, True, None), (200, False, '{"ok":true}')):
            connection = MagicMock()
            response = connection.getresponse.return_value
            response.status = status
            response.read.return_value = b'{"ok":true}'
            with (
                self.subTest(status=status),
                patch.object(release.http.client, "HTTPSConnection", return_value=connection),
            ):
                assert (
                    release.https_json(
                        "pypi.org", "/pypi/private-project/json", missing_ok=missing_ok
                    )
                    == expected
                )
            if expected is None:
                response.read.assert_not_called()
            else:
                response.read.assert_called_once_with(8_000_001)
            connection.request.assert_called_once()
            connection.close.assert_called_once()

    @patch.object(release, "pages")
    def test_release_eligibility_uses_exact_ci_attempt_not_artifacts(
        self, pages: MagicMock
    ) -> None:
        for marker, expected in [("success", True), ("skipped", False), (None, True)]:
            pages.return_value = [check_job(marker)]
            with self.subTest(marker=marker):
                assert release.ci_requires_release(REPO, run()) is expected
            pages.assert_called_with(
                f"repos/{REPO}/actions/runs/100/attempts/1/jobs?per_page=100", "jobs"
            )
        pages.return_value = [
            check_job(None)
            | {
                "steps": [
                    {"name": name, "status": "completed", "conclusion": "success"}
                    for name in [
                        "Lint",
                        "Format",
                        "Type check",
                        "Test",
                        "Test release safety",
                        "Build package",
                    ]
                ]
            }
        ]
        assert release.ci_requires_release(REPO, run())

    @patch.object(release, "pages")
    def test_invalid_or_mismatched_ci_cannot_authorize_release(self, pages: MagicMock) -> None:
        invalid_jobs: list[list[dict[str, Any]]] = [
            [],
            [check_job(), check_job()],
            [check_job() | {"head_sha": "b" * 40}],
            [check_job() | {"run_id": 200}],
            [check_job() | {"run_attempt": 2}],
            [check_job() | {"conclusion": "failure"}],
            [check_job() | {"steps": []}],
            [check_job("failure")],
            [check_job("cancelled")],
        ]
        for jobs in invalid_jobs:
            pages.return_value = jobs
            with self.subTest(jobs=jobs), pytest.raises(release.ReleaseError):
                release.ci_requires_release(REPO, run())

    @patch.object(release, "records")
    @patch.object(release, "ci_requires_release", return_value=False)
    def test_unrelated_ci_cannot_allocate_a_version_or_touch_tags(
        self, eligibility: MagicMock, records: MagicMock
    ) -> None:
        with pytest.raises(release.ReleaseError, match="no release"):
            release.plan(REPO, run())
        eligibility.assert_called_once_with(REPO, run())
        records.assert_not_called()

    @patch.object(release, "github", return_value={"status": "identical"})
    @patch.object(release, "pypi", return_value=None)
    @patch.object(release, "records", return_value=[])
    @patch.object(release, "pages", return_value=[run(1, "b" * 40)])
    @patch.object(release, "ci_requires_release", side_effect=[True, False])
    def test_unrelated_prior_success_does_not_block_next_python_patch(
        self,
        eligibility: MagicMock,
        pages: MagicMock,
        records: MagicMock,
        pypi: MagicMock,
        github: MagicMock,
    ) -> None:
        assert release.plan(REPO, run(2)) == {"version": "0.1.1", "source": SHA}
        assert eligibility.call_count == 2
        pages.assert_called_once()
        records.assert_called_once()
        pypi.assert_called_once()
        github.assert_called_once()

    @patch.object(release, "github", return_value={"status": "identical"})
    @patch.object(release, "pypi", return_value=None)
    @patch.object(release, "records", return_value=[])
    @patch.object(release, "pages", return_value=[run(1, "b" * 40)])
    @patch.object(release, "ci_requires_release", return_value=True)
    def test_relevant_prior_success_still_blocks_until_published(
        self,
        eligibility: MagicMock,
        pages: MagicMock,
        records: MagicMock,
        pypi: MagicMock,
        github: MagicMock,
    ) -> None:
        with pytest.raises(release.ReleaseError, match="Earlier successful"):
            release.plan(REPO, run(2))
        assert eligibility.call_count == 2
        pages.assert_called_once()
        records.assert_called_once()
        pypi.assert_called_once()
        github.assert_not_called()

    @patch.object(release, "ci_requires_release", return_value=False)
    @patch.object(release, "context", return_value=(REPO, run()))
    @patch.object(release, "plan")
    def test_unrelated_release_job_only_outputs_ineligibility(
        self, plan: MagicMock, context: MagicMock, eligibility: MagicMock
    ) -> None:
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "output"
            with (
                patch.dict(os.environ, {"GITHUB_OUTPUT": str(output)}),
                patch("sys.argv", ["python_release.py", "eligible"]),
            ):
                release.main()
            assert output.read_text() == "release=false\n"
        context.assert_called_once()
        eligibility.assert_called_once()
        plan.assert_not_called()

    @patch.object(release, "github", return_value=run() | {"run_attempt": 2})
    def test_changed_live_ci_attempt_cannot_replace_the_trigger(self, github: MagicMock) -> None:
        with tempfile.TemporaryDirectory() as temp:
            event = Path(temp) / "event.json"
            event.write_text(json.dumps({"workflow_run": run()}))
            with (
                patch.dict(
                    os.environ, {"GITHUB_REPOSITORY": REPO, "GITHUB_EVENT_PATH": str(event)}
                ),
                pytest.raises(release.ReleaseError, match="no longer matches"),
            ):
                release.context()
        github.assert_called_once_with(f"repos/{REPO}/actions/runs/100")

    @patch.object(release, "https_json", return_value=None)
    @patch.object(release, "github")
    def test_github_release_creation_and_retry_preserve_exact_record(
        self, github: MagicMock, https_json: MagicMock
    ) -> None:
        def created(_path: str, payload: dict[str, Any]) -> dict[str, Any]:
            return payload

        github.side_effect = created
        record = receipt()
        release.github_release(REPO, record)
        path, payload = github.call_args.args
        assert path == f"repos/{REPO}/releases"
        assert payload["tag_name"] == "python-v0.1.1"
        assert payload["target_commitish"] == SHA
        assert payload["make_latest"] == "false"
        assert not payload["draft"]
        assert not payload["prerelease"]
        for name, digest in record["files"].items():
            assert name in payload["body"]
            assert digest in payload["body"]
        https_json.assert_called_once_with(
            "api.github.com", f"/repos/{REPO}/releases/tags/python-v0.1.1", missing_ok=True
        )
        https_json.return_value = json.dumps(payload)
        github.reset_mock()
        release.github_release(REPO, record)
        github.assert_not_called()

        for change in [
            {"body": "manual release"},
            {"target_commitish": "b" * 40},
            {"tag_name": "python-v0.1.2"},
            {"draft": True},
            {"prerelease": True},
            {"name": "different"},
        ]:
            https_json.return_value = json.dumps(payload | change)
            with (
                self.subTest(change=change),
                pytest.raises(release.ReleaseError, match="conflicts"),
            ):
                release.github_release(REPO, record)
            github.assert_not_called()

    @patch.object(release, "github_release")
    def test_github_release_requires_verified_tag_and_completed_pypi(
        self, github_release: MagicMock
    ) -> None:
        record = receipt()
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            for name in record["files"]:
                (directory / name).write_bytes(b"wheel" if name.endswith(".whl") else b"sdist")
            (directory / "release.json").write_text(json.dumps(record))
            with (
                patch.object(release, "context", return_value=(REPO, run())),
                patch.object(release, "records", return_value=[record]) as records,
                patch.object(release, "pypi", return_value=metadata(record)) as pypi,
                patch("sys.argv", ["python_release.py", "github-release", str(directory)]),
            ):
                release.main()
                github_release.assert_called_once_with(REPO, record)
                github_release.reset_mock()
                pypi.return_value = metadata(record, [next(iter(record["files"]))])
                with pytest.raises(release.ReleaseError, match="incomplete"):
                    release.main()
                github_release.assert_not_called()
                records.return_value = []
                with pytest.raises(release.ReleaseError, match="matching immutable"):
                    release.main()
                github_release.assert_not_called()

    def test_only_successful_main_push_from_same_repo(self) -> None:
        assert release.trigger({"workflow_run": run()}, REPO)["head_sha"] == SHA
        cases = [
            {"event": "pull_request"},
            {"conclusion": "failure"},
            {"head_branch": "feature"},
            {"head_repository": {"full_name": "fork/sdk"}},
            {"head_sha": "$(bad)"},
        ]
        for change in cases:
            with self.subTest(change=change), pytest.raises(release.ReleaseError):
                release.trigger({"workflow_run": run() | change}, REPO)

    def test_first_release_is_one_patch_not_run_number(self) -> None:
        assert release.choose(run(20), [], [], None) == {"version": "0.1.1", "source": SHA}

    @patch.object(release, "remote_files", return_value=True)
    def test_next_patch_and_completed_prior_release(self, remote: MagicMock) -> None:
        previous = receipt(sha="b" * 40)
        chosen = release.choose(run(3), [previous], [run(1, "b" * 40)], {"releases": {"0.1.1": []}})
        assert chosen["version"] == "0.1.2"
        remote.assert_called_with(previous, complete=True)

    def test_rerun_reuses_exact_record_even_after_later_releases(self) -> None:
        first = receipt()
        assert release.choose(run(1), [first, receipt("0.1.2", "b" * 40)], [], None) is first

    def test_unfinished_or_unreleased_earlier_success_blocks_new_version(self) -> None:
        for prior in [run(1, "b" * 40) | {"status": "in_progress"}, run(1, "b" * 40)]:
            with self.subTest(prior=prior), pytest.raises(release.ReleaseError):
                release.choose(run(2), [], [prior], None)

    def test_failed_earlier_ci_does_not_release(self) -> None:
        chosen = release.choose(run(2), [], [run(1) | {"conclusion": "failure"}], None)
        assert chosen["version"] == "0.1.1"

    def test_manual_upload_blocks_allocation(self) -> None:
        with pytest.raises(release.ReleaseError, match="manual release"):
            release.choose(run(), [], [], {"releases": {"0.1.2": []}})

    @patch.object(release, "remote_files", side_effect=release.ReleaseError("Incomplete"))
    def test_partial_previous_release_blocks_new_release(self, remote: MagicMock) -> None:
        with pytest.raises(release.ReleaseError, match="Incomplete"):
            release.choose(run(2), [receipt(sha="b" * 40)], [], None)
        remote.assert_called_once()

    @patch.object(release, "pypi")
    def test_matching_partial_upload_can_retry_but_not_complete(self, pypi: MagicMock) -> None:
        record = receipt()
        pypi.return_value = metadata(record, [next(iter(record["files"]))])
        assert not release.remote_files(record)
        with pytest.raises(release.ReleaseError, match="incomplete"):
            release.remote_files(record, complete=True)
        pypi.return_value = metadata(record)
        assert release.remote_files(record, complete=True)

    @patch("time.sleep")
    @patch("time.monotonic", side_effect=[0, 0, 5, 5, 10, 10, 15])
    @patch.object(release, "pypi")
    def test_post_upload_waits_for_missing_and_partial_metadata(
        self, pypi: MagicMock, monotonic: MagicMock, sleep: MagicMock
    ) -> None:
        record = receipt()
        pypi.side_effect = [
            None,
            metadata(record, []),
            metadata(record, [next(iter(record["files"]))]),
            metadata(record),
        ]
        release.wait_for_pypi(record)
        assert pypi.call_count == 4
        assert [call.args for call in sleep.call_args_list] == [(5,), (5,), (5,)]
        monotonic.assert_called()

    @patch("time.sleep")
    @patch("time.monotonic")
    @patch.object(release, "pypi")
    def test_post_upload_incomplete_metadata_stops_at_deadline(
        self, pypi: MagicMock, monotonic: MagicMock, sleep: MagicMock
    ) -> None:
        record = receipt()
        for missing in [
            None,
            metadata(record, []),
            metadata(record, [next(iter(record["files"]))]),
        ]:
            for times, delays in [([0, 118, 120], [2]), ([0, 121], [])]:
                with self.subTest(missing=missing, times=times):
                    pypi.reset_mock()
                    pypi.return_value = missing
                    sleep.reset_mock()
                    monotonic.side_effect = times
                    with pytest.raises(release.ReleaseError, match="incomplete.*120 seconds"):
                        release.wait_for_pypi(record)
                    pypi.assert_called_once_with(record["version"])
                    assert [call.args for call in sleep.call_args_list] == [
                        (delay,) for delay in delays
                    ]

    @patch("time.sleep")
    @patch("time.monotonic", return_value=0)
    @patch.object(release, "pypi")
    def test_post_upload_checks_visible_files_without_sleeping(
        self, pypi: MagicMock, monotonic: MagicMock, sleep: MagicMock
    ) -> None:
        record = receipt()
        pypi.return_value = metadata(record)
        release.wait_for_pypi(record)
        pypi.assert_called_once_with(record["version"])
        sleep.assert_not_called()
        monotonic.assert_called_once()

    @patch("time.sleep")
    @patch("time.monotonic", return_value=0)
    @patch.object(release, "pypi")
    def test_post_upload_conflicts_fail_without_retry(
        self, pypi: MagicMock, monotonic: MagicMock, sleep: MagicMock
    ) -> None:
        record = receipt()
        for uploaded in [
            {"urls": [{"filename": next(iter(record["files"])), "digests": {"sha256": "0" * 64}}]},
            {"urls": [{"filename": "unexpected.whl", "digests": {"sha256": "0" * 64}}]},
        ]:
            for delayed in [False, True]:
                with self.subTest(uploaded=uploaded, delayed=delayed):
                    pypi.reset_mock()
                    sleep.reset_mock()
                    pypi.side_effect = [None, uploaded] if delayed else [uploaded]
                    with pytest.raises(release.ReleaseError, match="conflicting"):
                        release.wait_for_pypi(record)
                    assert pypi.call_count == (2 if delayed else 1)
                    assert [call.args for call in sleep.call_args_list] == (
                        [(5,)] if delayed else []
                    )
        monotonic.assert_called()

    @patch("time.sleep")
    @patch("time.monotonic", return_value=0)
    @patch.object(release, "pypi")
    def test_post_upload_service_errors_and_malformed_metadata_are_not_retried(
        self, pypi: MagicMock, monotonic: MagicMock, sleep: MagicMock
    ) -> None:
        for failure in [
            release.ReleaseError("Release metadata API failed."),
            OSError("Connection unavailable"),
            json.JSONDecodeError("Invalid metadata", "", 0),
        ]:
            with self.subTest(failure=type(failure)):
                pypi.reset_mock()
                pypi.side_effect = failure
                with pytest.raises(type(failure)):
                    release.wait_for_pypi(receipt())
                pypi.assert_called_once()
                sleep.assert_not_called()
        monotonic.assert_called()

    @patch.object(release, "wait_for_pypi")
    @patch.object(release, "context", return_value=(REPO, run()))
    def test_post_upload_poll_requires_matching_artifact_and_immutable_tag(
        self, context: MagicMock, wait: MagicMock
    ) -> None:
        record = receipt()
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            for name in record["files"]:
                (directory / name).write_bytes(b"wheel" if name.endswith(".whl") else b"sdist")
            (directory / "release.json").write_text(json.dumps(record))
            with (
                patch.object(release, "records", return_value=[record]) as records,
                patch.object(release, "pypi", return_value=metadata(record)),
                patch("sys.argv", ["python_release.py", "complete", str(directory)]),
            ):
                release.main()
                wait.assert_called_once_with(record)
                wait.reset_mock()
                records.return_value = []
                with pytest.raises(release.ReleaseError, match="matching immutable"):
                    release.main()
                wait.assert_not_called()
                records.return_value = [record]
                (directory / next(iter(record["files"]))).write_bytes(b"changed")
                with pytest.raises(release.ReleaseError, match="Artifact bytes"):
                    release.main()
                wait.assert_not_called()
        context.assert_called()

    @patch.object(release, "pypi")
    def test_existing_different_hash_or_unexpected_file_is_never_skipped(
        self, pypi: MagicMock
    ) -> None:
        record = receipt()
        for uploaded in [
            {"urls": [{"filename": next(iter(record["files"])), "digests": {"sha256": "0" * 64}}]},
            {"urls": [{"filename": "unexpected.whl", "digests": {"sha256": "0" * 64}}]},
        ]:
            pypi.return_value = uploaded
            with (
                self.subTest(uploaded=uploaded),
                pytest.raises(release.ReleaseError, match="conflicting"),
            ):
                release.remote_files(record)

    def test_artifact_names_and_hashes_are_validated(self) -> None:
        for change in [
            {"source": "bad"},
            {"version": "0.1.01"},
            {"artifact": "../escape"},
            {"artifact_run": 0},
            {"files": {"bad.whl": "a" * 64}},
        ]:
            with self.subTest(change=change), pytest.raises(release.ReleaseError):
                release.validate_receipt(receipt() | change)

    def test_manifest_accepts_uv_build_marker_but_records_only_distributions(self) -> None:
        record = receipt()
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            for name in record["files"]:
                (directory / name).write_bytes(b"wheel" if name.endswith(".whl") else b"sdist")
            (directory / ".gitignore").write_text("*")
            event = directory.parent / (directory.name + "-event.json")
            event.write_text(json.dumps({"workflow_run": run()}))
            try:
                with (
                    patch.dict(
                        os.environ,
                        {
                            "GITHUB_EVENT_PATH": str(event),
                            "GITHUB_REPOSITORY": REPO,
                            "RELEASE_VERSION": "0.1.1",
                            "GITHUB_RUN_ID": "123",
                            "RELEASE_ARTIFACT": record["artifact"],
                        },
                    ),
                    patch("sys.argv", ["python_release.py", "manifest", str(directory)]),
                ):
                    release.main()
                actual = json.loads((directory / "release.json").read_text())
                assert actual == record
                release.verify_local(directory, actual)
            finally:
                event.unlink()

    def test_local_artifacts_detect_modified_bytes_and_extra_files(self) -> None:
        record = receipt()
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            for name in record["files"]:
                (directory / name).write_bytes(b"wheel" if name.endswith(".whl") else b"sdist")
            (directory / "release.json").write_text(json.dumps(record))
            release.verify_local(directory, record)
            (directory / "extra").write_text("not a distribution")
            with pytest.raises(release.ReleaseError, match="Unexpected"):
                release.verify_local(directory, record)
            (directory / "extra").unlink()
            (directory / next(iter(record["files"]))).write_bytes(b"changed")
            with pytest.raises(release.ReleaseError, match="bytes"):
                release.verify_local(directory, record)

    @patch.object(release, "github")
    @patch.object(release, "tag_refs")
    def test_annotated_tag_must_point_to_recorded_source(
        self, refs: MagicMock, github: MagicMock
    ) -> None:
        record = receipt()
        ref = {"ref": "refs/tags/python-v0.1.1", "object": {"type": "tag", "sha": "c" * 40}}
        tag = {"message": json.dumps(record), "object": {"type": "commit", "sha": SHA}}
        refs.return_value = [ref]
        github.return_value = tag
        assert release.records(REPO) == [record]
        github.return_value = tag | {"object": {"type": "commit", "sha": "d" * 40}}
        with pytest.raises(release.ReleaseError, match="does not match"):
            release.records(REPO)

    @patch.object(release, "pypi", return_value=None)
    @patch.object(release, "ci_requires_release", return_value=True)
    @patch.object(release, "pages", return_value=[])
    @patch.object(release, "records")
    @patch.object(release, "github")
    def test_out_of_order_or_rewritten_main_is_rejected(
        self,
        github: MagicMock,
        records: MagicMock,
        pages: MagicMock,
        eligibility: MagicMock,
        pypi: MagicMock,
    ) -> None:
        records.return_value = [receipt(sha="b" * 40)]
        with patch.object(release, "remote_files", return_value=True):
            for status in ["behind", "diverged", "identical"]:
                github.return_value = {"status": status}
                with (
                    self.subTest(status=status),
                    pytest.raises(release.ReleaseError, match="out-of-order"),
                ):
                    release.plan(REPO, run(2))
        records.return_value = []
        github.return_value = {"status": "diverged"}
        with pytest.raises(release.ReleaseError, match="no longer on main"):
            release.plan(REPO, run())
        assert pages.called
        assert pypi.called
        assert eligibility.called

    @patch.object(release, "github")
    def test_reserve_uses_tested_sha_and_never_updates_or_forces_ref(
        self, github: MagicMock
    ) -> None:
        record = receipt()
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            for name in record["files"]:
                (directory / name).write_bytes(b"wheel" if name.endswith(".whl") else b"sdist")
            (directory / "release.json").write_text(json.dumps(record))
            github.return_value = {"sha": "e" * 40}
            with (
                patch.object(release, "context", return_value=(REPO, run())),
                patch.object(release, "plan", return_value={"version": "0.1.1", "source": SHA}),
                patch.dict(os.environ, {"GITHUB_RUN_ID": "123"}),
                patch("sys.argv", ["python_release.py", "reserve", str(directory)]),
            ):
                release.main()
            assert github.call_count == 2
            assert github.call_args_list[0].args[1]["object"] == SHA
            assert github.call_args_list[1].args == (
                f"repos/{REPO}/git/refs",
                {"ref": "refs/tags/python-v0.1.1", "sha": "e" * 40},
            )

    @patch.object(release, "github")
    def test_conflicting_retry_cannot_create_second_tag(self, github: MagicMock) -> None:
        record = receipt()
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            for name in record["files"]:
                (directory / name).write_bytes(b"wheel" if name.endswith(".whl") else b"sdist")
            (directory / "release.json").write_text(json.dumps(record))
            conflict = copy.deepcopy(record)
            conflict["artifact_run"] = 999
            with (
                patch.object(release, "context", return_value=(REPO, run())),
                patch.object(release, "plan", return_value=conflict),
                patch("sys.argv", ["python_release.py", "reserve", str(directory)]),
                pytest.raises(release.ReleaseError, match="conflicts"),
            ):
                release.main()
            github.assert_not_called()


if __name__ == "__main__":
    unittest.main()
