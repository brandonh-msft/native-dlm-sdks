# ruff: noqa: PT009, PT027

import base64
import hashlib
import io
import json
import unittest
from contextlib import redirect_stdout
from typing import Any
from unittest.mock import MagicMock, patch

import nuget_release as nuget
import python_release

SIGNED_TARGET = (
    "https://nugetregistryv2prod.blob.core.windows.net/private-path?sig=private-signature"
)


def redirected_connections(
    content: bytes = b"package", status: int = 200
) -> tuple[MagicMock, MagicMock]:
    registry, storage = MagicMock(), MagicMock()
    registry.getresponse.return_value.status = 302
    registry.getresponse.return_value.getheaders.return_value = [("Location", SIGNED_TARGET)]
    storage.getresponse.return_value.status = status
    storage.getresponse.return_value.read1.side_effect = [content, b""]
    return registry, storage


class NuGetReleaseTests(unittest.TestCase):
    def test_absence_exact_bytes_and_conflicting_recovery(self) -> None:
        receipt: dict[str, Any] = {
            "version": "0.1.2",
            "packages": {
                "dotnet": {
                    "files": {"NativeDlm.0.1.2.nupkg": hashlib.sha256(b"package").hexdigest()}
                }
            },
        }
        with patch.object(nuget, "package_base", return_value="/brandonh-msft/download/nativedlm/"):
            for content, expected in ((None, False), (b"package", True)):
                with patch.object(nuget, "request", return_value=content) as request:
                    self.assertIs(nuget.remote(receipt), expected)
                request.assert_called_once_with(
                    "/brandonh-msft/download/nativedlm/0.1.2/nativedlm.0.1.2.nupkg",
                    missing_ok=True,
                    allow_storage_redirect=True,
                )
            with (
                patch.object(nuget, "request", return_value=b"different"),
                self.assertRaisesRegex(python_release.ReleaseError, "conflicting"),
            ):
                nuget.remote(receipt)
        with patch.object(nuget, "request") as request:
            self.assertTrue(nuget.remote({"packages": {"python": {}, "typescript": {}}}))
        request.assert_not_called()

    def test_service_index_only_allows_the_approved_https_owner_feed(self) -> None:
        endpoints = [
            "http://nuget.pkg.github.com/brandonh-msft/download/",
            "https://evil.test/brandonh-msft/download/",
            "https://nuget.pkg.github.com/another-owner/download/",
            "https://user:password@nuget.pkg.github.com/brandonh-msft/download/",
            "https://nuget.pkg.github.com/brandonh-msft/download/?token=private",
            "https://nuget.pkg.github.com/brandonh-msft/../other/download/",
        ]
        for endpoint in [nuget.SOURCE.replace("index.json", "download/"), *endpoints]:
            content = json.dumps(
                {"resources": [{"@type": "PackageBaseAddress/3.0.0", "@id": endpoint}]}
            ).encode()
            with (
                self.subTest(endpoint=endpoint),
                patch.object(nuget, "request", return_value=content),
            ):
                if endpoint in endpoints:
                    with self.assertRaises(python_release.ReleaseError):
                        nuget.package_base()
                else:
                    self.assertEqual(nuget.package_base(), "/brandonh-msft/download/nativedlm/")

    def test_inventory_handles_missing_and_rejects_invalid_versions(self) -> None:
        with patch.object(nuget, "package_base", return_value="/brandonh-msft/download/nativedlm/"):
            cases: tuple[tuple[bytes | None, set[str]], ...] = (
                (None, set()),
                (b'{"versions":["0.1.1","0.1.2"]}', {"0.1.1", "0.1.2"}),
            )
            for content, expected in cases:
                with patch.object(nuget, "request", return_value=content):
                    self.assertEqual(nuget.versions(), expected)
            for content in (
                b'{"versions":["0.1.1","0.1.1"]}',
                b'{"versions":["not-a-version"]}',
                b'{"versions":[null]}',
                b'{"versions":{}}',
            ):
                with (
                    self.subTest(content=content),
                    patch.object(nuget, "request", return_value=content),
                    self.assertRaises(python_release.ReleaseError),
                ):
                    nuget.versions()

    def test_feed_requests_never_follow_redirects_or_hide_auth_errors(self) -> None:
        for status in (200, 302, 401, 403, 404, 500):
            for missing_ok in (True, False):
                with (
                    self.subTest(status=status, missing_ok=missing_ok),
                    patch.dict("os.environ", {"GH_TOKEN": "private-token"}),
                    patch.object(nuget.http.client, "HTTPSConnection") as factory,
                ):
                    connection = factory.return_value
                    connection.getresponse.return_value.status = status
                    connection.getresponse.return_value.read1.side_effect = [b"data", b""]
                    if status == 200:
                        self.assertEqual(
                            nuget.request("/brandonh-msft/index.json", missing_ok=missing_ok),
                            b"data",
                        )
                    elif status == 404 and missing_ok:
                        self.assertIsNone(
                            nuget.request("/brandonh-msft/index.json", missing_ok=True)
                        )
                    else:
                        with self.assertRaises(python_release.ReleaseError) as caught:
                            nuget.request("/brandonh-msft/index.json", missing_ok=missing_ok)
                        self.assertNotIn("private-token", str(caught.exception))
                    factory.assert_called_once_with("nuget.pkg.github.com", timeout=30)
                    connection.close.assert_called_once()
                    self.assertEqual(connection.request.call_count, 1)
                    authorization = connection.request.call_args.kwargs["headers"]["Authorization"]
                    self.assertEqual(
                        base64.b64decode(authorization.removeprefix("Basic ")),
                        b"brandonh-msft:private-token",
                    )

    def test_response_size_limit_fails_closed(self) -> None:
        with (
            patch.dict("os.environ", {"GH_TOKEN": "private-token"}),
            patch.object(nuget.http.client, "HTTPSConnection") as factory,
            self.assertRaises(python_release.ReleaseError),
        ):
            response = factory.return_value.getresponse.return_value
            response.status = 200
            response.read1.side_effect = [b"12345"]
            nuget.request("/brandonh-msft/index.json", limit=4)

    def test_remote_verifies_redirected_bytes_without_forwarding_authentication(self) -> None:
        receipt: dict[str, Any] = {
            "version": "0.1.7",
            "packages": {
                "dotnet": {
                    "files": {"NativeDlm.0.1.7.nupkg": hashlib.sha256(b"package").hexdigest()}
                }
            },
        }
        for content in (b"package", b"conflicting"):
            registry, storage = redirected_connections(content)
            output = io.StringIO()
            with (
                self.subTest(content=content),
                patch.dict("os.environ", {"GH_TOKEN": "private-token"}),
                patch.object(
                    nuget, "package_base", return_value="/brandonh-msft/download/nativedlm/"
                ),
                patch.object(
                    nuget.http.client, "HTTPSConnection", side_effect=[registry, storage]
                ) as factory,
                redirect_stdout(output),
            ):
                if content == b"package":
                    self.assertTrue(nuget.remote(receipt))
                else:
                    with self.assertRaisesRegex(python_release.ReleaseError, "conflicting"):
                        nuget.remote(receipt)
            self.assertEqual(
                [call.args for call in factory.call_args_list],
                [("nuget.pkg.github.com",), ("nugetregistryv2prod.blob.core.windows.net",)],
            )
            self.assertEqual(
                registry.request.call_args.args,
                ("GET", "/brandonh-msft/download/nativedlm/0.1.7/nativedlm.0.1.7.nupkg"),
            )
            self.assertIn("Authorization", registry.request.call_args.kwargs["headers"])
            self.assertEqual(
                storage.request.call_args.args, ("GET", "/private-path?sig=private-signature")
            )
            self.assertEqual(set(storage.request.call_args.kwargs["headers"]), {"User-Agent"})
            self.assertNotIn("private", output.getvalue())
            for connection in (registry, storage):
                connection.request.assert_called_once()
                connection.close.assert_called_once()
                connection.getresponse.return_value.close.assert_called_once()

    def test_untrusted_or_ambiguous_download_redirects_never_reach_storage(self) -> None:
        for locations in (
            [SIGNED_TARGET.replace("https:", "http:")],
            [SIGNED_TARGET.replace("nugetregistryv2prod", "another-account")],
            [SIGNED_TARGET.replace(".net/", ".net.evil.test/")],
            [SIGNED_TARGET.replace("https://", "https://user:password@")],
            [SIGNED_TARGET.replace(".net/", ".net:443/")],
            [SIGNED_TARGET + "#fragment"],
            [SIGNED_TARGET, SIGNED_TARGET],
            [],
        ):
            registry = MagicMock()
            response = registry.getresponse.return_value
            response.status = 302
            response.getheaders.return_value = [("Location", value) for value in locations]
            output = io.StringIO()
            with (
                self.subTest(locations=locations),
                patch.dict("os.environ", {"GH_TOKEN": "private-token"}),
                patch.object(
                    nuget.http.client, "HTTPSConnection", return_value=registry
                ) as factory,
                redirect_stdout(output),
                self.assertRaises(python_release.ReleaseError) as caught,
            ):
                nuget.request(
                    "/brandonh-msft/download/nativedlm/0.1.7/nativedlm.0.1.7.nupkg",
                    allow_storage_redirect=True,
                )
            self.assertEqual(factory.call_count, 1)
            response.read1.assert_not_called()
            self.assertNotIn("private", output.getvalue() + str(caught.exception))

    def test_unexpected_and_second_redirects_or_storage_absence_fail_closed(self) -> None:
        for initial in (False, True):
            for status in (301, 302, 307, 308, 401, 403, 404, 500):
                if initial and status in (302, 404):
                    continue
                registry, storage = redirected_connections(status=status)
                if initial:
                    registry.getresponse.return_value.status = status
                with (
                    self.subTest(initial=initial, status=status),
                    patch.dict("os.environ", {"GH_TOKEN": "private-token"}),
                    patch.object(
                        nuget.http.client, "HTTPSConnection", side_effect=[registry, storage]
                    ) as factory,
                    self.assertRaises(python_release.ReleaseError),
                ):
                    nuget.request(
                        "/brandonh-msft/download/nativedlm/0.1.7/nativedlm.0.1.7.nupkg",
                        missing_ok=True,
                        allow_storage_redirect=True,
                    )
                self.assertEqual(factory.call_count, 1 if initial else 2)
                storage.getresponse.return_value.read1.assert_not_called()
                storage.getresponse.return_value.getheaders.assert_not_called()

    def test_storage_transport_errors_do_not_expose_signed_url_or_token(self) -> None:
        registry, storage = redirected_connections()
        storage.getresponse.side_effect = OSError(SIGNED_TARGET)
        output = io.StringIO()
        with (
            patch.dict("os.environ", {"GH_TOKEN": "private-token"}),
            patch.object(nuget.http.client, "HTTPSConnection", side_effect=[registry, storage]),
            redirect_stdout(output),
            self.assertRaises(python_release.ReleaseError) as caught,
        ):
            nuget.request(
                "/brandonh-msft/download/nativedlm/0.1.7/nativedlm.0.1.7.nupkg",
                allow_storage_redirect=True,
            )
        self.assertNotIn("private", output.getvalue() + str(caught.exception))
