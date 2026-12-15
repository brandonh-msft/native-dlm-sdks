from __future__ import annotations

import copy
import hashlib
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


class ReleaseTests(unittest.TestCase):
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
    @patch.object(release, "pages", return_value=[])
    @patch.object(release, "records")
    @patch.object(release, "github")
    def test_out_of_order_or_rewritten_main_is_rejected(
        self, github: MagicMock, records: MagicMock, pages: MagicMock, pypi: MagicMock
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
