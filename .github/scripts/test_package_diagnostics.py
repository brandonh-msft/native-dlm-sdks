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
from unittest.mock import MagicMock, patch

import package_diagnostics as diagnostics
import python_release
import release_changes
from test_synchronized_release import synced_receipt

CONTEXT = {
    "GITHUB_REPOSITORY": diagnostics.release.RECOVERY_REPO,
    "GITHUB_REF": "refs/heads/main",
    "GITHUB_EVENT_NAME": "workflow_dispatch",
    "GH_TOKEN": "private-token",
}
SIGNED_TARGET = (
    "https://nugetregistryv2prod.blob.core.windows.net/private-path?X-Amz-Signature=private-query"
)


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
                response.read1.side_effect = [b"package", b""]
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
                self.assertEqual(response.read1.call_args_list[0].args, (min(65536, limit + 1),))
                response.close.assert_called_once()
                factory.return_value.close.assert_called_once()

    def test_ambiguous_statuses_never_read_bodies_follow_redirects_or_claim_absence(self) -> None:
        for status in (201, 206, 301, 307, 308, 401, 403, 404, 429, 500):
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
            response.read1.assert_not_called()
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
                response.read1.side_effect = [b"private-body"]
                if failure == "transport":
                    response.read1.side_effect = OSError("private-token private-body")
                diagnostics.request("npm-metadata")
            self.assertNotIn("private", output.getvalue() + str(caught.exception))
            factory.return_value.close.assert_called_once()

    def test_one_trusted_redirect_preserves_signed_target_but_not_github_credentials(self) -> None:
        registry, storage = MagicMock(), MagicMock()
        redirect = registry.getresponse.return_value
        redirect.status = 302
        redirect.getheaders.return_value = [("Location", SIGNED_TARGET)]
        archive = storage.getresponse.return_value
        archive.status = 200
        archive.read1.side_effect = [b"nu", b"get", b""]
        output = io.StringIO()
        with (
            patch.dict(os.environ, CONTEXT),
            patch.object(
                diagnostics.http.client, "HTTPSConnection", side_effect=[registry, storage]
            ) as factory,
            redirect_stdout(output),
        ):
            self.assertEqual(diagnostics.request("nuget-download"), b"nuget")
        self.assertEqual(
            [call.args for call in factory.call_args_list],
            [("nuget.pkg.github.com",), (diagnostics.NUGET_STORAGE_HOST,)],
        )
        self.assertIn("Authorization", registry.request.call_args.kwargs["headers"])
        self.assertEqual(
            storage.request.call_args.args,
            ("GET", "/private-path?X-Amz-Signature=private-query"),
        )
        self.assertEqual(
            set(storage.request.call_args.kwargs["headers"]),
            {"User-Agent", "Accept"},
        )
        self.assertIn("host=nugetregistryv2prod.blob.core.windows.net", output.getvalue())
        self.assertNotIn("private", output.getvalue())
        redirect.read1.assert_not_called()
        for connection in (registry, storage):
            connection.close.assert_called_once()
            connection.getresponse.return_value.close.assert_called_once()

    def test_untrusted_or_ambiguous_locations_never_make_another_request(self) -> None:
        locations = [
            [],
            [SIGNED_TARGET, SIGNED_TARGET],
            [""],
            ["//nugetregistryv2prod.blob.core.windows.net/path"],
            [SIGNED_TARGET.replace("https:", "http:")],
            [SIGNED_TARGET.replace("nugetregistryv2prod.blob.core.windows.net", "evil.test")],
            [SIGNED_TARGET.replace("nugetregistryv2prod", "another-account")],
            [
                SIGNED_TARGET.replace(
                    "nugetregistryv2prod.blob.core.windows.net",
                    "github-registry-files.githubusercontent.com",
                )
            ],
            [SIGNED_TARGET.replace(".net/", ".net.evil.test/")],
            [SIGNED_TARGET.replace("https://", "https://sub.")],
            [SIGNED_TARGET.replace(".net/", ".net.:443/")],
            [SIGNED_TARGET.replace(".net/", ".net:443/")],
            [SIGNED_TARGET.replace("https://", "https://user:password@")],
            [SIGNED_TARGET + "#fragment"],
            [SIGNED_TARGET + "#"],
            [SIGNED_TARGET + "\n"],
            [SIGNED_TARGET.replace("private-path", "\\private-path")],
            [SIGNED_TARGET.replace("private-path", "private path")],
            [SIGNED_TARGET.replace("private-path", "unicode-\u00e9")],
            ["https://[invalid/private-query"],
            [SIGNED_TARGET + "x" * 8192],
        ]
        for values in locations:
            output = io.StringIO()
            with (
                self.subTest(locations=values),
                patch.dict(os.environ, CONTEXT),
                patch.object(diagnostics.http.client, "HTTPSConnection") as factory,
                redirect_stdout(output),
            ):
                response = factory.return_value.getresponse.return_value
                response.status = 302
                response.getheaders.return_value = [("Location", value) for value in values]
                with self.assertRaises(diagnostics.DiagnosticError) as caught:
                    diagnostics.request("nuget-download")
            self.assertEqual(factory.call_count, 1)
            self.assertNotIn("private", str(caught.exception) + output.getvalue())
            response.read1.assert_not_called()
            response.close.assert_called_once()

    def test_metadata_redirects_and_second_storage_redirects_are_never_followed(self) -> None:
        for operation in ("npm-metadata", "nuget-index"):
            with (
                self.subTest(operation=operation),
                patch.dict(os.environ, CONTEXT),
                patch.object(diagnostics.http.client, "HTTPSConnection") as factory,
            ):
                response = factory.return_value.getresponse.return_value
                response.status = 302
                response.getheaders.return_value = [("Location", SIGNED_TARGET)]
                with self.assertRaises(diagnostics.DiagnosticError):
                    diagnostics.request(operation)
            self.assertEqual(factory.call_count, 1)
            response.getheaders.assert_not_called()
        registry, storage = MagicMock(), MagicMock()
        registry.getresponse.return_value.status = 302
        registry.getresponse.return_value.getheaders.return_value = [("Location", SIGNED_TARGET)]
        storage.getresponse.return_value.status = 302
        storage.getresponse.return_value.getheaders.return_value = [("Location", SIGNED_TARGET)]
        with (
            patch.dict(os.environ, CONTEXT),
            patch.object(
                diagnostics.http.client, "HTTPSConnection", side_effect=[registry, storage]
            ) as factory,
            self.assertRaises(diagnostics.DiagnosticError),
        ):
            diagnostics.request("nuget-download")
        self.assertEqual(factory.call_count, 2)
        storage.getresponse.return_value.getheaders.assert_not_called()
        storage.getresponse.return_value.read1.assert_not_called()

    def test_rejected_redirect_probe_logs_only_a_valid_dns_hostname(self) -> None:
        output = io.StringIO()
        with (
            redirect_stdout(output),
            self.assertRaises(python_release.ReleaseError),
        ):
            diagnostics.redirect_target(
                ["https://private-token@untrusted.example.invalid:443/private-path?private-query"]
            )
        self.assertEqual(
            output.getvalue(),
            "operation=nuget-redirect status=observed host=untrusted.example.invalid\n",
        )
        for location in (
            "https://[::1]/private-path?private-query",
            "https://" + "a" * 64 + ".example.invalid/private-query",
        ):
            output = io.StringIO()
            with (
                redirect_stdout(output),
                self.assertRaises(python_release.ReleaseError),
            ):
                diagnostics.redirect_target([location])
            self.assertEqual(output.getvalue(), "")

    def test_redirect_chain_deadline_is_not_reset_for_storage(self) -> None:
        now = [0.0]
        registry, storage = MagicMock(), MagicMock()
        redirect = registry.getresponse.return_value
        redirect.status = 302
        redirect.getheaders.return_value = [("Location", SIGNED_TARGET)]

        def registry_response() -> MagicMock:
            now[0] = 59.0
            return redirect

        def storage_response() -> MagicMock:
            now[0] = 61.0
            return storage_response_value

        storage_response_value = MagicMock(status=200)
        registry.getresponse.side_effect = registry_response
        storage.getresponse.side_effect = storage_response
        with (
            patch.dict(os.environ, CONTEXT),
            patch.object(diagnostics.time, "monotonic", side_effect=lambda: now[0]),
            patch.object(
                diagnostics.http.client, "HTTPSConnection", side_effect=[registry, storage]
            ) as factory,
            self.assertRaisesRegex(diagnostics.DiagnosticError, "time limit"),
        ):
            diagnostics.request("nuget-download")
        self.assertEqual(factory.call_args_list[1].kwargs["timeout"], 1.0)
        storage_response_value.read1.assert_not_called()
        storage_response_value.close.assert_called_once()

    def test_completed_connection_close_response_does_not_reuse_closed_socket(self) -> None:
        connection = MagicMock()
        sock = connection.sock
        sock.fileno.return_value = 10
        response = MagicMock(status=200)

        def detach_response() -> MagicMock:
            connection.sock = None
            return response

        def read(_size: int) -> bytes:
            if sock.fileno.return_value != -1:
                sock.fileno.return_value = -1
                return b"package"
            return b""

        connection.getresponse.side_effect = detach_response
        response.read1.side_effect = read
        with (
            patch.dict(os.environ, CONTEXT),
            patch.object(diagnostics.http.client, "HTTPSConnection", return_value=connection),
        ):
            self.assertEqual(diagnostics.request("nuget-download"), b"package")
        self.assertEqual(sock.settimeout.call_count, 2)
        response.close.assert_called_once()

    def test_late_oversize_or_failed_storage_reads_never_return_package_bytes(self) -> None:
        for failure in ("late", "oversize", "transport"):
            now = [0.0]
            registry, storage = MagicMock(), MagicMock()
            registry.getresponse.return_value.status = 302
            registry.getresponse.return_value.getheaders.return_value = [
                ("Location", SIGNED_TARGET)
            ]
            response = storage.getresponse.return_value
            response.status = 200

            def read(_size: int, mode: str = failure, clock: list[float] = now) -> bytes:
                if mode == "late":
                    clock[0] = 61.0
                if mode == "transport":
                    raise OSError(SIGNED_TARGET)
                return b"private-body"

            def monotonic(clock: list[float] = now) -> float:
                return clock[0]

            response.read1.side_effect = read
            output = io.StringIO()
            with (
                self.subTest(failure=failure),
                patch.dict(os.environ, CONTEXT),
                patch.dict(
                    diagnostics.REQUESTS, {"nuget-download": ("nuget.pkg.github.com", "/fixed", 4)}
                ),
                patch.object(diagnostics.time, "monotonic", side_effect=monotonic),
                patch.object(
                    diagnostics.http.client, "HTTPSConnection", side_effect=[registry, storage]
                ),
                redirect_stdout(output),
                self.assertRaises(diagnostics.DiagnosticError) as caught,
            ):
                diagnostics.request("nuget-download")
            self.assertNotIn("private", str(caught.exception) + output.getvalue())
            response.close.assert_called_once()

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
