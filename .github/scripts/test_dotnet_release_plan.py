"""Verify shared version selection without registry access."""

# ruff: noqa: PT009, PT027

import tempfile
import unittest
import zipfile
from pathlib import Path

import dotnet_release_plan
import synchronized_release


class SharedVersionTests(unittest.TestCase):
    def test_prepare_applies_exact_version_and_rejects_stale_source(self) -> None:
        with tempfile.TemporaryDirectory() as root:
            project = Path(root) / "NativeDlm.csproj"
            original = (
                "<Project><PropertyGroup><PackageId>NativeDlm</PackageId>"
                "<Version>0.1.0</Version></PropertyGroup></Project>"
            )
            project.write_text(original, encoding="utf-8")
            with self.assertRaises(synchronized_release.ReleaseError):
                dotnet_release_plan.prepare(project, "0.1.1", "0.2.0")
            self.assertEqual(project.read_text(encoding="utf-8"), original)
            dotnet_release_plan.prepare(project, "0.1.0", "0.2.0")
            self.assertEqual(dotnet_release_plan.dotnet_source_version(project), "0.2.0")

    def test_reads_all_source_manifests(self) -> None:
        versions = dotnet_release_plan.source_versions(Path(__file__).parents[2])
        self.assertEqual(set(versions), set(dotnet_release_plan.PACKAGES))
        for value in versions.values():
            synchronized_release.version_tuple(value)

    def test_any_sdk_change_uses_one_next_version(self) -> None:
        versions = dict.fromkeys(dotnet_release_plan.PACKAGES, "0.1.0")
        for changed in dotnet_release_plan.PACKAGES:
            eligible = {name: name == changed for name in dotnet_release_plan.PACKAGES}
            with self.subTest(changed=changed):
                self.assertEqual(
                    dotnet_release_plan.plan_version(eligible, versions, versions, ["0.1.4"]),
                    "0.1.5",
                )

    def test_explicit_version_and_conflicts(self) -> None:
        versions = dict.fromkeys(dotnet_release_plan.PACKAGES, "0.1.0")
        eligible = {"python": False, "typescript": False, "dotnet": True}
        self.assertEqual(
            dotnet_release_plan.plan_version(
                eligible, versions | {"dotnet": "0.2.0"}, versions, []
            ),
            "0.2.0",
        )
        with self.assertRaises(synchronized_release.ReleaseError):
            dotnet_release_plan.plan_version(
                eligible, versions | {"dotnet": "0.2.0", "python": "0.3.0"}, versions, []
            )
        with self.assertRaises(synchronized_release.ReleaseError):
            dotnet_release_plan.plan_version(eligible, versions | {"dotnet": "0.0.1"}, versions, [])

    def test_missing_package_and_noop(self) -> None:
        versions = dict.fromkeys(dotnet_release_plan.PACKAGES, "0.1.0")
        eligible = dict.fromkeys(dotnet_release_plan.PACKAGES, False)
        self.assertIsNone(dotnet_release_plan.plan_version(eligible, versions, versions, []))
        with self.assertRaises(synchronized_release.ReleaseError):
            dotnet_release_plan.plan_version({"python": True}, versions, versions, [])

    def test_pack_rejects_mismatched_metadata(self) -> None:
        project = Path(__file__).parents[2] / "dotnet" / "src" / "NativeDlm" / "NativeDlm.csproj"
        version = dotnet_release_plan.parse_metadata(project.read_bytes()).findtext(
            "./PropertyGroup/Version"
        )
        with tempfile.TemporaryDirectory() as directory:
            package = Path(directory) / f"NativeDlm.{version}.nupkg"
            with zipfile.ZipFile(package, "w") as archive:
                archive.writestr(
                    "NativeDlm.nuspec",
                    "<package><metadata><id>NativeDlm</id><version>9.9.9</version>"
                    "</metadata></package>",
                )
                archive.writestr("lib/net10.0/NativeDlm.dll", b"fixture")
                archive.writestr("lib/net10.0/NativeDlm.xml", b"fixture")
            with self.assertRaisesRegex(synchronized_release.ReleaseError, "source version"):
                dotnet_release_plan.verify_package(project, package)
