"""Assign patch releases to tested commits, without modifying repository source."""

from __future__ import annotations

import hashlib
import http.client
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any

PROJECT = "native-dlm"
BASE_VERSION = (0, 1, 0)
PREFIX = "python-v"


class ReleaseError(RuntimeError):
    """A release must stop rather than overwrite or guess."""


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ReleaseError(message)


def version_tuple(value: str) -> tuple[int, int, int]:
    require(
        bool(re.fullmatch(r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)", value)),
        "Only three-part stable release versions are supported.",
    )
    major, minor, patch = (int(part) for part in value.split("."))
    return major, minor, patch


def https_json(
    host: str, path: str, payload: dict[str, Any] | None = None, *, missing_ok: bool = False
) -> str | None:
    operation = metadata_operation(host, path, write=payload is not None)
    headers = {"User-Agent": "native-dlm-release", "Accept": "application/json"}
    if payload is not None:
        headers["Content-Type"] = "application/json"
    if host == "api.github.com":
        headers["Authorization"] = f"Bearer {os.environ['GH_TOKEN']}"
        headers["X-GitHub-Api-Version"] = "2022-11-28"
    connection = http.client.HTTPSConnection(host, timeout=30)
    status: int | None = None
    try:
        connection.request(
            "GET" if payload is None else "POST",
            path,
            body=None if payload is None else json.dumps(payload),
            headers=headers,
        )
        response = connection.getresponse()
        status = response.status
        if missing_ok and response.status == 404:
            return None
        require(
            200 <= response.status < 300,
            f"Release metadata API failed ({operation}, HTTP {response.status}); "
            "reconcile remote state before retrying.",
        )
        body = response.read(8_000_001)
        require(len(body) <= 8_000_000, "Release metadata exceeds the safe inventory size.")
        return body.decode("utf-8")
    except (OSError, http.client.HTTPException):
        status_detail = "HTTP status unavailable" if status is None else f"HTTP {status}"
        raise ReleaseError(
            f"Release metadata transport failed ({operation}, {status_detail}); "
            "reconcile remote state before retrying."
        ) from None
    finally:
        connection.close()


def metadata_operation(host: str, path: str, *, write: bool) -> str:
    """Describe only fixed operation categories, never request data."""
    if host == "pypi.org":
        return "PyPI metadata read"
    if host != "api.github.com":
        return "release metadata request"
    route = re.fullmatch(r"/repos/[^/]+/[^/]+/([^?]+)(?:\?.*)?", path)
    if route is None:
        return "GitHub metadata request"
    resource = route[1]
    if write:
        return {
            "git/tags": "GitHub annotated-tag creation",
            "git/refs": "GitHub reference creation",
            "releases": "GitHub release creation",
        }.get(resource, "GitHub metadata write")
    for prefix, category in (
        ("git/", "GitHub tag inventory read"),
        ("actions/", "GitHub CI metadata read"),
        ("compare/", "GitHub comparison read"),
        ("contents/", "GitHub source metadata read"),
        ("releases/", "GitHub release metadata read"),
    ):
        if resource.startswith(prefix):
            return category
    return "GitHub metadata read"


def github(path: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    value: dict[str, Any] = json.loads(https_json("api.github.com", "/" + path, payload) or "")
    require(type(value) is dict, "Invalid GitHub object response.")
    return value


def tag_refs(repo: str) -> list[dict[str, Any]]:
    value: list[dict[str, Any]] = json.loads(
        https_json("api.github.com", f"/repos/{repo}/git/matching-refs/tags/{PREFIX}") or ""
    )
    require(type(value) is list, "Invalid GitHub tag inventory.")
    return value


def pages(path: str, key: str) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for page in range(1, 11):
        response = github(f"{path}&page={page}")
        result.extend(response[key])
        if len(response[key]) < 100:
            return result
    raise ReleaseError("CI history exceeds the API inventory limit; establish a reviewed baseline.")


def pypi(version: str | None = None) -> dict[str, Any] | None:
    suffix = f"/{version}" if version else ""
    response = https_json("pypi.org", f"/pypi/{PROJECT}{suffix}/json", missing_ok=True)
    if response is None:
        return None
    value: dict[str, Any] = json.loads(response)
    require(type(value) is dict, "Invalid PyPI metadata.")
    return value


def trigger(event: dict[str, Any], repo: str) -> dict[str, Any]:
    run = event["workflow_run"]
    require(
        run["conclusion"] == "success"
        and run["event"] == "push"
        and run["head_branch"] == "main"
        and run["head_repository"]["full_name"] == repo,
        "Only successful main push CI from this repository can release.",
    )
    require(bool(re.fullmatch(r"[a-f0-9]{40}", run["head_sha"])), "Invalid tested source SHA.")
    return run


def validate_receipt(receipt: dict[str, Any]) -> None:
    require(
        receipt.get("schema") == 1 and receipt.get("project") == PROJECT, "Invalid release record."
    )
    version_tuple(receipt["version"])
    require(bool(re.fullmatch(r"[a-f0-9]{40}", receipt["source"])), "Invalid release source.")
    require(
        isinstance(receipt["artifact_run"], int) and receipt["artifact_run"] > 0,
        "Invalid artifact run.",
    )
    require(
        bool(re.fullmatch(r"python-release-[a-f0-9]{40}-[1-9]\d*", receipt["artifact"])),
        "Invalid artifact name.",
    )
    files = receipt["files"]
    wheel = f"native_dlm-{receipt['version']}-py3-none-any.whl"
    sdist = f"native_dlm-{receipt['version']}.tar.gz"
    require(
        set(files) == {wheel, sdist}, "Release must contain exactly one expected wheel and sdist."
    )
    require(
        all(
            isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value)
            for value in files.values()
        ),
        "Invalid artifact hashes.",
    )


def records(repo: str) -> list[dict[str, Any]]:
    refs = tag_refs(repo)
    result: list[dict[str, Any]] = []
    for ref in refs:
        require(ref["object"]["type"] == "tag", "Release tags must be immutable annotated records.")
        tag = github(f"repos/{repo}/git/tags/{ref['object']['sha']}")
        receipt = json.loads(tag["message"])
        validate_receipt(receipt)
        require(
            ref["ref"] == f"refs/tags/{PREFIX}{receipt['version']}"
            and tag["object"]["type"] == "commit"
            and tag["object"]["sha"] == receipt["source"],
            "Release tag does not match its record.",
        )
        result.append(receipt)
    require(
        len({item["source"] for item in result}) == len(result), "Duplicate source release records."
    )
    return sorted(result, key=lambda item: version_tuple(item["version"]))


def remote_files(receipt: dict[str, Any], complete: bool = False) -> bool:
    metadata = pypi(receipt["version"])
    uploaded = (
        {}
        if metadata is None
        else {item["filename"]: item["digests"]["sha256"] for item in metadata["urls"]}
    )
    expected = receipt["files"]
    require(
        all(name in expected and expected[name] == digest for name, digest in uploaded.items()),
        "PyPI contains conflicting release files; never overwrite or skip this conflict.",
    )
    done = uploaded == expected
    require(
        not complete or done, "PyPI release is incomplete; rerun the original release workflow."
    )
    return done


def wait_for_pypi(receipt: dict[str, Any]) -> None:
    """Wait for uploaded files to become visible without retrying conflicts or uploads."""
    deadline = time.monotonic() + 120
    while True:
        if remote_files(receipt):
            return
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        print("PyPI metadata is incomplete; checking again in up to 5 seconds.", flush=True)
        time.sleep(min(5, remaining))
        if time.monotonic() >= deadline:
            break
    raise ReleaseError(
        "PyPI release is incomplete after waiting 120 seconds; rerun the original release workflow."
    )


def github_release(repo: str, receipt: dict[str, Any]) -> None:
    tag = PREFIX + receipt["version"]
    digest = hashlib.sha256(json.dumps(receipt, sort_keys=True).encode("utf-8")).hexdigest()
    body = (
        f"Published [{PROJECT} {receipt['version']}]"
        f"(https://pypi.org/project/{PROJECT}/{receipt['version']}/).\n\n"
        f"Tested source: [{receipt['source']}]"
        f"(https://github.com/{repo}/commit/{receipt['source']}).\n\n"
        "Distribution SHA-256 hashes:\n\n"
        + "".join(f"- `{name}`: `{value}`\n" for name, value in sorted(receipt["files"].items()))
        + f"\nRelease record SHA-256: `{digest}`.\n"
    )
    expected = {
        "tag_name": tag,
        "target_commitish": receipt["source"],
        "name": f"{PROJECT} {receipt['version']}",
        "body": body,
        "draft": False,
        "prerelease": False,
    }
    existing = https_json("api.github.com", f"/repos/{repo}/releases/tags/{tag}", missing_ok=True)
    actual = (
        json.loads(existing)
        if existing is not None
        else github(f"repos/{repo}/releases", expected | {"make_latest": "false"})
    )
    require(
        type(actual) is dict and all(actual.get(key) == value for key, value in expected.items()),
        "GitHub Release conflicts with the immutable release record; never overwrite it.",
    )


def choose(
    run: dict[str, Any],
    ledger: list[dict[str, Any]],
    prior_runs: list[dict[str, Any]],
    metadata: dict[str, Any] | None,
) -> dict[str, Any]:
    existing = [item for item in ledger if item["source"] == run["head_sha"]]
    if existing:
        return existing[0]
    by_source = {item["source"]: item for item in ledger}
    for prior in prior_runs:
        if prior["run_number"] >= run["run_number"]:
            continue
        require(
            prior["status"] == "completed",
            "Earlier main CI is unfinished; rerun this release after it finishes.",
        )
        if prior["conclusion"] == "success":
            require(
                prior["head_sha"] in by_source,
                "Earlier successful main CI has no release; rerun its release first.",
            )
            remote_files(by_source[prior["head_sha"]], complete=True)
    for item in ledger:
        remote_files(item, complete=True)
    latest = version_tuple(ledger[-1]["version"]) if ledger else BASE_VERSION
    require(
        latest[:2] == BASE_VERSION[:2],
        "Major/minor version changes require a release design update.",
    )
    if metadata:
        known = {item["version"] for item in ledger} | {"0.1.0"}
        require(
            set(metadata["releases"]) <= known,
            "PyPI has an unrecorded manual release; reconcile versions before publishing.",
        )
    version = f"{latest[0]}.{latest[1]}.{latest[2] + 1}"
    return {"version": version, "source": run["head_sha"]}


def context() -> tuple[str, dict[str, Any]]:
    repo = os.environ["GITHUB_REPOSITORY"]
    require(bool(re.fullmatch(r"[\w.-]+/[\w.-]+", repo)), "Invalid repository identity.")
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))
    run = trigger(event, repo)
    live = github(f"repos/{repo}/actions/runs/{run['id']}")
    trigger({"workflow_run": live}, repo)
    require(
        live["head_sha"] == run["head_sha"]
        and live["workflow_id"] == run["workflow_id"]
        and live["run_attempt"] == run["run_attempt"]
        and live["path"] == ".github/workflows/python-ci.yml",
        "Trigger no longer matches tested CI.",
    )
    return repo, run


def ci_requires_release(repo: str, run: dict[str, Any]) -> bool:
    attempt = run["run_attempt"]
    require(type(attempt) is int and attempt > 0, "Invalid CI attempt.")
    jobs = pages(
        f"repos/{repo}/actions/runs/{run['id']}/attempts/{attempt}/jobs?per_page=100", "jobs"
    )
    checks = [job for job in jobs if job["name"] == "Python checks"]
    require(len(checks) == 1, "CI must have exactly one required Python check.")
    check = checks[0]
    require(
        check["head_sha"] == run["head_sha"]
        and check["run_id"] == run["id"]
        and check["run_attempt"] == attempt
        and check["status"] == "completed"
        and check["conclusion"] == "success",
        "Required Python check does not match the successful tested CI attempt.",
    )
    source_checks = [job for job in jobs if job["name"] == f"Python source {run['head_sha']}"]
    if source_checks:
        require(len(source_checks) == 1, "CI must have exactly one source-specific Python check.")
        check = source_checks[0]
        require(
            check["head_sha"] == run["head_sha"]
            and check["run_id"] == run["id"]
            and check["run_attempt"] == attempt
            and check["status"] == "completed"
            and check["conclusion"] == "success",
            "Source-specific Python check does not match the successful tested CI attempt.",
        )
    markers = [step for step in check["steps"] if step["name"] == "Python release eligible"]
    # Older CI ran Python unconditionally and has no path-eligibility marker.
    if not markers:
        passed = {
            step["name"]
            for step in check["steps"]
            if step["status"] == "completed" and step["conclusion"] == "success"
        }
        require(
            "Require every supported Python version" in passed
            or {"Lint", "Format", "Type check", "Test", "Test release safety", "Build package"}
            <= passed,
            "CI omitted the Python release eligibility check.",
        )
        return True
    require(
        len(markers) == 1
        and markers[0]["status"] == "completed"
        and markers[0]["conclusion"] in {"success", "skipped"},
        "Invalid Python release eligibility check.",
    )
    return markers[0]["conclusion"] == "success"


def plan(repo: str, run: dict[str, Any]) -> dict[str, Any]:
    require(
        ci_requires_release(repo, run),
        "Python build inputs did not change; no release is permitted.",
    )
    ledger = records(repo)
    prior = pages(
        f"repos/{repo}/actions/workflows/{run['workflow_id']}/runs?event=push&branch=main&per_page=100",
        "workflow_runs",
    )
    require(
        len(prior) < 1000,
        "CI history exceeds the API inventory limit; establish a reviewed release baseline.",
    )
    released_sources = {item["source"] for item in ledger}
    relevant_prior = [
        item
        for item in prior
        if not (
            item["run_number"] < run["run_number"]
            and item["status"] == "completed"
            and item["conclusion"] == "success"
            and item["head_sha"] not in released_sources
            and not ci_requires_release(repo, item)
        )
    ]
    chosen = choose(run, ledger, relevant_prior, pypi())
    if ledger and "files" not in chosen:
        comparison = github(f"repos/{repo}/compare/{ledger[-1]['source']}...{run['head_sha']}")
        require(
            comparison["status"] == "ahead", "Refusing an out-of-order or rewritten-main release."
        )
    comparison = github(f"repos/{repo}/compare/{run['head_sha']}...main")
    require(comparison["status"] in {"ahead", "identical"}, "Tested source is no longer on main.")
    return chosen


def verify_local(directory: Path, receipt: dict[str, Any]) -> None:
    validate_receipt(receipt)
    require(
        {item.name for item in directory.iterdir()} - {".gitignore"}
        == set(receipt["files"]) | {"release.json"},
        "Unexpected artifact contents.",
    )
    for name, digest in receipt["files"].items():
        path = directory / name
        require(path.is_file() and not path.is_symlink(), "Invalid distribution file.")
        with path.open("rb") as stream:
            require(
                hashlib.file_digest(stream, "sha256").hexdigest() == digest,
                "Artifact bytes do not match the immutable release record.",
            )


def main() -> None:
    command = sys.argv[1]
    if command == "manifest":
        directory = Path(sys.argv[2])
        event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))
        run = trigger(event, os.environ["GITHUB_REPOSITORY"])
        receipt = {
            "schema": 1,
            "project": PROJECT,
            "version": os.environ["RELEASE_VERSION"],
            "source": run["head_sha"],
            "ci_run": run["id"],
            "ci_number": run["run_number"],
            "artifact_run": int(os.environ["GITHUB_RUN_ID"]),
            "artifact": os.environ["RELEASE_ARTIFACT"],
            "files": {
                path.name: hashlib.sha256(path.read_bytes()).hexdigest()
                for path in directory.iterdir()
                if path.is_file() and path.name != ".gitignore"
            },
        }
        validate_receipt(receipt)
        (directory / "release.json").write_text(
            json.dumps(receipt, sort_keys=True), encoding="utf-8"
        )
        return
    repo, run = context()
    if command == "eligible":
        required = str(ci_requires_release(repo, run)).lower()
        with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as output:
            output.write(f"release={required}\n")
        return
    if command == "plan":
        chosen = plan(repo, run)
        existing = "files" in chosen
        chosen.setdefault("artifact_run", int(os.environ["GITHUB_RUN_ID"]))
        chosen.setdefault(
            "artifact", f"python-release-{run['head_sha']}-{os.environ['GITHUB_RUN_ATTEMPT']}"
        )
        outputs = {key: chosen[key] for key in ("version", "source", "artifact", "artifact_run")}
        outputs["existing"] = str(existing).lower()
        with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as output:
            output.writelines(f"{key}={value}\n" for key, value in outputs.items())
        return
    directory = Path(sys.argv[2])
    receipt = json.loads((directory / "release.json").read_text(encoding="utf-8"))
    verify_local(directory, receipt)
    require(
        receipt["source"] == run["head_sha"], "Artifact is not from the triggering tested source."
    )
    if command == "reserve":
        chosen = plan(repo, run)
        require(
            chosen["version"] == receipt["version"],
            "Release assignment changed; no tag was overwritten.",
        )
        if "files" in chosen:
            require(chosen == receipt, "Existing tag conflicts with rebuilt artifacts.")
            return
        require(
            receipt["artifact_run"] == int(os.environ["GITHUB_RUN_ID"]),
            "Artifact is from another run.",
        )
        tag = github(
            f"repos/{repo}/git/tags",
            {
                "tag": PREFIX + receipt["version"],
                "message": json.dumps(receipt, sort_keys=True),
                "object": receipt["source"],
                "type": "commit",
            },
        )
        github(
            f"repos/{repo}/git/refs",
            {"ref": f"refs/tags/{PREFIX}{receipt['version']}", "sha": tag["sha"]},
        )
        return
    require(command in {"verify", "complete", "github-release"}, "Unknown release command.")
    ledger = records(repo)
    require(receipt in ledger, "Artifact has no matching immutable release tag.")
    if command == "complete":
        wait_for_pypi(receipt)
        return
    remote_files(receipt, complete=command == "github-release")
    if command == "github-release":
        github_release(repo, receipt)


if __name__ == "__main__":
    try:
        main()
    except (
        ReleaseError,
        KeyError,
        ValueError,
        TypeError,
        OSError,
        http.client.HTTPException,
    ) as error:
        # Do not print provider responses, tokens, or untrusted JSON values.
        message = (
            str(error)
            if isinstance(error, ReleaseError)
            else "Invalid release state or unavailable service."
        )
        print(f"::error::{message}", file=sys.stderr)
        sys.exit(1)
