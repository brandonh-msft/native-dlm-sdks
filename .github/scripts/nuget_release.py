"""Verify the approved GitHub Packages NuGet feed without following redirects."""

from __future__ import annotations

import base64
import hashlib
import http.client
import json
import os
from typing import Any
from urllib.parse import urlsplit

import python_release

OWNER = "brandonh-msft"
PACKAGE = "NativeDlm"
HOST = "nuget.pkg.github.com"
SOURCE = f"https://{HOST}/{OWNER}/index.json"
LIMIT = 32_000_000


def request(path: str, *, missing_ok: bool = False, limit: int = LIMIT) -> bytes | None:
    python_release.require(
        path.startswith(f"/{OWNER}/") and not path.startswith("//") and "?" not in path,
        "Invalid GitHub NuGet feed path.",
    )
    authorization = base64.b64encode(f"{OWNER}:{os.environ['GH_TOKEN']}".encode()).decode()
    connection = http.client.HTTPSConnection(HOST, timeout=30)
    try:
        connection.request(
            "GET",
            path,
            headers={
                "User-Agent": "native-dlm-synchronized-release",
                "Authorization": f"Basic {authorization}",
            },
        )
        response = connection.getresponse()
        if missing_ok and response.status == 404:
            return None
        python_release.require(200 <= response.status < 300, "GitHub NuGet feed request failed.")
        content = response.read(limit + 1)
        python_release.require(len(content) <= limit, "GitHub NuGet response exceeds the limit.")
        return content
    finally:
        connection.close()


def package_base() -> str:
    content = request(f"/{OWNER}/index.json", limit=1_000_000)
    index = json.loads(content or b"")
    python_release.require(type(index) is dict, "Invalid GitHub NuGet service index.")
    resources = index.get("resources")
    python_release.require(type(resources) is list, "Invalid GitHub NuGet service resources.")
    matches = [
        resource.get("@id")
        for resource in resources
        if type(resource) is dict and resource.get("@type") == "PackageBaseAddress/3.0.0"
    ]
    python_release.require(
        len(matches) == 1 and type(matches[0]) is str,
        "GitHub NuGet feed omitted its package download endpoint.",
    )
    endpoint = urlsplit(matches[0])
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
    metadata = json.loads(content)
    python_release.require(
        type(metadata) is dict and type(metadata.get("versions")) is list,
        "Invalid GitHub NuGet version inventory.",
    )
    values = metadata["versions"]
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
    content = request(package_base() + f"{version}/{filename.lower()}", missing_ok=True)
    if content is None:
        return False
    expected = receipt["packages"]["dotnet"]["files"][filename]
    python_release.require(
        hashlib.sha256(content).hexdigest() == expected,
        "GitHub NuGet contains a conflicting synchronized release.",
    )
    return True
