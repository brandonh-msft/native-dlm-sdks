"""Coordinate immutable, same-version releases for every supported SDK."""

from __future__ import annotations

import base64
import hashlib
import http.client
import json
import os
import re
import sys
import time
import tomllib
import xml.etree.ElementTree as ET
from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import ci_sources
import nuget_release
import python_release
import typescript_release

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

PROJECT = "native-dlm"
NPM_PACKAGE = "@brandonh-msft/native-dlm"
NPM_TARBALL_PREFIX = NPM_PACKAGE.removeprefix("@").replace("/", "-")
TAG_PREFIX = "synchronized-v"
NPM_ATTEMPT_PREFIX = "synchronized-npm-attempt-v"
BASE_VERSION = (0, 1, 0)
# First eligible synchronized release source, after the Node 22 support change.
SYNC_RELEASE_START = "624f2378f439a6bd431203801fde538227aa28fa"
RECOVERY_REPO = "brandonh-msft/native-dlm-sdks"
RECOVERY_RUN = 50224793010
RECOVERY_ARTIFACT_ID = 17194064479
RECOVERY_WORKFLOW_SHA = "dc12aff99bbd4e8144c07311d1e9bafa3ff625e6"
RECOVERY_ARTIFACT_DIGEST = "sha256:99d8aad0f29f6ef4898f0fd1c629c9bb6941dd45ce076ea6837fd88444d5d7e8"
RECOVERY_RECEIPT_SHA256 = "691a4131c365971e1ec49601acdd2294c0200a3141b533e34a1d4fae17bd203f"
LEGACY_PACKAGES = ("python", "typescript")
PACKAGES = (*LEGACY_PACKAGES, "dotnet")
WORKFLOWS = {
    "python": (".github/workflows/python-ci.yml", "Python checks", "Python release eligible"),
    "typescript": (
        ".github/workflows/typescript-ci.yml",
        "TypeScript checks",
        "TypeScript release eligible",
    ),
    "dotnet": (".github/workflows/dotnet-ci.yml", ".NET checks", ".NET release eligible"),
}


class ReleaseError(RuntimeError):
    """The synchronized release cannot proceed safely."""


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ReleaseError(message)


def object_value(value: object, message: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ReleaseError(message)
    return cast("dict[str, Any]", value)


def string_value(value: object, message: str) -> str:
    if type(value) is not str:
        raise ReleaseError(message)
    return value


def version_tuple(value: str) -> tuple[int, int, int]:
    require(
        bool(re.fullmatch(r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)", value)),
        "Only three-part stable release versions are supported.",
    )
    major, minor, patch = (int(part) for part in value.split("."))
    return major, minor, patch


def artifact_name(source: str, run_id: int, attempt: int) -> str:
    require(
        bool(re.fullmatch(r"[a-f0-9]{40}", source))
        and type(run_id) is int
        and run_id > 0
        and type(attempt) is int
        and attempt > 0,
        "Invalid synchronized artifact identity.",
    )
    return f"synchronized-release-{source}-{run_id}-{attempt}"


def receipt_packages(receipt: dict[str, Any]) -> tuple[str, ...]:
    schema = receipt.get("schema")
    require(type(schema) is int and schema in {1, 2}, "Invalid synchronized record schema.")
    return LEGACY_PACKAGES if schema == 1 else PACKAGES


def validate_receipt(receipt: dict[str, Any]) -> None:
    packages = receipt_packages(receipt)
    require(
        set(receipt)
        == {
            "schema",
            "project",
            "version",
            "source",
            "artifact_run",
            "artifact",
            "ci_runs",
            "packages",
        }
        and type(receipt.get("schema")) is int
        and receipt.get("schema") in {1, 2}
        and type(receipt.get("project")) is str
        and receipt.get("project") == PROJECT,
        "Invalid synchronized release record.",
    )
    release_version = receipt.get("version")
    source = receipt.get("source")
    require(type(release_version) is str, "Invalid synchronized release version.")
    require(type(source) is str, "Invalid synchronized release source.")
    release_version = cast("str", release_version)
    source = cast("str", source)
    assigned = version_tuple(release_version)
    require(
        bool(re.fullmatch(r"[a-f0-9]{40}", source)),
        "Invalid synchronized release source.",
    )
    artifact_run = receipt.get("artifact_run")
    require(
        type(artifact_run) is int and artifact_run > 0,
        "Invalid synchronized artifact run.",
    )
    artifact_run = cast("int", artifact_run)
    artifact = receipt.get("artifact")
    require(
        type(artifact) is str
        and bool(
            re.fullmatch(rf"synchronized-release-{source}-{artifact_run}(?:-[1-9]\d*)?", artifact)
        ),
        "Invalid synchronized artifact name.",
    )
    ci_runs_value = receipt.get("ci_runs")
    require(
        type(ci_runs_value) is dict and set(cast("dict[str, Any]", ci_runs_value)) == set(packages),
        "Invalid synchronized CI run inventory.",
    )
    ci_runs = cast("dict[str, Any]", ci_runs_value)
    for package in packages:
        run_value = ci_runs[package]
        require(
            type(run_value) is dict,
            "Invalid synchronized CI run.",
        )
        run = cast("dict[str, Any]", run_value)
        run_id = run.get("id")
        attempt = run.get("attempt")
        require(
            set(run) == {"id", "attempt"}
            and type(run_id) is int
            and run_id > 0
            and type(attempt) is int
            and attempt > 0,
            "Invalid synchronized CI run.",
        )
    package_records_value = receipt.get("packages")
    require(
        type(package_records_value) is dict
        and set(cast("dict[str, Any]", package_records_value)) == set(packages),
        "A synchronized release must contain every supported package.",
    )
    package_records = cast("dict[str, Any]", package_records_value)
    python_record_value = package_records["python"]
    typescript_record_value = package_records["typescript"]
    require(
        type(python_record_value) is dict and type(typescript_record_value) is dict,
        "Invalid synchronized package record.",
    )
    python_record = cast("dict[str, Any]", python_record_value)
    typescript_record = cast("dict[str, Any]", typescript_record_value)
    require(
        set(python_record) == {"files"}
        and set(typescript_record) == {"files", "name", "integrity"},
        "Invalid synchronized package record fields.",
    )
    python_files_value = python_record.get("files")
    require(type(python_files_value) is dict, "Invalid synchronized Python file list.")
    python_files = cast("dict[str, Any]", python_files_value)
    require(
        set(python_files)
        == {
            f"native_dlm-{release_version}-py3-none-any.whl",
            f"native_dlm-{release_version}.tar.gz",
        },
        "Synchronized Python release must contain exactly one wheel and sdist.",
    )
    require(
        all(
            type(digest) is str and re.fullmatch(r"[a-f0-9]{64}", digest)
            for digest in python_files.values()
        ),
        "Invalid synchronized Python artifact hashes.",
    )
    require(
        typescript_record.get("name") == NPM_PACKAGE
        and type(typescript_record.get("files")) is dict
        and set(cast("dict[str, Any]", typescript_record["files"]))
        == {f"{NPM_TARBALL_PREFIX}-{release_version}.tgz"}
        and type(typescript_record.get("integrity")) is str
        and bool(re.fullmatch(r"sha512-[A-Za-z0-9+/]{86}==", typescript_record["integrity"])),
        "Invalid synchronized TypeScript package record.",
    )
    require(
        all(
            type(digest) is str and re.fullmatch(r"[a-f0-9]{64}", digest)
            for digest in cast("dict[str, Any]", typescript_record["files"]).values()
        ),
        "Invalid synchronized TypeScript artifact hash.",
    )
    if "dotnet" in packages:
        dotnet = object_value(package_records.get("dotnet"), "Invalid NuGet package record.")
        files = object_value(dotnet.get("files"), "Invalid NuGet file inventory.")
        require(
            set(dotnet) == {"name", "files"}
            and dotnet.get("name") == nuget_release.PACKAGE
            and set(files) == {f"{nuget_release.PACKAGE}.{release_version}.nupkg"}
            and all(
                type(value) is str and re.fullmatch(r"[a-f0-9]{64}", value)
                for value in files.values()
            ),
            "Invalid synchronized NuGet package record.",
        )
    require(assigned >= BASE_VERSION, "Release version is below the supported baseline.")


def plan_packages(
    eligible: dict[str, bool],
    source: str,
    python_records: list[dict[str, Any]],
    typescript_records: list[dict[str, Any]],
    synchronized_records: list[dict[str, Any]],
    source_versions: dict[str, str] | None = None,
    previous_versions: dict[str, str] | None = None,
) -> dict[str, Any] | None:
    """Assign one shared version when any SDK changed."""
    require(
        set(eligible) == set(PACKAGES),
        "Release eligibility must cover every supported SDK.",
    )
    require(
        all(type(value) is bool for value in eligible.values()),
        "Invalid SDK release eligibility.",
    )
    if not any(eligible.values()):
        return None
    require(bool(re.fullmatch(r"[a-f0-9]{40}", source)), "Invalid tested source SHA.")
    existing = [item for item in synchronized_records if item["source"] == source]
    require(len(existing) <= 1, "Duplicate synchronized release sources.")
    if existing:
        item = existing[0]
        validate_receipt(item)
        return item
    baseline = ".".join(str(part) for part in BASE_VERSION)
    if source_versions is None:
        source_versions = dict.fromkeys(PACKAGES, baseline)
    if previous_versions is None:
        previous_versions = dict.fromkeys(PACKAGES, baseline)
    assigned = assign_version(
        PACKAGES,
        source_versions,
        previous_versions,
        (item["version"] for item in [*python_records, *typescript_records, *synchronized_records]),
    )
    return {
        "version": assigned,
        "source": source,
        "packages": {package: {"version": assigned} for package in PACKAGES},
    }


def assign_version(
    packages: tuple[str, ...],
    current: Mapping[str, str],
    previous: Mapping[str, str],
    released_versions: Iterable[str],
) -> str:
    """Assign one version from source manifests and already-used versions."""
    require(
        set(current) == set(packages) and set(previous) == set(packages),
        "Manifest versions must cover every supported SDK.",
    )
    latest = max((version_tuple(version) for version in released_versions), default=BASE_VERSION)
    current_versions = {name: version_tuple(current[name]) for name in packages}
    old_versions = {name: version_tuple(previous[name]) for name in packages}
    require(
        all(current_versions[name] >= old_versions[name] for name in packages),
        "A source package version was downgraded.",
    )
    requested = {
        current_versions[name] for name in packages if current_versions[name] != old_versions[name]
    }
    require(len(requested) <= 1, "Source manifests request incompatible versions.")
    if requested:
        selected = next(iter(requested))
        require(
            selected > latest, "Requested source version is already used or below release history."
        )
    else:
        selected = (latest[0], latest[1], latest[2] + 1)
    return ".".join(str(part) for part in selected)


def github(path: str, payload: dict[str, Any] | None = None) -> dict[str, Any] | list[Any] | None:
    return python_release.github(path, payload)


def github_tag_write(path: str, payload: dict[str, Any]) -> dict[str, Any] | list[Any] | None:
    token = os.environ.get("RELEASE_APP_TOKEN")
    if not token:
        return github(path, payload)
    original = os.environ["GH_TOKEN"]
    try:
        os.environ["GH_TOKEN"] = token
        return github(path, payload)
    finally:
        os.environ["GH_TOKEN"] = original


def source_versions(repo: str, source: str, packages: tuple[str, ...] = PACKAGES) -> dict[str, str]:
    require(bool(re.fullmatch(r"[a-f0-9]{40}", source)), "Invalid manifest source SHA.")
    contents: dict[str, str] = {}
    for package, path in (
        ("python", "python/pyproject.toml"),
        ("typescript", "typescript/package.json"),
        ("dotnet", "dotnet/src/NativeDlm/NativeDlm.csproj"),
    ):
        if package not in packages:
            continue
        response = object_value(
            github(f"repos/{repo}/contents/{path}?ref={source}"),
            "Invalid source manifest response.",
        )
        require(
            response.get("type") == "file"
            and response.get("encoding") == "base64"
            and type(response.get("size")) is int
            and 0 < response["size"] <= 1_000_000,
            "Invalid source manifest metadata.",
        )
        encoded = string_value(response.get("content"), "Invalid source manifest content.")
        data = base64.b64decode("".join(encoded.split()), validate=True)
        require(len(data) == response["size"], "Source manifest size does not match metadata.")
        contents[package] = data.decode("utf-8")
    python_project = object_value(
        tomllib.loads(contents["python"]).get("project"), "Invalid Python source manifest."
    )
    typescript_project = object_value(
        json.loads(contents["typescript"]), "Invalid TypeScript source manifest."
    )
    require(
        python_project.get("name") == PROJECT and typescript_project.get("name") == NPM_PACKAGE,
        "Source package names do not match supported packages.",
    )
    versions = {
        "python": string_value(python_project.get("version"), "Invalid Python source version."),
        "typescript": string_value(
            typescript_project.get("version"), "Invalid TypeScript source version."
        ),
    }
    if "dotnet" in packages:
        text = contents["dotnet"]
        require(
            len(text.encode("utf-8")) <= 64_000 and "<!DOCTYPE" not in text,
            "Invalid .NET source manifest.",
        )
        manifest = ET.fromstring(text)  # noqa: S314 -- bounded UTF-8 input without a document type
        require(
            manifest.findtext("./PropertyGroup/PackageId") == nuget_release.PACKAGE,
            "Invalid .NET source package name.",
        )
        versions["dotnet"] = string_value(
            manifest.findtext("./PropertyGroup/Version"), "Invalid .NET source version."
        )
    return versions


def github_package_request(path: str) -> dict[str, Any] | None:
    headers = {
        "User-Agent": "native-dlm-synchronized-release",
        "Accept": "application/vnd.npm.install-v1+json",
        "Authorization": f"Bearer {os.environ['GH_TOKEN']}",
    }
    connection = http.client.HTTPSConnection("npm.pkg.github.com", timeout=30)
    try:
        connection.request("GET", path, headers=headers)
        response = connection.getresponse()
        if response.status == 404:
            return None
        require(
            200 <= response.status < 300,
            f"GitHub Packages metadata request failed with HTTP status {response.status}.",
        )
        body = response.read(8_000_001)
        require(len(body) <= 8_000_000, "GitHub Packages metadata exceeds the safe inventory size.")
        value = json.loads(body)
        require(type(value) is dict, "Invalid GitHub Packages metadata.")
        return value
    finally:
        connection.close()


def github_package_metadata() -> dict[str, Any] | None:
    return github_package_request("/@brandonh-msft%2fnative-dlm")


def output(values: dict[str, Any]) -> None:
    with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as file:
        file.writelines(f"{key}={value}\n" for key, value in values.items())


def valid_run(run: dict[str, Any], repo: str, path: str) -> bool:
    return (
        run.get("path") == path
        and run.get("event") == "push"
        and run.get("head_branch") == "main"
        and isinstance(run.get("head_repository"), dict)
        and run["head_repository"].get("full_name") == repo
        and bool(re.fullmatch(r"[a-f0-9]{40}", str(run.get("head_sha", ""))))
    )


def trigger_context() -> tuple[str, dict[str, Any]]:
    repo = os.environ["GITHUB_REPOSITORY"]
    require(bool(re.fullmatch(r"[\w.-]+/[\w.-]+", repo)), "Invalid repository identity.")
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))
    if os.environ["GITHUB_EVENT_NAME"] == "schedule":
        require(os.environ["GITHUB_REF"] == "refs/heads/main", "Scheduled releases require main.")
        return repo, {"automatic": True}
    if os.environ["GITHUB_EVENT_NAME"] == "workflow_dispatch":
        require(os.environ["GITHUB_REF"] == "refs/heads/main", "Manual releases require main.")
        inputs = event.get("inputs")
        require(type(inputs) is dict, "Invalid manual release inputs.")
        source = inputs.get("source_sha")
        require(
            type(source) is str and bool(re.fullmatch(r"[a-f0-9]{40}", source)),
            "Manual releases require a full lowercase source SHA.",
        )
        recovery = inputs.get("recover_0_1_7", "false")
        require(
            type(recovery) is str and recovery in {"true", "false"}, "Invalid recovery selection."
        )
        if recovery == "true":
            require(
                repo == RECOVERY_REPO and source == SYNC_RELEASE_START,
                "The 0.1.7 recovery requires the original repository and source.",
            )
            return repo, {"head_sha": source, "recovery": True}
        return repo, {"head_sha": source}
    require(os.environ["GITHUB_EVENT_NAME"] == "workflow_run", "Invalid release trigger.")
    run = event.get("workflow_run")
    require(type(run) is dict, "Invalid release trigger.")
    require(
        run.get("conclusion") == "success" and valid_run(run, repo, str(run.get("path", ""))),
        "Only successful main-push SDK CI from this repository can release.",
    )
    require(run["path"] in {item[0] for item in WORKFLOWS.values()}, "Unexpected CI workflow.")
    live = github(f"repos/{repo}/actions/runs/{run['id']}")
    require(
        isinstance(live, dict)
        and all(
            live.get(key) == run.get(key)
            for key in ("id", "head_sha", "workflow_id", "run_attempt", "event", "conclusion")
        )
        and live.get("path") == run["path"],
        "Release trigger no longer matches the live CI run.",
    )
    return repo, run | {"automatic": True}


@cache
def automatic_commits(repo: str) -> list[str]:
    """Read main's first-parent commits after the explicit activation boundary."""
    require(repo == os.environ.get("GITHUB_REPOSITORY"), "Main history repository mismatch.")
    boundary = os.environ.get("SYNC_AUTOMATIC_START_SHA", "")
    require(
        bool(re.fullmatch(r"[a-f0-9]{40}", boundary)),
        "Set a reviewed full SYNC_AUTOMATIC_START_SHA before automatic publishing.",
    )
    revision = ci_sources.git_output("rev-parse", "HEAD").strip()
    require(
        revision == os.environ.get("GITHUB_SHA"),
        "Main history checkout must match the trusted workflow SHA.",
    )
    return ci_sources.main_history(boundary)


@cache
def release_inventory(repo: str) -> dict[str, dict[str, Any]]:
    inventory: dict[str, dict[str, Any]] = {}
    for page in range(1, 101):
        response = json.loads(
            python_release.https_json(
                "api.github.com", f"/repos/{repo}/releases?per_page=100&page={page}"
            )
            or ""
        )
        require(isinstance(response, list), "Invalid GitHub Release inventory.")
        releases = cast("list[Any]", response)
        for value in releases:
            release = object_value(value, "Invalid GitHub Release.")
            tag = string_value(release.get("tag_name"), "Invalid GitHub Release tag.")
            require(tag not in inventory, "Duplicate GitHub Release tags.")
            inventory[tag] = release
        if len(releases) < 100:
            return inventory
    raise ReleaseError("GitHub Release inventory exceeds 10000 entries.")


def completed_release(repo: str, receipt: dict[str, Any]) -> bool:
    actual = release_inventory(repo).get(TAG_PREFIX + receipt["version"])
    if actual is None:
        return False
    require(
        all(actual.get(key) == value for key, value in github_release_metadata(receipt).items()),
        "GitHub Release conflicts with the synchronized immutable record.",
    )
    require(
        isinstance(actual.get("published_at"), str),
        "GitHub Release is not a completed synchronized release.",
    )
    return True


def automatic_source(repo: str) -> str | None:
    """Reconcile the durable main history, not the order of workflow events."""
    history = records(repo)
    # Idle scans read metadata only. plan() rechecks all registry bytes before any release.
    commits = automatic_commits(repo)
    recorded = {item["source"]: item for item in history}
    for receipt in history:
        if receipt["source"] not in commits:
            require(
                completed_release(repo, receipt),
                "An earlier GitHub Release is unfinished; reconcile it before publishing.",
            )
    pending = None
    for source in commits:
        receipt = recorded.get(source)
        if receipt is None or not completed_release(repo, receipt):
            if pending is None:
                pending = source
        else:
            require(pending is None, "Automatic release history skipped an earlier main commit.")
    return pending


def ci_run_pages(repo: str, workflow_path: str, source: str) -> Iterable[list[dict[str, Any]]]:
    source_filter = f"head_sha={source}&" if source else ""
    for page in range(1, 11):
        response = github(
            f"repos/{repo}/actions/workflows/{Path(workflow_path).name}/runs"
            f"?{source_filter}event=push&branch=main&per_page=100&page={page}"
        )
        require(isinstance(response, dict), "Invalid SDK CI run inventory.")
        response_object = cast("dict[str, Any]", response)
        run_values = response_object.get("workflow_runs")
        require(isinstance(run_values, list), "Invalid SDK CI run inventory.")
        runs = cast("list[dict[str, Any]]", run_values)
        yield runs
        if len(runs) < 100:
            return
    raise ReleaseError("SDK CI run history exceeds the inventory limit.")


def list_ci_runs(repo: str, workflow_path: str, source: str) -> list[dict[str, Any]]:
    return [run for runs in ci_run_pages(repo, workflow_path, source) for run in runs]


def containing_ci_run(repo: str, package: str, source: str) -> dict[str, Any] | None:
    """Stop at the newest applicable run instead of loading the whole CI archive."""
    path = WORKFLOWS[package][0]
    sources = automatic_commits(repo)
    require(source in sources, "CI source is outside the automatic history window.")
    relevant = set(sources[sources.index(source) :])
    for runs in ci_run_pages(repo, path, ""):
        for run in runs:
            if not valid_run(run, repo, path) or run["head_sha"] not in relevant:
                continue
            jobs = python_release.pages(
                f"repos/{repo}/actions/runs/{run['id']}/attempts/{run['run_attempt']}"
                "/jobs?per_page=100",
                "jobs",
            )
            name = WORKFLOWS[package][1].removesuffix(" checks") + f" source {source}"
            if any(job.get("name") == name for job in jobs):
                return run
    return None


def latest_ci_run(
    repo: str,
    package: str,
    source: str,
    triggering_run: dict[str, Any],
    *,
    all_commits: bool = False,
) -> dict[str, Any] | None:
    path = WORKFLOWS[package][0]
    runs = list_ci_runs(repo, path, source)
    if triggering_run.get("path") == path:
        runs = [run for run in runs if run.get("id") != triggering_run.get("id")]
        runs.append(triggering_run)
    matching = [run for run in runs if valid_run(run, repo, path) and run.get("head_sha") == source]
    if not matching and all_commits:
        containing = containing_ci_run(repo, package, source)
        if containing is not None:
            matching.append(containing)
    if not matching:
        return None
    matching.sort(key=lambda item: (item.get("run_number", 0), item.get("run_attempt", 0)))
    selected = matching[-1]
    return selected | {"tested_source": source} if all_commits else selected


def ci_check(repo: str, package: str, run: dict[str, Any]) -> tuple[bool, dict[str, Any]]:
    workflow_path, job_name, marker_name = WORKFLOWS[package]
    require(
        valid_run(run, repo, workflow_path)
        and run.get("status") == "completed"
        and run.get("conclusion") == "success",
        "Required SDK CI runs must pass on the same main commit.",
    )
    attempt = run.get("run_attempt")
    require(type(attempt) is int and attempt > 0, "Invalid SDK CI attempt.")
    jobs = python_release.pages(
        f"repos/{repo}/actions/runs/{run['id']}/attempts/{attempt}/jobs?per_page=100",
        "jobs",
    )
    checks = [job for job in jobs if job.get("name") == job_name]
    require(len(checks) == 1, "SDK CI must have exactly one required checks job.")
    check = checks[0]
    source = run.get("tested_source", run["head_sha"])
    source_name = job_name.removesuffix(" checks") + f" source {source}"
    source_checks = [job for job in jobs if job.get("name") == source_name]
    if source_checks or "tested_source" in run:
        require(
            check.get("status") == "completed" and check.get("conclusion") == "success",
            "The stable SDK CI aggregate must pass.",
        )
        require(len(source_checks) == 1, "SDK CI omitted the exact source's checks.")
        check = source_checks[0]
    require(
        check.get("head_sha") == run["head_sha"]
        and check.get("run_id") == run["id"]
        and check.get("run_attempt") == attempt
        and check.get("status") == "completed"
        and check.get("conclusion") == "success",
        "Required SDK checks do not match the successful tested CI attempt.",
    )
    markers = [step for step in check.get("steps", []) if step.get("name") == marker_name]
    require(
        len(markers) == 1
        and markers[0].get("status") == "completed"
        and markers[0].get("conclusion") in {"success", "skipped"},
        "SDK CI omitted its release eligibility result.",
    )
    return markers[0]["conclusion"] == "success", check


def ci_state(repo: str, package: str, run: dict[str, Any]) -> tuple[bool, bool]:
    eligible, check = ci_check(repo, package, run)
    job_name = WORKFLOWS[package][1]
    executed_markers = [
        step
        for step in check.get("steps", [])
        if step.get("name") == f"{job_name.removesuffix(' checks')} matrix checks executed"
    ]
    require(
        len(executed_markers) == 1
        and executed_markers[0].get("status") == "completed"
        and executed_markers[0].get("conclusion") in {"success", "skipped"},
        "SDK CI omitted its matrix execution result.",
    )
    return (
        eligible,
        executed_markers[0]["conclusion"] == "success",
    )


def ci_eligibility(repo: str, package: str, run: dict[str, Any]) -> bool:
    """Read historical TypeScript eligibility without requiring the new matrix marker."""
    return ci_check(repo, package, run)[0]


def paired_ci_runs(
    repo: str,
    trigger: dict[str, Any],
    packages: tuple[str, ...] = PACKAGES,
    receipt: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], ...]:
    if receipt is not None:
        return recorded_ci_runs(repo, receipt, packages)
    source = trigger["head_sha"]
    deadline = time.monotonic() + 1500
    while True:
        runs = [
            latest_ci_run(
                repo,
                package,
                source,
                trigger,
                all_commits=trigger.get("automatic") is True
                or (
                    bool(os.environ.get("SYNC_AUTOMATIC_START_SHA"))
                    and trigger.get("recovery") is not True
                ),
            )
            for package in packages
        ]
        if all(run is not None and run.get("status") == "completed" for run in runs):
            completed = tuple(cast("dict[str, Any]", run) for run in runs)
            require(
                all(run.get("conclusion") == "success" for run in completed),
                "All required SDK CI runs must pass on the same main commit.",
            )
            return completed
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ReleaseError("Matching SDK CI runs did not complete within 25 minutes.")
        print("Waiting for the required SDK CI runs for the tested commit.", flush=True)
        time.sleep(min(15, remaining))


def recorded_ci_runs(
    repo: str, receipt: dict[str, Any], packages: tuple[str, ...]
) -> tuple[dict[str, Any], ...]:
    runs: list[dict[str, Any]] = []
    for package in packages:
        recorded = receipt["ci_runs"][package]
        run = object_value(
            github(f"repos/{repo}/actions/runs/{recorded['id']}/attempts/{recorded['attempt']}"),
            "Missing recorded SDK CI attempt.",
        )
        require(
            run.get("id") == recorded["id"]
            and run.get("run_attempt") == recorded["attempt"]
            and valid_run(run, repo, WORKFLOWS[package][0])
            and run.get("status") == "completed"
            and run.get("conclusion") == "success",
            "Recorded SDK CI attempt no longer matches the receipt.",
        )
        if run["head_sha"] != receipt["source"]:
            run = run | {"tested_source": receipt["source"]}
        runs.append(run)
    return tuple(runs)


def tag_refs(repo: str) -> list[dict[str, Any]]:
    response = python_release.https_json(
        "api.github.com", f"/repos/{repo}/git/matching-refs/tags/{TAG_PREFIX}"
    )
    refs = json.loads(response or "")
    require(isinstance(refs, list), "Invalid synchronized tag inventory.")
    return [object_value(ref, "Invalid synchronized tag reference.") for ref in refs]


def tag_objects(repo: str, refs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Batch annotated tag reads without trusting unvalidated ref identities."""
    owner, name = repo.split("/")
    tags: list[dict[str, Any]] = []
    for offset in range(0, len(refs), 100):
        batch = refs[offset : offset + 100]
        fields: list[str] = []
        for index, ref in enumerate(batch):
            target = object_value(ref.get("object"), "Invalid synchronized tag reference.")
            sha = string_value(target.get("sha"), "Invalid synchronized tag object reference.")
            require(
                target.get("type") == "tag" and bool(re.fullmatch(r"[a-f0-9]{40}", sha)),
                "Synchronized tags must be annotated records.",
            )
            fields.append(
                f't{index}: object(oid: "{sha}") {{ ... on Tag {{ message '
                "target { __typename ... on Commit { oid } } } }"
            )
        response = object_value(
            github(
                "graphql",
                {
                    "query": "query($owner:String!,$name:String!) { "
                    "repository(owner:$owner,name:$name) { " + " ".join(fields) + " } }",
                    "variables": {"owner": owner, "name": name},
                },
            ),
            "Invalid synchronized tag batch.",
        )
        require(not response.get("errors"), "Synchronized tag batch failed.")
        repository = object_value(
            object_value(response.get("data"), "Missing tag batch data.").get("repository"),
            "Missing tag batch repository.",
        )
        for index in range(len(batch)):
            tag = object_value(repository.get(f"t{index}"), "Invalid synchronized tag object.")
            target = object_value(tag.get("target"), "Invalid synchronized tag target.")
            tags.append(
                {
                    "message": tag.get("message"),
                    "object": {
                        "type": "commit" if target.get("__typename") == "Commit" else "",
                        "sha": target.get("oid"),
                    },
                }
            )
    return tags


@cache
def records(repo: str) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    refs = tag_refs(repo)
    for raw_ref, tag in zip(refs, tag_objects(repo, refs), strict=True):
        ref_value = object_value(raw_ref, "Invalid synchronized tag reference.")
        ref_object_value = ref_value.get("object")
        ref_object = object_value(ref_object_value, "Synchronized tags must be annotated records.")
        if ref_object.get("type") != "tag":
            raise ReleaseError("Synchronized tags must be annotated records.")
        message = string_value(tag.get("message"), "Invalid synchronized tag message.")
        record = object_value(json.loads(message), "Invalid synchronized release record.")
        validate_receipt(record)
        target = object_value(tag.get("object"), "Invalid synchronized tag target.")
        require(
            ref_value.get("ref") == f"refs/tags/{TAG_PREFIX}{record['version']}"
            and target.get("type") == "commit"
            and target.get("sha") == record["source"],
            "Synchronized tag does not match its immutable record.",
        )
        result.append(record)
    require(
        len({item["version"] for item in result}) == len(result)
        and len({item["source"] for item in result}) == len(result),
        "Duplicate synchronized release versions or sources.",
    )
    return sorted(result, key=lambda item: version_tuple(item["version"]))


def package_record(receipt: dict[str, Any], package: str) -> dict[str, Any]:
    record = receipt["packages"][package]
    if package == "python":
        return {"version": receipt["version"], "files": record["files"]}
    return {
        "name": record["name"],
        "version": receipt["version"],
        "integrity": record["integrity"],
        "filename": next(iter(record["files"])),
    }


def github_package_version(
    metadata: dict[str, Any], receipt: dict[str, Any]
) -> dict[str, Any] | None:
    versions_value = metadata.get("versions")
    require(
        metadata.get("name") == NPM_PACKAGE and type(versions_value) is dict,
        "Invalid GitHub Packages metadata.",
    )
    versions = cast("dict[str, Any]", versions_value)
    if receipt["version"] not in versions:
        return None
    selected = object_value(
        versions[receipt["version"]], "Invalid GitHub Packages version metadata."
    )
    expected = package_record(receipt, "typescript")
    dist = object_value(selected.get("dist"), "Invalid GitHub Packages version metadata.")
    require(
        selected.get("name") == NPM_PACKAGE
        and selected.get("version") == expected["version"]
        and dist.get("integrity") == expected["integrity"],
        "GitHub Packages contains a conflicting synchronized release.",
    )
    return selected


def synchronized_typescript_remote(receipt: dict[str, Any]) -> bool:
    metadata = github_package_metadata()
    if metadata is None:
        return False
    return github_package_version(metadata, receipt) is not None


def registry_inventory(
    python_records: list[dict[str, Any]],
    typescript_records: list[dict[str, Any]],
    synchronized_records: list[dict[str, Any]],
    *,
    include_dotnet: bool = True,
) -> None:
    allowed_python = {
        "0.1.0",
        *(item["version"] for item in python_records),
        *(item["version"] for item in synchronized_records),
    }
    pypi_metadata = python_release.pypi()
    if pypi_metadata is not None:
        require(
            type(pypi_metadata.get("releases")) is dict
            and set(cast("dict[str, Any]", pypi_metadata["releases"])) <= allowed_python,
            "PyPI contains an unrecorded release; reconcile versions before publishing.",
        )

    allowed_legacy_npm = {
        "0.1.0",
        *(item["version"] for item in typescript_records),
    }
    legacy_metadata = (
        typescript_release.request("registry.npmjs.org", f"/{PROJECT}")
        if typescript_records
        else None
    )
    if legacy_metadata is not None:
        require(
            type(legacy_metadata) is dict,
            "Invalid legacy npm package inventory.",
        )
        legacy_object = cast("dict[str, Any]", legacy_metadata)
        versions_value = legacy_object.get("versions")
        require(type(versions_value) is dict, "Invalid legacy npm package inventory.")
        versions = cast("dict[str, Any]", versions_value)
        if "0.1.0" in versions:
            baseline_value = versions["0.1.0"]
            require(type(baseline_value) is dict, "Invalid legacy npm bootstrap metadata.")
            baseline = cast("dict[str, Any]", baseline_value)
            dist_value = baseline.get("dist")
            require(
                type(dist_value) is dict
                and bool(os.environ.get("NPM_BASELINE_INTEGRITY"))
                and cast("dict[str, Any]", dist_value).get("integrity")
                == os.environ["NPM_BASELINE_INTEGRITY"],
                "The legacy npm bootstrap version requires a verified baseline integrity.",
            )
        require(
            set(versions) <= allowed_legacy_npm,
            "npmjs.org contains an unrecorded legacy release; reconcile package ownership.",
        )

    allowed_github_packages = {item["version"] for item in synchronized_records}
    package_metadata = github_package_metadata()
    if package_metadata is not None:
        require(
            package_metadata.get("name") == NPM_PACKAGE,
            "Invalid GitHub Packages metadata.",
        )
        versions_value = package_metadata.get("versions")
        require(type(versions_value) is dict, "Invalid GitHub Packages metadata.")
        versions = cast("dict[str, Any]", versions_value)
        require(
            set(versions) <= allowed_github_packages,
            "GitHub Packages contains an unrecorded release; reconcile package ownership.",
        )
        for receipt in synchronized_records:
            github_package_version(package_metadata, receipt)
    if include_dotnet:
        allowed_nuget = {
            item["version"] for item in synchronized_records if "dotnet" in item["packages"]
        }
        require(
            nuget_release.versions() <= allowed_nuget,
            "GitHub NuGet contains an unrecorded release; reconcile package ownership.",
        )


def verify_history(
    python_records: list[dict[str, Any]],
    typescript_records: list[dict[str, Any]],
    synchronized_records: list[dict[str, Any]],
    current: dict[str, Any] | None,
) -> None:
    current_version = current.get("version") if current else None
    for record in python_records:
        python_release.remote_files(record, complete=True)
    for record in typescript_records:
        require(typescript_release.remote(record), "An earlier npm release is incomplete.")
    for record in synchronized_records:
        if record["version"] == current_version:
            python_release.remote_files(package_record(record, "python"))
            synchronized_typescript_remote(record)
            nuget_release.remote(record)
        else:
            python_release.remote_files(package_record(record, "python"), complete=True)
            require(
                synchronized_typescript_remote(record),
                "An earlier synchronized GitHub Packages release is incomplete.",
            )
            require(
                nuget_release.remote(record),
                "An earlier synchronized NuGet release is incomplete.",
            )


def prior_ci_history(
    repo: str,
    package: str,
    current: dict[str, Any],
    python_records: list[dict[str, Any]],
    typescript_records: list[dict[str, Any]],
    synchronized_records: list[dict[str, Any]],
) -> None:
    workflow_id = current["workflow_id"]
    path = WORKFLOWS[package][0]
    prior = python_release.pages(
        f"repos/{repo}/actions/workflows/{workflow_id}/runs?event=push&branch=main&per_page=100",
        "workflow_runs",
    )
    require(len(prior) < 1000, "CI history exceeds the safe inventory limit.")
    legacy = {"python": python_records, "typescript": typescript_records}.get(package, [])
    legacy_sources = {item["source"] for item in legacy}
    synced_sources = {item["source"] for item in synchronized_records}
    for run in prior:
        if run.get("run_number", 0) >= current["run_number"]:
            continue
        require(
            run.get("status") == "completed",
            "Earlier main CI is unfinished; retry after it completes.",
        )
        if run.get("conclusion") != "success" or not valid_run(run, repo, path):
            continue
        eligible = (
            python_release.ci_requires_release(repo, run)
            if package == "python"
            else ci_eligibility(repo, package, run)
        )
        if eligible:
            if run["head_sha"] in legacy_sources | synced_sources:
                continue
            historical = github(f"repos/{repo}/compare/{run['head_sha']}...{SYNC_RELEASE_START}")
            require(
                isinstance(historical, dict) and historical.get("status") == "ahead",
                f"Earlier successful {package} CI has no verified release; reconcile it first.",
            )


def automatic_ci_ready(repo: str, source: str, receipt: dict[str, Any] | None = None) -> bool:
    require(source == automatic_source(repo), "Automatic release source is no longer next.")
    if receipt is not None:
        return True
    pending = [latest_ci_run(repo, package, source, {}, all_commits=True) for package in PACKAGES]
    if any(run is None or run.get("status") != "completed" for run in pending):
        print(f"Waiting for all three main-push SDK CI runs for {source}.", flush=True)
        return False
    return True


def verify_prior_sources(
    repo: str,
    source: str,
    runs: tuple[dict[str, Any], ...],
    python_records: list[dict[str, Any]],
    typescript_records: list[dict[str, Any]],
    synchronized_records: list[dict[str, Any]],
) -> None:
    if os.environ.get("SYNC_AUTOMATIC_START_SHA"):
        require(
            source == automatic_source(repo),
            "Release must use the oldest pending automatic source.",
        )
        return
    for package, run in zip(PACKAGES, runs, strict=True):
        prior_ci_history(
            repo, package, run, python_records, typescript_records, synchronized_records
        )


def verify_record_order(
    repo: str,
    source: str,
    python_records: list[dict[str, Any]],
    typescript_records: list[dict[str, Any]],
    synchronized_records: list[dict[str, Any]],
    current: dict[str, Any] | None,
) -> None:
    for item in synchronized_records:
        require(
            all(
                item["version"] != historical["version"]
                for historical in [*python_records, *typescript_records]
            ),
            "Synchronized version conflicts with an independent release tag.",
        )
    if current is None:
        for record in [*python_records, *typescript_records, *synchronized_records]:
            comparison = github(f"repos/{repo}/compare/{record['source']}...{source}")
            require(
                isinstance(comparison, dict) and comparison.get("status") in {"ahead", "identical"},
                "Release source is out of order or main history was rewritten.",
            )


def plan(repo: str, trigger: dict[str, Any]) -> dict[str, Any] | None:
    source = trigger["head_sha"]
    automatic = trigger.get("automatic") is True
    synchronized_records = records(repo)
    current = next((item for item in synchronized_records if item["source"] == source), None)
    if automatic and not automatic_ci_ready(repo, source, current):
        return None
    require(
        current is None
        or current["source"] != SYNC_RELEASE_START
        or current["version"] != "0.1.7"
        or trigger.get("recovery") is True,
        "The interrupted 0.1.7 release requires explicit recovery.",
    )
    packages = receipt_packages(current) if current else PACKAGES
    runs = paired_ci_runs(repo, trigger, packages, current)
    require(len(runs) == len(packages), "Incomplete SDK CI run inventory.")
    states = {
        package: ci_state(repo, package, run) for package, run in zip(packages, runs, strict=True)
    }
    every_commit = current is None and (
        automatic
        or (
            bool(os.environ.get("SYNC_AUTOMATIC_START_SHA")) and trigger.get("recovery") is not True
        )
    )
    eligible = {package: every_commit or state[0] for package, state in states.items()}
    if not any(eligible.values()):
        return None
    require(
        all(
            executed or (not every_commit and package == "dotnet" and not eligible[package])
            for package, (_, executed) in states.items()
        ),
        "Required SDK CI matrix checks must execute for a synchronized release.",
    )
    comparison = github(f"repos/{repo}/compare/{source}...main")
    require(
        isinstance(comparison, dict) and comparison.get("status") in {"ahead", "identical"},
        "All SDKs must be built from a tested source that remains on main.",
    )
    python_records = python_release.records(repo)
    typescript_records = typescript_release.records(repo)
    verify_record_order(
        repo, source, python_records, typescript_records, synchronized_records, current
    )
    verify_history(python_records, typescript_records, synchronized_records, current)
    registry_inventory(
        python_records,
        typescript_records,
        synchronized_records,
        include_dotnet="dotnet" in packages,
    )
    if current is not None:
        return current
    boundary = github(f"repos/{repo}/compare/{SYNC_RELEASE_START}...{source}")
    require(
        isinstance(boundary, dict) and boundary.get("status") in {"ahead", "identical"},
        "The synchronized release boundary is not an ancestor of the release source.",
    )
    if not automatic:
        verify_prior_sources(
            repo, source, runs, python_records, typescript_records, synchronized_records
        )
    current_versions = source_versions(repo, source)
    previous_versions = None
    if synchronized_records:
        previous = synchronized_records[-1]
        previous_versions = {"dotnet": ".".join(str(part) for part in BASE_VERSION)}
        previous_versions.update(
            source_versions(repo, previous["source"], receipt_packages(previous))
        )
    assigned = plan_packages(
        eligible,
        source,
        python_records,
        typescript_records,
        synchronized_records,
        current_versions,
        previous_versions,
    )
    if assigned is None:
        raise ReleaseError("No SDK package is eligible for release.")
    require(
        source != SYNC_RELEASE_START
        or assigned["version"] != "0.1.7"
        or trigger.get("recovery") is True,
        "The interrupted 0.1.7 release must use its original artifact.",
    )
    return assigned | {
        "source_versions": current_versions,
        "ci_runs": {
            package: {"id": run["id"], "attempt": run["run_attempt"]}
            for package, run in zip(packages, runs, strict=True)
        },
    }


def verify_local(directory: Path, receipt: dict[str, Any]) -> None:
    validate_receipt(receipt)
    require(
        {item.name for item in directory.iterdir()} == {*receipt_packages(receipt), "release.json"},
        "Synchronized artifact has unexpected contents.",
    )
    for package in receipt_packages(receipt):
        package_dir = directory / package
        expected = set(receipt["packages"][package]["files"])
        actual = {item.name for item in package_dir.iterdir()}
        if package == "python":
            actual.discard(".gitignore")
        require(
            package_dir.is_dir() and actual == expected,
            f"Synchronized {package} artifact contents do not match the receipt.",
        )
        for name, digest in receipt["packages"][package]["files"].items():
            path = package_dir / name
            require(path.is_file() and not path.is_symlink(), "Invalid synchronized artifact.")
            actual = hashlib.sha256(path.read_bytes()).hexdigest()
            require(actual == digest, "Synchronized artifact bytes do not match the receipt.")
        if package == "typescript":
            content = (package_dir / next(iter(expected))).read_bytes()
            integrity = "sha512-" + base64.b64encode(hashlib.sha512(content).digest()).decode()
            require(
                integrity == receipt["packages"]["typescript"]["integrity"],
                "Synchronized TypeScript integrity does not match the receipt.",
            )


def verify_recovery(repo: str, directory: Path, receipt: dict[str, Any]) -> None:
    expected_artifact = artifact_name(SYNC_RELEASE_START, RECOVERY_RUN, 1)
    require(
        repo == RECOVERY_REPO
        and receipt["source"] == SYNC_RELEASE_START
        and receipt["version"] == "0.1.7"
        and receipt["artifact_run"] == RECOVERY_RUN
        and receipt["artifact"] == expected_artifact
        and hashlib.sha256((directory / "release.json").read_bytes()).hexdigest()
        == RECOVERY_RECEIPT_SHA256,
        "Recovery requires the exact original 0.1.7 receipt.",
    )
    run = object_value(
        github(f"repos/{repo}/actions/runs/{RECOVERY_RUN}/attempts/1"),
        "Invalid original release run.",
    )
    require(
        run.get("id") == RECOVERY_RUN
        and run.get("run_attempt") == 1
        and run.get("path") == ".github/workflows/synchronized-publish.yml"
        and run.get("event") == "workflow_dispatch"
        and run.get("head_branch") == "main"
        and run.get("head_sha") == RECOVERY_WORKFLOW_SHA
        and isinstance(run.get("head_repository"), dict)
        and run["head_repository"].get("full_name") == repo
        and run.get("status") == "completed"
        and run.get("conclusion") == "failure",
        "The original release run no longer matches.",
    )
    artifact = object_value(
        github(f"repos/{repo}/actions/artifacts/{RECOVERY_ARTIFACT_ID}"),
        "Invalid original release artifact.",
    )
    artifact_run = object_value(artifact.get("workflow_run"), "Invalid artifact run.")
    require(
        artifact.get("id") == RECOVERY_ARTIFACT_ID
        and artifact.get("name") == expected_artifact
        and artifact.get("digest") == RECOVERY_ARTIFACT_DIGEST
        and artifact.get("expired") is False
        and artifact_run.get("id") == RECOVERY_RUN
        and artifact_run.get("head_sha") == RECOVERY_WORKFLOW_SHA
        and type(artifact_run.get("repository_id")) is int
        and artifact_run["repository_id"] > 0
        and artifact_run.get("repository_id") == artifact_run.get("head_repository_id"),
        "The original release artifact no longer matches.",
    )
    jobs = object_value(
        github(f"repos/{repo}/actions/runs/{RECOVERY_RUN}/attempts/1/jobs"),
        "Invalid original release jobs.",
    ).get("jobs")
    if type(jobs) is not list:
        raise ReleaseError("Invalid original release jobs.")
    job_list = cast("list[Any]", jobs)
    conclusions: dict[str, str] = {}
    for value in job_list:
        job = object_value(value, "Invalid original release job.")
        name = string_value(job.get("name"), "Invalid original release job name.")
        conclusion = string_value(job.get("conclusion"), "Invalid original release job conclusion.")
        require(
            job.get("status") == "completed" and name not in conclusions, "Invalid release job."
        )
        conclusions[name] = conclusion
    require(
        len(job_list) == 10
        and conclusions
        == {
            "plan": "success",
            "build": "success",
            "reserve": "failure",
            "verify-python": "skipped",
            "verify-typescript": "skipped",
            "verify-dotnet": "skipped",
            "publish-python": "skipped",
            "Publish npm ${{ needs.plan.outputs.version }}": "skipped",
            "publish-dotnet": "skipped",
            "github-release": "skipped",
        },
        "The original release jobs do not match the failed reservation.",
    )


def manifest(directory: Path) -> None:
    source = os.environ["SOURCE_SHA"]
    assigned = os.environ["RELEASE_VERSION"]
    artifact_run = int(os.environ["GITHUB_RUN_ID"])
    receipt: dict[str, Any] = {
        "schema": 2,
        "project": PROJECT,
        "version": assigned,
        "source": source,
        "artifact_run": artifact_run,
        "artifact": os.environ["ARTIFACT_NAME"],
        "ci_runs": {
            "python": {
                "id": int(os.environ["PYTHON_CI_RUN_ID"]),
                "attempt": int(os.environ["PYTHON_CI_RUN_ATTEMPT"]),
            },
            "typescript": {
                "id": int(os.environ["TYPESCRIPT_CI_RUN_ID"]),
                "attempt": int(os.environ["TYPESCRIPT_CI_RUN_ATTEMPT"]),
            },
            "dotnet": {
                "id": int(os.environ["DOTNET_CI_RUN_ID"]),
                "attempt": int(os.environ["DOTNET_CI_RUN_ATTEMPT"]),
            },
        },
        "packages": {
            "python": {
                "files": {
                    path.name: hashlib.sha256(path.read_bytes()).hexdigest()
                    for path in (directory / "python").iterdir()
                    if path.name != ".gitignore"
                }
            },
            "typescript": {
                "files": {
                    path.name: hashlib.sha256(path.read_bytes()).hexdigest()
                    for path in (directory / "typescript").iterdir()
                },
                "name": NPM_PACKAGE,
                "integrity": "",
            },
            "dotnet": {
                "name": nuget_release.PACKAGE,
                "files": {
                    path.name: hashlib.sha256(path.read_bytes()).hexdigest()
                    for path in (directory / "dotnet").iterdir()
                },
            },
        },
    }
    ts_files = list((directory / "typescript").iterdir())
    require(len(ts_files) == 1 and ts_files[0].is_file(), "Expected one npm package archive.")
    content = ts_files[0].read_bytes()
    receipt["packages"]["typescript"]["integrity"] = (
        "sha512-" + base64.b64encode(hashlib.sha512(content).digest()).decode()
    )
    validate_receipt(receipt)
    (directory / "release.json").write_text(json.dumps(receipt, sort_keys=True), encoding="utf-8")
    verify_local(directory, receipt)


def reserve(repo: str, run: dict[str, Any], receipt: dict[str, Any]) -> None:
    chosen = plan(repo, run)
    if chosen is None:
        raise ReleaseError("Release assignment changed.")
    require(
        chosen["source"] == receipt["source"]
        and chosen["version"] == receipt["version"]
        and chosen["ci_runs"] == receipt["ci_runs"],
        "Release version, source, or CI assignment changed.",
    )
    if "ci_runs" in chosen and "packages" in chosen and "artifact_run" in chosen:
        require(chosen == receipt, "Existing synchronized tag conflicts with the artifact.")
        return
    require(
        (
            receipt["artifact_run"] == int(os.environ["GITHUB_RUN_ID"])
            or (run.get("recovery") is True and receipt["artifact_run"] == RECOVERY_RUN)
        )
        and receipt["artifact"] == os.environ["ARTIFACT_NAME"],
        "Artifact does not match the planned identity.",
    )
    tag_object_value = github_tag_write(
        f"repos/{repo}/git/tags",
        {
            "tag": TAG_PREFIX + receipt["version"],
            "message": json.dumps(receipt, sort_keys=True),
            "object": receipt["source"],
            "type": "commit",
        },
    )
    require(isinstance(tag_object_value, dict), "Could not reserve release tag.")
    tag_object = cast("dict[str, Any]", tag_object_value)
    require(
        type(tag_object.get("sha")) is str,
        "Could not reserve release tag.",
    )
    github_tag_write(
        f"repos/{repo}/git/refs",
        {"ref": f"refs/tags/{TAG_PREFIX}{receipt['version']}", "sha": tag_object["sha"]},
    )


def remote_package(receipt: dict[str, Any], package: str) -> bool:
    if package == "python":
        return python_release.remote_files(package_record(receipt, package))
    if package == "typescript":
        return synchronized_typescript_remote(receipt)
    require(package == "dotnet", "Unsupported synchronized package.")
    return nuget_release.remote(receipt)


def wait_for_package(receipt: dict[str, Any], package: str) -> None:
    deadline = time.monotonic() + 120
    while True:
        complete = remote_package(receipt, package)
        if complete:
            return
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        time.sleep(min(5, remaining))
        if time.monotonic() >= deadline:
            break
    raise ReleaseError(
        f"{package} release is incomplete after 120 seconds; rerun the synchronized release."
    )


def github_release_metadata(receipt: dict[str, Any]) -> dict[str, Any]:
    tag_name = TAG_PREFIX + receipt["version"]
    hashes = [
        f"- {package}: `{name}` — SHA-256 `{digest}`"
        for package in receipt_packages(receipt)
        for name, digest in sorted(receipt["packages"][package]["files"].items())
    ]
    body = (
        f"Published all supported {PROJECT} SDK packages at version {receipt['version']}.\n\n"
        f"Tested source: {receipt['source']}\n\n"
        "Distribution hashes:\n" + "\n".join(hashes)
    )
    return {
        "tag_name": tag_name,
        "target_commitish": receipt["source"],
        "name": f"{PROJECT} {receipt['version']}",
        "body": body,
        "draft": False,
        "prerelease": False,
    }


def create_github_release(repo: str, receipt: dict[str, Any]) -> None:
    expected = github_release_metadata(receipt)
    tag_name = expected["tag_name"]
    existing = python_release.https_json(
        "api.github.com", f"/repos/{repo}/releases/tags/{tag_name}", missing_ok=True
    )
    if existing is None:
        actual = github_tag_write(f"repos/{repo}/releases", expected | {"make_latest": "false"})
    else:
        actual = json.loads(existing)
    require(
        isinstance(actual, dict)
        and all(
            cast("dict[str, Any]", actual).get(key) == value for key, value in expected.items()
        ),
        "GitHub Release conflicts with the synchronized immutable record.",
    )


def read_receipt(directory: Path) -> dict[str, Any]:
    value = json.loads((directory / "release.json").read_text(encoding="utf-8"))
    require(type(value) is dict, "Invalid synchronized artifact receipt.")
    receipt = cast("dict[str, Any]", value)
    verify_local(directory, receipt)
    return receipt


def verify_package(receipt: dict[str, Any], package: str) -> None:
    complete = remote_package(receipt, package)
    values = {"published": str(complete).lower()}
    if package == "dotnet":
        values["present"] = str(package in receipt["packages"]).lower()
    output(values)


def npm_attempts(repo: str, receipt: dict[str, Any]) -> set[str]:
    """Read immutable upload-attempt markers for this reserved version only."""
    version = receipt["version"]
    version_tuple(version)
    prefix = f"{NPM_ATTEMPT_PREFIX}{version}-"
    response = python_release.https_json(
        "api.github.com", f"/repos/{repo}/git/matching-refs/tags/{prefix}"
    )
    refs = json.loads(response or "")
    require(type(refs) is list and len(refs) < 1000, "Invalid npm attempt inventory.")
    attempts: set[str] = set()
    for value in refs:
        ref = object_value(value, "Invalid npm attempt reference.")
        name = string_value(ref.get("ref"), "Invalid npm attempt reference.")
        pattern = rf"refs/tags/{re.escape(prefix)}[1-9]\d*-[1-9]\d*"
        require(bool(re.fullmatch(pattern, name)), "Invalid npm attempt tag name.")
        tag_ref = object_value(ref.get("object"), "Invalid npm attempt tag reference.")
        require(tag_ref.get("type") == "tag", "npm attempt tags must be annotated.")
        sha = string_value(tag_ref.get("sha"), "Invalid npm attempt tag reference.")
        require(bool(re.fullmatch(r"[a-f0-9]{40}", sha)), "Invalid npm attempt tag reference.")
        tag = object_value(github(f"repos/{repo}/git/tags/{sha}"), "Invalid npm attempt tag.")
        target = object_value(tag.get("object"), "Invalid npm attempt target.")
        message = string_value(tag.get("message"), "Invalid npm attempt receipt.")
        marker_receipt = object_value(json.loads(message), "Invalid npm attempt receipt.")
        validate_receipt(marker_receipt)
        require(
            target.get("type") == "commit"
            and target.get("sha") == receipt["source"]
            and marker_receipt == receipt,
            "npm attempt tag does not match the release receipt.",
        )
        attempts.add(name.removeprefix("refs/tags/"))
    return attempts


def check_npm_attempts(repo: str, receipt: dict[str, Any]) -> None:
    attempts = npm_attempts(repo, receipt)
    if receipt["schema"] == 1:
        attempts.add(f"synchronized-npm-legacy-v{receipt['version']}-{receipt['source']}")
    approved = set(filter(None, os.environ.get("NPM_CONFIRMED_ABSENT_ATTEMPTS", "").split(",")))
    unconfirmed = attempts - approved
    require(
        not unconfirmed,
        "An npm upload may already have occurred; reconcile registry visibility before retrying. "
        f"Unconfirmed attempts: {','.join(sorted(unconfirmed))}",
    )


def mark_npm_attempt(repo: str, receipt: dict[str, Any]) -> None:
    check_npm_attempts(repo, receipt)
    name = (
        f"{NPM_ATTEMPT_PREFIX}{receipt['version']}-"
        f"{int(os.environ['GITHUB_RUN_ID'])}-{int(os.environ['GITHUB_RUN_ATTEMPT'])}"
    )
    require(
        bool(
            re.fullmatch(rf"{re.escape(NPM_ATTEMPT_PREFIX)}\d+\.\d+\.\d+-[1-9]\d*-[1-9]\d*", name)
        ),
        "Invalid npm attempt identity.",
    )
    tag = object_value(
        github_tag_write(
            f"repos/{repo}/git/tags",
            {
                "tag": name,
                "message": json.dumps(receipt, sort_keys=True),
                "object": receipt["source"],
                "type": "commit",
            },
        ),
        "Could not record npm upload attempt.",
    )
    sha = string_value(tag.get("sha"), "Could not record npm upload attempt.")
    github_tag_write(f"repos/{repo}/git/refs", {"ref": f"refs/tags/{name}", "sha": sha})


def verify_command(
    repo: str, receipt: dict[str, Any], command: str, *, recovery: bool = False
) -> None:
    if command == "mark-npm-attempt":
        require(not recovery, "npm uploads are prohibited during 0.1.7 recovery.")
        mark_npm_attempt(repo, receipt)
        return
    if recovery and command == "verify-dotnet":
        require("dotnet" in receipt["packages"], "Recovery receipt must include NuGet.")
        require(remote_package(receipt, "dotnet"), "Recovery requires a matching NuGet package.")
        output({"published": "true", "present": "true"})
        return
    if command not in {"verify-typescript", "prepublish-typescript"}:
        verify_package(receipt, command.removeprefix("verify-"))
        return
    complete = remote_package(receipt, "typescript")
    if recovery:
        require(complete, "Recovery requires a matching npm package.")
    if not complete:
        check_npm_attempts(repo, receipt)
    output({"published": str(complete).lower()})


def plan_command(repo: str, trigger: dict[str, Any]) -> None:
    if trigger.get("automatic") is True:
        source = automatic_source(repo)
        if source is None:
            output({"release": "false"})
            return
        trigger = {"head_sha": source, "automatic": True}
    recovery_receipt = None
    if trigger.get("recovery") is True:
        directory = Path(sys.argv[2])
        recovery_receipt = read_receipt(directory)
        verify_recovery(repo, directory, recovery_receipt)
    chosen = plan(repo, trigger)
    if chosen is None:
        require(recovery_receipt is None, "Original release is no longer eligible.")
        output({"release": "false"})
        return
    existing = "ci_runs" in chosen and "packages" in chosen and "artifact_run" in chosen
    if recovery_receipt is not None:
        require(
            chosen["source"] == recovery_receipt["source"]
            and chosen["version"] == recovery_receipt["version"]
            and chosen["ci_runs"] == recovery_receipt["ci_runs"]
            and (not existing or chosen == recovery_receipt),
            "Original receipt no longer matches the release assignment.",
        )
    if existing:
        artifact_run = chosen["artifact_run"]
        artifact = chosen["artifact"]
    elif recovery_receipt is not None:
        artifact_run = recovery_receipt["artifact_run"]
        artifact = recovery_receipt["artifact"]
    else:
        artifact_run = int(os.environ["GITHUB_RUN_ID"])
        artifact = artifact_name(
            chosen["source"], artifact_run, int(os.environ["GITHUB_RUN_ATTEMPT"])
        )
    output(
        {
            "release": "true",
            "version": chosen["version"],
            "source": chosen["source"],
            "artifact": artifact,
            "artifact_run": artifact_run,
            "existing": str(existing).lower(),
            "recovery": str(recovery_receipt is not None).lower(),
            "python_ci_run_id": chosen["ci_runs"]["python"]["id"],
            "python_ci_run_attempt": chosen["ci_runs"]["python"]["attempt"],
            "typescript_ci_run_id": chosen["ci_runs"]["typescript"]["id"],
            "typescript_ci_run_attempt": chosen["ci_runs"]["typescript"]["attempt"],
            "dotnet_ci_run_id": chosen["ci_runs"].get("dotnet", {}).get("id", ""),
            "dotnet_ci_run_attempt": chosen["ci_runs"].get("dotnet", {}).get("attempt", ""),
            "python_source_version": chosen.get("source_versions", {}).get("python", ""),
            "typescript_source_version": chosen.get("source_versions", {}).get("typescript", ""),
            "dotnet_source_version": chosen.get("source_versions", {}).get("dotnet", ""),
        }
    )


def planned_trigger(trigger: dict[str, Any]) -> dict[str, Any]:
    if trigger.get("automatic") is not True:
        return trigger
    source = os.environ.get("RELEASE_SOURCE", "")
    require(
        bool(re.fullmatch(r"[a-f0-9]{40}", source)),
        "Automatic jobs require the planned full source SHA.",
    )
    return {"head_sha": source, "automatic": True}


def main() -> None:
    command = sys.argv[1]
    if command == "manifest":
        manifest(Path(sys.argv[2]))
        return
    repo, trigger = trigger_context()
    if command == "plan":
        plan_command(repo, trigger)
        return
    trigger = planned_trigger(trigger)
    directory = Path(sys.argv[2])
    receipt = read_receipt(directory)
    if trigger.get("recovery") is True:
        verify_recovery(repo, directory, receipt)
        if command in {"reserve", "mark-npm-attempt"}:
            require(bool(os.environ.get("RELEASE_APP_TOKEN")), "Recovery App token is required.")
    require(
        receipt["source"] == trigger["head_sha"],
        "Artifact is not from the triggering tested source.",
    )
    if command == "reserve":
        reserve(repo, trigger, receipt)
        return
    current = next((item for item in records(repo) if item == receipt), None)
    require(current is not None, "Artifact has no matching synchronized immutable tag.")
    if command in {
        *(f"verify-{package}" for package in PACKAGES),
        "prepublish-typescript",
        "mark-npm-attempt",
    }:
        verify_command(repo, receipt, command, recovery=trigger.get("recovery") is True)
        return
    if command in {f"complete-{package}" for package in PACKAGES}:
        wait_for_package(receipt, command.removeprefix("complete-"))
        return
    if command == "github-release":
        for package in receipt_packages(receipt):
            complete = remote_package(receipt, package)
            require(complete, f"The {package} upload is incomplete.")
        create_github_release(repo, receipt)
        return
    raise ReleaseError("Unknown synchronized release command.")


if __name__ == "__main__":
    try:
        main()
    except (
        ReleaseError,
        python_release.ReleaseError,
        typescript_release.ReleaseError,
        KeyError,
        TypeError,
        ValueError,
        OSError,
        http.client.HTTPException,
        ET.ParseError,
    ) as error:
        message = (
            str(error)
            if isinstance(
                error, (ReleaseError, python_release.ReleaseError, typescript_release.ReleaseError)
            )
            else "Invalid synchronized release state or unavailable service."
        )
        print(f"::error::{message}", file=sys.stderr)
        sys.exit(1)
