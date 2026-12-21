"""Classify historical SDK release inputs and synchronized validation inputs."""

from collections.abc import Iterable
from fnmatch import fnmatchcase

PYTHON_RELEASE_INPUTS = {
    ".editorconfig",
    ".gitignore",
    "LICENSE",
    ".github/workflows/python-ci.yml",
    ".github/workflows/python-publish.yml",
    ".github/scripts/python_changes.py",
    ".github/scripts/python_release.py",
    ".github/scripts/test_python_changes.py",
    ".github/scripts/test_python_release.py",
    ".github/scripts/pyrightconfig.json",
    ".github/scripts/ruff.toml",
}

SYNCHRONIZATION_INPUTS = {
    ".github/scripts/ci_sources.py",
    ".github/scripts/test_ci_sources.py",
    ".github/workflows/synchronized-publish.yml",
    ".github/scripts/release_changes.py",
    ".github/scripts/synchronized_release.py",
    ".github/scripts/test_synchronized_release.py",
    ".github/scripts/typescript_changes.py",
    ".github/scripts/test_typescript_changes.py",
    ".github/scripts/nuget_release.py",
    ".github/scripts/test_nuget_release.py",
}

DOTNET_RELEASE_INPUTS = {
    ".github/workflows/dotnet-ci.yml",
    ".github/scripts/dotnet_changes.py",
    ".github/scripts/test_dotnet_changes.py",
    ".github/scripts/dotnet_release_plan.py",
    ".github/scripts/test_dotnet_release_plan.py",
}

TYPESCRIPT_RELEASE_WORKFLOWS = {
    ".github/workflows/typescript-ci.yml",
    ".github/workflows/typescript-publish.yml",
}

DIAGNOSTIC_INPUTS = {
    ".github/scripts/package_badges.py",
    ".github/scripts/test_package_badges.py",
    ".github/scripts/package_diagnostics.py",
    ".github/scripts/test_package_diagnostics.py",
    ".github/workflows/package-badges.yml",
    ".github/workflows/npm-diagnostics.yml",
    ".github/workflows/nuget-diagnostics.yml",
}


def python_release_eligible(paths: Iterable[str]) -> bool:
    return any(
        path.startswith("python/")
        or path in PYTHON_RELEASE_INPUTS
        or path in SYNCHRONIZATION_INPUTS
        for path in paths
    )


def typescript_release_eligible(paths: Iterable[str]) -> bool:
    return any(
        path.startswith("typescript/")
        or path in TYPESCRIPT_RELEASE_WORKFLOWS
        or (
            path not in SYNCHRONIZATION_INPUTS
            and (
                fnmatchcase(path, ".github/scripts/typescript_*")
                or fnmatchcase(path, ".github/scripts/test_typescript_*")
            )
        )
        for path in paths
    )


def needs_sdk_checks(paths: Iterable[str]) -> bool:
    values = tuple(paths)
    return (
        python_release_eligible(values)
        or typescript_release_eligible(values)
        or dotnet_release_eligible(values)
        or any(path in SYNCHRONIZATION_INPUTS | DIAGNOSTIC_INPUTS for path in values)
    )


def dotnet_release_eligible(paths: Iterable[str]) -> bool:
    return any(
        path.startswith("dotnet/")
        or path in DOTNET_RELEASE_INPUTS
        or path in SYNCHRONIZATION_INPUTS
        or path in {".editorconfig", ".gitignore", "LICENSE"}
        for path in paths
    )
