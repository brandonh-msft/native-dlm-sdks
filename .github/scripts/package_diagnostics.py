"""Read the original 0.1.7 packages without changing release state."""

from __future__ import annotations

import base64
import hashlib
import http.client
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

import python_release
import synchronized_release as release
from nuget_release import (
    DOWNLOAD_SECONDS,
    NUGET_STORAGE_HOST,
    read_content,
    redirect_target,
    remaining_timeout,
)

REQUESTS = {
    "npm-metadata": ("npm.pkg.github.com", "/@brandonh-msft%2fnative-dlm", 8_000_000),
    "nuget-index": ("nuget.pkg.github.com", "/brandonh-msft/index.json", 1_000_000),
    "nuget-download": (
        "nuget.pkg.github.com",
        "/brandonh-msft/download/nativedlm/0.1.7/nativedlm.0.1.7.nupkg",
        32_000_000,
    ),
}


class DiagnosticError(RuntimeError):
    """A read-only check could not establish an exact match."""


def request(operation: str) -> bytes:
    host, path, limit = REQUESTS[operation]
    token = os.environ["GH_TOKEN"]
    if not token:
        raise DiagnosticError("The Actions read token is required.")
    authorization = (
        "Basic " + base64.b64encode(f"brandonh-msft:{token}".encode()).decode()
        if operation.startswith("nuget-")
        else f"Bearer {token}"
    )
    headers = {
        "User-Agent": "native-dlm-read-only-diagnostics",
        "Accept": "application/json" if operation != "nuget-download" else "*/*",
    }
    request_headers = headers | {"Authorization": authorization}
    deadline = time.monotonic() + DOWNLOAD_SECONDS
    for hop in range(2):
        label = "nuget-storage-download" if hop else operation
        connection = http.client.HTTPSConnection(host, timeout=remaining_timeout(deadline))
        response = None
        try:
            connection.request("GET", path, headers=request_headers)
            sock = connection.sock
            if sock is not None:
                sock.settimeout(remaining_timeout(deadline))
            response = connection.getresponse()
            remaining_timeout(deadline)
            print(f"operation={label} status={response.status}", flush=True)
            if operation == "nuget-download" and hop == 0 and response.status == 302:
                path = redirect_target(
                    [value for key, value in response.getheaders() if key.lower() == "location"]
                )
                host = NUGET_STORAGE_HOST
                # The signed storage URL authorizes this request, not the GitHub token.
                request_headers = headers
                print(
                    f"operation=nuget-redirect status=validated host={NUGET_STORAGE_HOST}",
                    flush=True,
                )
                continue
            if response.status != 200:
                raise DiagnosticError(
                    "Registry visibility is unconfirmed; do not retry publishing."
                )
            return read_content(response, sock, limit, deadline)
        except (OSError, http.client.HTTPException):
            print(f"operation={label} status=transport-error", flush=True)
            raise DiagnosticError("Registry read failed.") from None
        except python_release.ReleaseError as error:
            raise DiagnosticError(str(error)) from None
        finally:
            if response is not None:
                response.close()
            connection.close()
    raise DiagnosticError("NuGet download exceeded the redirect limit.")


def unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise DiagnosticError("Registry metadata contains duplicate fields.")
        result[key] = value
    return result


def diagnose(package: str, directory: Path) -> None:
    if (
        os.environ.get("GITHUB_REPOSITORY") != release.RECOVERY_REPO
        or os.environ.get("GITHUB_REF") != "refs/heads/main"
        or os.environ.get("GITHUB_EVENT_NAME") != "workflow_dispatch"
    ):
        raise DiagnosticError("Diagnostics require a manual run on the original repository main.")
    if package not in {"npm", "nuget"}:
        raise DiagnosticError("Unsupported diagnostic operation.")
    if (
        hashlib.sha256((directory / "release.json").read_bytes()).hexdigest()
        != release.RECOVERY_RECEIPT_SHA256
    ):
        raise DiagnosticError("Diagnostics require the original 0.1.7 receipt.")
    receipt = release.read_receipt(directory)
    if (
        receipt["version"] != "0.1.7"
        or receipt["source"] != release.SYNC_RELEASE_START
        or receipt["artifact_run"] != release.RECOVERY_RUN
        or receipt["artifact"]
        != release.artifact_name(release.SYNC_RELEASE_START, release.RECOVERY_RUN, 1)
    ):
        raise DiagnosticError("The retained release identity does not match.")
    print("operation=retained-artifact status=sha256-and-integrity-match", flush=True)
    if package == "npm":
        metadata = release.object_value(
            json.loads(request("npm-metadata"), object_pairs_hook=unique_object),
            "Invalid npm package metadata.",
        )
        if release.github_package_version(metadata, receipt) is None:
            raise DiagnosticError("npm version is not visible; do not retry publishing.")
        print("operation=npm-0.1.7 status=present-integrity-match", flush=True)
        return
    # Read the service index for its status, but never trust it to choose a download host.
    request("nuget-index")
    content = request("nuget-download")
    expected = receipt["packages"]["dotnet"]["files"]["NativeDlm.0.1.7.nupkg"]
    if hashlib.sha256(content).hexdigest() != expected:
        raise DiagnosticError("NuGet package SHA-256 does not match the retained receipt.")
    print("operation=nuget-0.1.7 status=present-sha256-match", flush=True)


def main() -> int:
    try:
        if len(sys.argv) != 3:
            raise DiagnosticError("Expected a package and retained artifact directory.")
        diagnose(sys.argv[1], Path(sys.argv[2]))
    except DiagnosticError as error:
        print(f"::error::{error}", file=sys.stderr)
        return 1
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        http.client.HTTPException,
        release.ReleaseError,
        python_release.ReleaseError,
    ):
        print("::error::Diagnostic validation failed; release state is unchanged.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
