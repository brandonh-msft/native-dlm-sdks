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
from pathlib import Path
from typing import Any, cast

import python_release
import typescript_release

PROJECT = "native-dlm"
NPM_PACKAGE = "@brandonh-msft/native-dlm"
NPM_TARBALL_PREFIX = NPM_PACKAGE.removeprefix("@").replace("/", "-")
TAG_PREFIX = "synchronized-v"
BASE_VERSION = (0, 1, 0)
PACKAGES = ("python", "typescript")
WORKFLOWS = {
    "python": (".github/workflows/python-ci.yml", "Python checks", "Python release eligible"),
    "typescript": (
        ".github/workflows/typescript-ci.yml",
        "TypeScript checks",
        "TypeScript release eligible",
    ),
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


def validate_receipt(receipt: dict[str, Any]) -> None:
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
        and receipt.get("schema") == 1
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
        type(ci_runs_value) is dict and set(cast("dict[str, Any]", ci_runs_value)) == set(PACKAGES),
        "Invalid synchronized CI run inventory.",
    )
    ci_runs = cast("dict[str, Any]", ci_runs_value)
    for package in PACKAGES:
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
        and set(cast("dict[str, Any]", package_records_value)) == set(PACKAGES),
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
    """Assign one patch version to both packages when either SDK changed."""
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
    versions = [
        version_tuple(item["version"])
        for item in [*python_records, *typescript_records, *synchronized_records]
    ]
    latest = max(versions, default=BASE_VERSION)
    baseline = ".".join(str(part) for part in BASE_VERSION)
    if source_versions is None:
        source_versions = dict.fromkeys(PACKAGES, baseline)
    if previous_versions is None:
        previous_versions = dict.fromkeys(PACKAGES, baseline)
    require(
        set(source_versions) == set(PACKAGES) and set(previous_versions) == set(PACKAGES),
        "Manifest versions must cover every supported SDK.",
    )
    current_versions = {name: version_tuple(source_versions[name]) for name in PACKAGES}
    old_versions = {name: version_tuple(previous_versions[name]) for name in PACKAGES}
    require(
        all(current_versions[name] >= old_versions[name] for name in PACKAGES),
        "A source package version was downgraded.",
    )
    requested = {
        current_versions[name] for name in PACKAGES if current_versions[name] != old_versions[name]
    }
    require(len(requested) <= 1, "Source manifests request incompatible versions.")
    if requested:
        selected = next(iter(requested))
        require(
            selected > latest, "Requested source version is already used or below release history."
        )
    else:
        selected = (latest[0], latest[1], latest[2] + 1)
    assigned = ".".join(str(part) for part in selected)
    return {
        "version": assigned,
        "source": source,
        "packages": {package: {"version": assigned} for package in PACKAGES},
    }


def github(path: str, payload: dict[str, Any] | None = None) -> dict[str, Any] | list[Any] | None:
    return python_release.github(path, payload)


def source_versions(repo: str, source: str) -> dict[str, str]:
    require(bool(re.fullmatch(r"[a-f0-9]{40}", source)), "Invalid manifest source SHA.")
    contents: dict[str, str] = {}
    for package, path in (
        ("python", "python/pyproject.toml"),
        ("typescript", "typescript/package.json"),
    ):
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
    return {
        "python": string_value(python_project.get("version"), "Invalid Python source version."),
        "typescript": string_value(
            typescript_project.get("version"), "Invalid TypeScript source version."
        ),
    }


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
        require(200 <= response.status < 300, "GitHub Packages metadata request failed.")
        body = response.read(8_000_001)
        require(len(body) <= 8_000_000, "GitHub Packages metadata exceeds the safe inventory size.")
        value = json.loads(body)
        require(type(value) is dict, "Invalid GitHub Packages metadata.")
        return value
    finally:
        connection.close()


def github_package_metadata(version: str | None = None) -> dict[str, Any] | None:
    path = "/@brandonh-msft%2fnative-dlm"
    if version is not None:
        path += f"/{version}"
    return github_package_request(path)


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
    return repo, run


def list_ci_runs(repo: str, workflow_path: str, source: str) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for page in range(1, 11):
        response = github(
            f"repos/{repo}/actions/workflows/{Path(workflow_path).name}/runs"
            f"?head_sha={source}&event=push&branch=main&per_page=100&page={page}"
        )
        require(isinstance(response, dict), "Invalid SDK CI run inventory.")
        response_object = cast("dict[str, Any]", response)
        run_values = response_object.get("workflow_runs")
        require(isinstance(run_values, list), "Invalid SDK CI run inventory.")
        runs = cast("list[dict[str, Any]]", run_values)
        result.extend(runs)
        if len(runs) < 100:
            return result
    raise ReleaseError("SDK CI run history exceeds the inventory limit.")


def latest_ci_run(
    repo: str, package: str, source: str, triggering_run: dict[str, Any]
) -> dict[str, Any] | None:
    path = WORKFLOWS[package][0]
    runs = list_ci_runs(repo, path, source)
    if triggering_run.get("path") == path:
        runs = [run for run in runs if run.get("id") != triggering_run.get("id")]
        runs.append(triggering_run)
    matching = [run for run in runs if valid_run(run, repo, path) and run.get("head_sha") == source]
    if not matching:
        return None
    matching.sort(key=lambda item: (item.get("run_number", 0), item.get("run_attempt", 0)))
    return matching[-1]


def ci_check(repo: str, package: str, run: dict[str, Any]) -> tuple[bool, dict[str, Any]]:
    workflow_path, job_name, marker_name = WORKFLOWS[package]
    require(
        valid_run(run, repo, workflow_path)
        and run.get("status") == "completed"
        and run.get("conclusion") == "success",
        "Both SDK CI runs must pass on the same main commit.",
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


def paired_ci_runs(repo: str, trigger: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    source = trigger["head_sha"]
    deadline = time.monotonic() + 1500
    while True:
        python_run = latest_ci_run(repo, "python", source, trigger)
        typescript_run = latest_ci_run(repo, "typescript", source, trigger)
        if (
            python_run is not None
            and typescript_run is not None
            and python_run.get("status") == "completed"
            and typescript_run.get("status") == "completed"
        ):
            require(
                python_run.get("conclusion") == "success"
                and typescript_run.get("conclusion") == "success",
                "Both SDK CI runs must pass on the same main commit.",
            )
            return python_run, typescript_run
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ReleaseError("Matching SDK CI runs did not both complete within 25 minutes.")
        print("Waiting for both SDK CI runs to finish for the tested commit.", flush=True)
        time.sleep(min(15, remaining))


def tag_refs(repo: str) -> list[dict[str, Any]]:
    response = python_release.https_json(
        "api.github.com", f"/repos/{repo}/git/matching-refs/tags/{TAG_PREFIX}"
    )
    refs = json.loads(response or "")
    require(isinstance(refs, list), "Invalid synchronized tag inventory.")
    return [object_value(ref, "Invalid synchronized tag reference.") for ref in refs]


def records(repo: str) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for raw_ref in tag_refs(repo):
        ref_value = object_value(raw_ref, "Invalid synchronized tag reference.")
        ref_object_value = ref_value.get("object")
        ref_object = object_value(ref_object_value, "Synchronized tags must be annotated records.")
        if ref_object.get("type") != "tag":
            raise ReleaseError("Synchronized tags must be annotated records.")
        ref_sha = string_value(ref_object.get("sha"), "Invalid synchronized tag object reference.")
        tag_value = github(f"repos/{repo}/git/tags/{ref_sha}")
        tag = object_value(tag_value, "Invalid synchronized tag object.")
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


def synchronized_typescript_remote(receipt: dict[str, Any]) -> bool:
    metadata = github_package_metadata(receipt["version"])
    if metadata is None:
        return False
    expected = package_record(receipt, "typescript")
    require(
        metadata.get("name") == NPM_PACKAGE
        and metadata.get("version") == expected["version"]
        and isinstance(metadata.get("dist"), dict)
        and metadata["dist"].get("integrity") == expected["integrity"],
        "GitHub Packages contains a conflicting synchronized release.",
    )
    return True


def registry_inventory(
    python_records: list[dict[str, Any]],
    typescript_records: list[dict[str, Any]],
    synchronized_records: list[dict[str, Any]],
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
        versions_value = package_metadata.get("versions")
        require(
            type(versions_value) is dict
            and set(cast("dict[str, Any]", versions_value)) <= allowed_github_packages,
            "GitHub Packages contains an unrecorded release; reconcile package ownership.",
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
        else:
            python_release.remote_files(package_record(record, "python"), complete=True)
            require(
                synchronized_typescript_remote(record),
                "An earlier synchronized GitHub Packages release is incomplete.",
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
    legacy_sources = {
        item["source"] for item in (python_records if package == "python" else typescript_records)
    }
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
            require(
                run["head_sha"] in legacy_sources | synced_sources,
                f"Earlier successful {package} CI has no verified release; reconcile it first.",
            )


def plan(repo: str, trigger: dict[str, Any]) -> dict[str, Any] | None:
    python_run, typescript_run = paired_ci_runs(repo, trigger)
    python_eligible, python_executed = ci_state(repo, "python", python_run)
    typescript_eligible, typescript_executed = ci_state(repo, "typescript", typescript_run)
    eligible = {"python": python_eligible, "typescript": typescript_eligible}
    if not any(eligible.values()):
        return None
    require(
        python_executed and typescript_executed,
        "Both SDK CI matrix checks must execute for a synchronized release.",
    )
    source = trigger["head_sha"]
    comparison = github(f"repos/{repo}/compare/{source}...main")
    require(
        isinstance(comparison, dict) and comparison.get("status") in {"ahead", "identical"},
        "Both SDKs must be built from a tested source that remains on main.",
    )
    python_records = python_release.records(repo)
    typescript_records = typescript_release.records(repo)
    synchronized_records = records(repo)
    current = next((item for item in synchronized_records if item["source"] == source), None)
    for item in synchronized_records:
        if any(
            item["version"] == historical["version"]
            for historical in [*python_records, *typescript_records]
        ):
            raise ReleaseError("Synchronized version conflicts with an independent release tag.")
    if current is None:
        for history_record in [*python_records, *typescript_records, *synchronized_records]:
            comparison = github(f"repos/{repo}/compare/{history_record['source']}...{source}")
            require(
                isinstance(comparison, dict) and comparison.get("status") in {"ahead", "identical"},
                "Release source is out of order or main history was rewritten.",
            )
    verify_history(python_records, typescript_records, synchronized_records, current)
    registry_inventory(python_records, typescript_records, synchronized_records)
    if current is not None:
        return current
    for package, run in (("python", python_run), ("typescript", typescript_run)):
        prior_ci_history(
            repo,
            package,
            run,
            python_records,
            typescript_records,
            synchronized_records,
        )
    current_versions = source_versions(repo, source)
    previous_versions = (
        source_versions(repo, synchronized_records[-1]["source"]) if synchronized_records else None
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
    require(assigned is not None, "No SDK package is eligible for release.")
    return cast("dict[str, Any]", assigned) | {
        "source_versions": current_versions,
        "ci_runs": {
            "python": {"id": python_run["id"], "attempt": python_run["run_attempt"]},
            "typescript": {
                "id": typescript_run["id"],
                "attempt": typescript_run["run_attempt"],
            },
        },
    }


def verify_local(directory: Path, receipt: dict[str, Any]) -> None:
    validate_receipt(receipt)
    require(
        {item.name for item in directory.iterdir()} == {"python", "typescript", "release.json"},
        "Synchronized artifact has unexpected contents.",
    )
    for package in PACKAGES:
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


def manifest(directory: Path) -> None:
    source = os.environ["SOURCE_SHA"]
    assigned = os.environ["RELEASE_VERSION"]
    artifact_run = int(os.environ["GITHUB_RUN_ID"])
    attempt = int(os.environ["GITHUB_RUN_ATTEMPT"])
    receipt: dict[str, Any] = {
        "schema": 1,
        "project": PROJECT,
        "version": assigned,
        "source": source,
        "artifact_run": artifact_run,
        "artifact": artifact_name(source, artifact_run, attempt),
        "ci_runs": {
            "python": {
                "id": int(os.environ["PYTHON_CI_RUN_ID"]),
                "attempt": int(os.environ["PYTHON_CI_RUN_ATTEMPT"]),
            },
            "typescript": {
                "id": int(os.environ["TYPESCRIPT_CI_RUN_ID"]),
                "attempt": int(os.environ["TYPESCRIPT_CI_RUN_ATTEMPT"]),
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
        receipt["artifact_run"] == int(os.environ["GITHUB_RUN_ID"])
        and receipt["artifact"]
        == artifact_name(
            receipt["source"],
            int(os.environ["GITHUB_RUN_ID"]),
            int(os.environ["GITHUB_RUN_ATTEMPT"]),
        ),
        "Artifact is from another run or attempt.",
    )
    tag_object_value = github(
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
    github(
        f"repos/{repo}/git/refs",
        {"ref": f"refs/tags/{TAG_PREFIX}{receipt['version']}", "sha": tag_object["sha"]},
    )


def wait_for_package(receipt: dict[str, Any], package: str) -> None:
    deadline = time.monotonic() + 120
    while True:
        complete = (
            python_release.remote_files(package_record(receipt, package))
            if package == "python"
            else synchronized_typescript_remote(receipt)
        )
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


def create_github_release(repo: str, receipt: dict[str, Any]) -> None:
    tag_name = TAG_PREFIX + receipt["version"]
    hashes = [
        f"- {package}: `{name}` — SHA-256 `{digest}`"
        for package in PACKAGES
        for name, digest in sorted(receipt["packages"][package]["files"].items())
    ]
    body = (
        f"Published all supported {PROJECT} SDK packages at version {receipt['version']}.\n\n"
        f"Tested source: {receipt['source']}\n\n"
        "Distribution hashes:\n" + "\n".join(hashes)
    )
    expected = {
        "tag_name": tag_name,
        "target_commitish": receipt["source"],
        "name": f"{PROJECT} {receipt['version']}",
        "body": body,
        "draft": False,
        "prerelease": False,
    }
    existing = python_release.https_json(
        "api.github.com", f"/repos/{repo}/releases/tags/{tag_name}", missing_ok=True
    )
    if existing is None:
        actual = github(f"repos/{repo}/releases", expected | {"make_latest": "false"})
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


def main() -> None:
    command = sys.argv[1]
    if command == "manifest":
        manifest(Path(sys.argv[2]))
        return
    repo, trigger = trigger_context()
    if command == "plan":
        chosen = plan(repo, trigger)
        if chosen is None:
            output({"release": "false"})
            return
        existing = "ci_runs" in chosen and "packages" in chosen and "artifact_run" in chosen
        if existing:
            artifact_run = chosen["artifact_run"]
            artifact = chosen["artifact"]
        else:
            artifact_run = int(os.environ["GITHUB_RUN_ID"])
            artifact = artifact_name(
                trigger["head_sha"], artifact_run, int(os.environ["GITHUB_RUN_ATTEMPT"])
            )
        output(
            {
                "release": "true",
                "version": chosen["version"],
                "source": chosen["source"],
                "artifact": artifact,
                "artifact_run": artifact_run,
                "existing": str(existing).lower(),
                "python_ci_run_id": chosen["ci_runs"]["python"]["id"],
                "python_ci_run_attempt": chosen["ci_runs"]["python"]["attempt"],
                "typescript_ci_run_id": chosen["ci_runs"]["typescript"]["id"],
                "typescript_ci_run_attempt": chosen["ci_runs"]["typescript"]["attempt"],
                "python_source_version": chosen.get("source_versions", {}).get("python", ""),
                "typescript_source_version": chosen.get("source_versions", {}).get(
                    "typescript", ""
                ),
            }
        )
        return
    directory = Path(sys.argv[2])
    receipt = read_receipt(directory)
    require(
        receipt["source"] == trigger["head_sha"],
        "Artifact is not from the triggering tested source.",
    )
    if command == "reserve":
        reserve(repo, trigger, receipt)
        return
    current = next((item for item in records(repo) if item == receipt), None)
    require(current is not None, "Artifact has no matching synchronized immutable tag.")
    if command in {"verify-python", "verify-typescript"}:
        package = command.removeprefix("verify-")
        complete = (
            python_release.remote_files(package_record(receipt, package))
            if package == "python"
            else synchronized_typescript_remote(receipt)
        )
        output({"published": str(complete).lower()})
        return
    if command in {"complete-python", "complete-typescript"}:
        wait_for_package(receipt, command.removeprefix("complete-"))
        return
    if command == "github-release":
        for package in PACKAGES:
            complete = (
                python_release.remote_files(package_record(receipt, package), complete=True)
                if package == "python"
                else synchronized_typescript_remote(receipt)
            )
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
