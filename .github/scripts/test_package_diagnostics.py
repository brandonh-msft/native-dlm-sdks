# ruff: noqa: PT009, PT027

import base64
import hashlib
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import package_diagnostics as diagnostics
import release_changes
from test_synchronized_release import synced_receipt

CONTEXT = {
    "GITHUB_REPOSITORY": diagnostics.release.RECOVERY_REPO,
    "GITHUB_REF": "refs/heads/main",
    "GITHUB_EVENT_NAME": "workflow_dispatch",
    "GH_TOKEN": "private-token",
}


class PackageDiagnosticsTests(unittest.TestCase):
    def test_requests_are_bounded_authenticated_gets_to_fixed_hosts(self) -> None:
        for operation, (host, path, limit) in diagnostics.REQUESTS.items():
            with (
                self.subTest(operation=operation),
                patch.dict(os.environ, CONTEXT),
                patch.object(diagnostics.http.client, "HTTPSConnection") as factory,
            ):
                response = factory.return_value.getresponse.return_value
                response.status = 200
                response.read.return_value = b"package"
                self.assertEqual(diagnostics.request(operation), b"package")
                factory.assert_called_once_with(host, timeout=30)
                call = factory.return_value.request.call_args
                self.assertEqual(call.args, ("GET", path))
                authorization = call.kwargs["headers"]["Authorization"]
                if operation.startswith("nuget-"):
                    self.assertEqual(
                        base64.b64decode(authorization.removeprefix("Basic ")),
                        b"brandonh-msft:private-token",
                    )
                else:
                    self.assertEqual(authorization, "Bearer private-token")
                response.read.assert_called_once_with(limit + 1)
                factory.return_value.close.assert_called_once()

    def test_ambiguous_statuses_never_read_bodies_follow_redirects_or_claim_absence(self) -> None:
        for status in (201, 206, 301, 302, 307, 401, 403, 404, 429, 500):
            output = io.StringIO()
            with (
                self.subTest(status=status),
                patch.dict(os.environ, CONTEXT),
                patch.object(diagnostics.http.client, "HTTPSConnection") as factory,
                redirect_stdout(output),
            ):
                response = factory.return_value.getresponse.return_value
                response.status = status
                with self.assertRaisesRegex(diagnostics.DiagnosticError, "unconfirmed"):
                    diagnostics.request("nuget-download")
            response.read.assert_not_called()
            self.assertEqual(factory.return_value.request.call_count, 1)
            self.assertEqual(output.getvalue(), f"operation=nuget-download status={status}\n")

    def test_oversize_and_transport_errors_fail_without_sensitive_logs(self) -> None:
        for failure in ("oversize", "transport"):
            output = io.StringIO()
            with (
                self.subTest(failure=failure),
                patch.dict(os.environ, CONTEXT),
                patch.dict(diagnostics.REQUESTS, {"npm-metadata": ("npm.pkg.github.com", "/", 4)}),
                patch.object(diagnostics.http.client, "HTTPSConnection") as factory,
                redirect_stdout(output),
                self.assertRaises(diagnostics.DiagnosticError) as caught,
            ):
                response = factory.return_value.getresponse.return_value
                response.status = 200
                response.read.return_value = b"private-body"
                if failure == "transport":
                    response.read.side_effect = OSError("private-token private-body")
                diagnostics.request("npm-metadata")
            self.assertNotIn("private", output.getvalue() + str(caught.exception))
            factory.return_value.close.assert_called_once()

    def test_main_guard_prevents_any_registry_requests(self) -> None:
        for key, value in (
            ("GITHUB_REPOSITORY", "other/repo"),
            ("GITHUB_REF", "refs/heads/feature"),
            ("GITHUB_EVENT_NAME", "pull_request"),
        ):
            with (
                self.subTest(key=key),
                patch.dict(os.environ, CONTEXT | {key: value}),
                patch.object(diagnostics, "request") as request,
                self.assertRaises(diagnostics.DiagnosticError),
            ):
                diagnostics.diagnose("npm", Path("unused"))
            request.assert_not_called()

    def test_original_artifacts_and_registry_content_must_match(self) -> None:
        receipt = synced_receipt("0.1.7", diagnostics.release.SYNC_RELEASE_START)
        receipt["artifact_run"] = diagnostics.release.RECOVERY_RUN
        receipt["artifact"] = diagnostics.release.artifact_name(
            receipt["source"], receipt["artifact_run"], 1
        )
        with tempfile.TemporaryDirectory() as root:
            directory = Path(root)
            for package, record in receipt["packages"].items():
                (directory / package).mkdir()
                for filename in record["files"]:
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
            receipt_bytes = json.dumps(receipt).encode()
            (directory / "release.json").write_bytes(receipt_bytes)
            metadata = {
                "name": diagnostics.release.NPM_PACKAGE,
                "versions": {
                    "0.1.7": {
                        "name": diagnostics.release.NPM_PACKAGE,
                        "version": "0.1.7",
                        "dist": {"integrity": receipt["packages"]["typescript"]["integrity"]},
                    },
                },
            }
            with (
                patch.dict(os.environ, CONTEXT),
                patch.object(
                    diagnostics.release,
                    "RECOVERY_RECEIPT_SHA256",
                    hashlib.sha256(receipt_bytes).hexdigest(),
                ),
            ):
                with patch.object(
                    diagnostics, "request", return_value=json.dumps(metadata).encode()
                ) as request:
                    diagnostics.diagnose("npm", directory)
                request.assert_called_once_with("npm-metadata")
                with patch.object(
                    diagnostics, "request", side_effect=[b"index", b"nuget"]
                ) as request:
                    diagnostics.diagnose("nuget", directory)
                self.assertEqual(
                    [call.args for call in request.call_args_list],
                    [("nuget-index",), ("nuget-download",)],
                )
                with (
                    patch.object(diagnostics, "request", side_effect=[b"index", b"wrong"]),
                    self.assertRaisesRegex(diagnostics.DiagnosticError, "SHA-256"),
                ):
                    diagnostics.diagnose("nuget", directory)
                for invalid in (
                    b'{"name":"@brandonh-msft/native-dlm","versions":{}}',
                    b'{"name":"wrong","versions":{}}',
                    b'{"name":"first","name":"second"}',
                    b"private-body-not-json",
                    json.dumps(metadata).replace("sha512-", "sha256-").encode(),
                ):
                    with (
                        self.subTest(metadata=invalid),
                        patch.object(diagnostics, "request", return_value=invalid),
                        self.assertRaises(
                            (
                                diagnostics.DiagnosticError,
                                diagnostics.release.ReleaseError,
                                ValueError,
                            )
                        ),
                    ):
                        diagnostics.diagnose("npm", directory)
                (directory / "dotnet" / "NativeDlm.0.1.7.nupkg").write_bytes(b"changed")
                with (
                    patch.object(diagnostics, "request") as request,
                    self.assertRaises(diagnostics.release.ReleaseError),
                ):
                    diagnostics.diagnose("nuget", directory)
                request.assert_not_called()
            with (
                patch.dict(os.environ, CONTEXT),
                patch.object(diagnostics, "request") as request,
                self.assertRaisesRegex(diagnostics.DiagnosticError, "original"),
            ):
                diagnostics.diagnose("npm", directory)
            request.assert_not_called()

    def test_cli_suppresses_untrusted_exception_text(self) -> None:
        output = io.StringIO()
        with (
            patch("sys.argv", ["package_diagnostics.py", "npm", "retained"]),
            patch.object(diagnostics, "diagnose", side_effect=ValueError("private-body")),
            redirect_stderr(output),
        ):
            self.assertEqual(diagnostics.main(), 1)
        self.assertNotIn("private-body", output.getvalue())

    def test_diagnostic_edits_require_ci_but_are_not_package_release_inputs(self) -> None:
        for path in release_changes.DIAGNOSTIC_INPUTS:
            self.assertTrue(release_changes.needs_sdk_checks([path]))
            self.assertFalse(release_changes.python_release_eligible([path]))
            self.assertFalse(release_changes.typescript_release_eligible([path]))
            self.assertFalse(release_changes.dotnet_release_eligible([path]))
