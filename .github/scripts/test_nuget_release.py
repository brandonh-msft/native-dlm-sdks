# ruff: noqa: PT009, PT027

import base64
import hashlib
import json
import unittest
from typing import Any
from unittest.mock import patch

import nuget_release as nuget
import python_release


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
            for content, expected in (
                (None, set()),
                (b'{"versions":["0.1.1","0.1.2"]}', {"0.1.1", "0.1.2"}),
            ):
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

    def test_authenticated_requests_never_follow_redirects_or_hide_auth_errors(self) -> None:
        for status in (200, 302, 401, 403, 404, 500):
            for missing_ok in (True, False):
                with (
                    self.subTest(status=status, missing_ok=missing_ok),
                    patch.dict("os.environ", {"GH_TOKEN": "private-token"}),
                    patch.object(nuget.http.client, "HTTPSConnection") as factory,
                ):
                    connection = factory.return_value
                    connection.getresponse.return_value.status = status
                    connection.getresponse.return_value.read.return_value = b"data"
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
            response.read.return_value = b"12345"
            nuget.request("/brandonh-msft/index.json", limit=4)
