"""Verify GitHub NuGet packages with one credential-free storage redirect."""

from __future__ import annotations

import base64
import hashlib
import http.client
import json
import os
import re
import time
from typing import TYPE_CHECKING, Any, cast
from urllib.parse import urlsplit

import python_release

if TYPE_CHECKING:
    import socket

OWNER = "brandonh-msft"
PACKAGE = "NativeDlm"
HOST = "nuget.pkg.github.com"
SOURCE = f"https://{HOST}/{OWNER}/index.json"
LIMIT = 32_000_000
NUGET_STORAGE_HOST = "nugetregistryv2prod.blob.core.windows.net"
REQUEST_SECONDS = 30
DOWNLOAD_SECONDS = 60


def redirect_target(locations: list[str]) -> str:
    if len(locations) != 1:
        raise python_release.ReleaseError("NuGet download must have exactly one redirect target.")
    location = locations[0]
    if (
        not location
        or len(location) > 8192
        or "\\" in location
        or "#" in location
        or any(ord(char) <= 32 or ord(char) >= 127 for char in location)
    ):
        raise python_release.ReleaseError("NuGet download returned an invalid redirect target.")
    try:
        target = urlsplit(location)
    except ValueError:
        raise python_release.ReleaseError(
            "NuGet download returned an invalid redirect target."
        ) from None
    hostname = target.hostname or ""
    if len(hostname) <= 253 and re.fullmatch(
        r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
        r"(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+",
        hostname,
    ):
        print(f"operation=nuget-redirect status=observed host={hostname}", flush=True)
    if (
        target.scheme != "https"
        or target.netloc != NUGET_STORAGE_HOST
        or not target.path.startswith("/")
        or target.path.startswith("//")
    ):
        raise python_release.ReleaseError("NuGet download returned an untrusted redirect target.")
    return target.path + ("?" + target.query if target.query else "")


def remaining_timeout(deadline: float) -> float:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise python_release.ReleaseError("Registry download exceeded its time limit.")
    return min(REQUEST_SECONDS, remaining)


def read_content(
    response: http.client.HTTPResponse, sock: socket.socket | None, limit: int, deadline: float
) -> bytes:
    chunks: list[bytes] = []
    size = 0
    while True:
        timeout = remaining_timeout(deadline)
        if sock is not None and sock.fileno() != -1:
            sock.settimeout(timeout)
        chunk = response.read1(min(65536, limit + 1 - size))
        remaining_timeout(deadline)
        if not chunk:
            return b"".join(chunks)
        size += len(chunk)
        if size > limit:
            raise python_release.ReleaseError("Registry response exceeds the safe size.")
        chunks.append(chunk)


def request(
    path: str, *, missing_ok: bool = False, limit: int = LIMIT, allow_storage_redirect: bool = False
) -> bytes | None:
    python_release.require(
        path.startswith(f"/{OWNER}/") and not path.startswith("//") and "?" not in path,
        "Invalid GitHub NuGet feed path.",
    )
    authorization = base64.b64encode(f"{OWNER}:{os.environ['GH_TOKEN']}".encode()).decode()
    headers = {
        "User-Agent": "native-dlm-synchronized-release",
        "Authorization": f"Basic {authorization}",
    }
    host = HOST
    deadline = time.monotonic() + DOWNLOAD_SECONDS
    for hop in range(2):
        connection = http.client.HTTPSConnection(host, timeout=remaining_timeout(deadline))
        response = None
        try:
            connection.request("GET", path, headers=headers)
            sock = connection.sock
            if sock is not None:
                sock.settimeout(remaining_timeout(deadline))
            response = connection.getresponse()
            remaining_timeout(deadline)
            if missing_ok and hop == 0 and response.status == 404:
                return None
            if allow_storage_redirect and hop == 0 and response.status == 302:
                path = redirect_target(
                    [value for key, value in response.getheaders() if key.lower() == "location"]
                )
                host = NUGET_STORAGE_HOST
                headers = {"User-Agent": "native-dlm-synchronized-release"}
                continue
            python_release.require(
                response.status == 200,
                f"GitHub NuGet request failed with HTTP status {response.status}.",
            )
            return read_content(response, sock, limit, deadline)
        except (OSError, http.client.HTTPException):
            raise python_release.ReleaseError("GitHub NuGet request failed.") from None
        finally:
            if response is not None:
                response.close()
            connection.close()
    raise python_release.ReleaseError("NuGet download exceeded the redirect limit.")


def package_base() -> str:
    content = request(f"/{OWNER}/index.json", limit=1_000_000)
    index = cast("dict[str, Any]", json.loads(content or b""))
    python_release.require(type(index) is dict, "Invalid GitHub NuGet service index.")
    resources = index.get("resources")
    python_release.require(type(resources) is list, "Invalid GitHub NuGet service resources.")
    matches = [
        cast("dict[str, Any]", resource).get("@id")
        for resource in cast("list[Any]", resources)
        if type(resource) is dict
        and cast("dict[str, Any]", resource).get("@type") == "PackageBaseAddress/3.0.0"
    ]
    python_release.require(
        len(matches) == 1 and type(matches[0]) is str,
        "GitHub NuGet feed omitted its package download endpoint.",
    )
    endpoint = urlsplit(cast("str", matches[0]))
    python_release.require(
        endpoint.scheme == "https"
        and endpoint.netloc == HOST
        and endpoint.path.startswith(f"/{OWNER}/")
        and all(part not in {".", ".."} for part in endpoint.path.split("/"))
        and "%" not in endpoint.path
        and not endpoint.query
        and not endpoint.fragment,
        "GitHub NuGet feed returned an unexpected download endpoint.",
    )
    return endpoint.path.rstrip("/") + f"/{PACKAGE.lower()}/"


def versions() -> set[str]:
    content = request(package_base() + "index.json", missing_ok=True, limit=1_000_000)
    if content is None:
        return set()
    metadata = cast("dict[str, Any]", json.loads(content))
    python_release.require(
        type(metadata) is dict and type(metadata.get("versions")) is list,
        "Invalid GitHub NuGet version inventory.",
    )
    values = cast("list[Any]", metadata["versions"])
    python_release.require(
        all(type(value) is str for value in values) and len(values) == len(set(values)),
        "Invalid GitHub NuGet version inventory.",
    )
    for value in values:
        python_release.version_tuple(value)
    return set(values)


def remote(receipt: dict[str, Any]) -> bool:
    if "dotnet" not in receipt["packages"]:
        return True
    version = receipt["version"]
    python_release.version_tuple(version)
    filename = f"{PACKAGE}.{version}.nupkg"
    content = request(
        package_base() + f"{version}/{filename.lower()}",
        missing_ok=True,
        allow_storage_redirect=True,
    )
    if content is None:
        return False
    expected = receipt["packages"]["dotnet"]["files"][filename]
    python_release.require(
        hashlib.sha256(content).hexdigest() == expected,
        "GitHub NuGet contains a conflicting synchronized release.",
    )
    return True
