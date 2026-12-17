"""Registry-independent shared version planning for the three SDK packages."""

from __future__ import annotations

import json
import sys
import tomllib
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import TYPE_CHECKING

import synchronized_release

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

PACKAGES = synchronized_release.PACKAGES


def plan_version(
    eligible: Mapping[str, bool],
    current: Mapping[str, str],
    previous: Mapping[str, str],
    released_versions: Sequence[str],
) -> str | None:
    """Choose one version for all SDKs without contacting any registry."""
    synchronized_release.require(
        set(eligible) == set(PACKAGES) and all(type(value) is bool for value in eligible.values()),
        "Invalid SDK release eligibility.",
    )
    if not any(eligible.values()):
        return None
    return synchronized_release.assign_version(PACKAGES, current, previous, released_versions)


def source_versions(root: Path) -> dict[str, str]:
    """Read the three source manifest versions without contacting package registries."""
    python_project = tomllib.loads((root / "python" / "pyproject.toml").read_text(encoding="utf-8"))
    typescript_project = json.loads(
        (root / "typescript" / "package.json").read_text(encoding="utf-8")
    )
    dotnet_project = root / "dotnet" / "src" / "NativeDlm" / "NativeDlm.csproj"
    return {
        "python": synchronized_release.string_value(
            python_project["project"]["version"], "Invalid Python source version."
        ),
        "typescript": synchronized_release.string_value(
            typescript_project["version"], "Invalid TypeScript source version."
        ),
        "dotnet": dotnet_source_version(dotnet_project),
    }


def dotnet_source_version(project: Path) -> str:
    manifest = parse_metadata(project.read_bytes())
    name = manifest.findtext("./PropertyGroup/PackageId")
    version = manifest.findtext("./PropertyGroup/Version")
    if name != "NativeDlm" or version is None:
        raise synchronized_release.ReleaseError("Invalid .NET manifest.")
    synchronized_release.version_tuple(version)
    return version


def prepare(project: Path, expected: str, assigned: str) -> None:
    """Apply the shared version only after checking the tested source version."""
    synchronized_release.version_tuple(assigned)
    synchronized_release.require(
        dotnet_source_version(project) == expected, ".NET source version changed after planning."
    )
    text = project.read_text(encoding="utf-8")
    marker = f"<Version>{expected}</Version>"
    synchronized_release.require(text.count(marker) == 1, "Ambiguous .NET source version.")
    project.write_text(text.replace(marker, f"<Version>{assigned}</Version>", 1), encoding="utf-8")


def verify_package(project: Path, package: Path) -> None:
    """Verify the package identity, version, framework and dependencies."""
    version = dotnet_source_version(project)
    synchronized_release.require(
        package.name == f"NativeDlm.{version}.nupkg", "Invalid NuGet archive name."
    )
    with zipfile.ZipFile(package) as archive:
        with archive.open("NativeDlm.nuspec") as stream:
            nuspec = parse_metadata(stream.read(64_001))
        metadata = nuspec.find("{*}metadata")
        synchronized_release.require(
            metadata is not None
            and metadata.findtext("{*}id") == "NativeDlm"
            and metadata.findtext("{*}version") == version
            and not metadata.findall(".//{*}dependency")
            and sorted(path for path in archive.namelist() if path.startswith("lib/"))
            == ["lib/net10.0/NativeDlm.dll", "lib/net10.0/NativeDlm.xml"],
            "NuGet archive must match the source version and contain only the .NET 10 SDK.",
        )


def parse_metadata(data: bytes) -> ET.Element:
    text = data.decode("utf-8-sig")
    synchronized_release.require(
        len(data) <= 64_000 and "<!DOCTYPE" not in text, "Invalid .NET package metadata."
    )
    return ET.fromstring(text)  # noqa: S314 -- bounded UTF-8 input without a document type


if __name__ == "__main__":
    if sys.argv[1] == "prepare":
        prepare(Path(sys.argv[2]), sys.argv[3], sys.argv[4])
    else:
        verify_package(Path(sys.argv[1]), Path(sys.argv[2]))
