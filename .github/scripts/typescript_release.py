"""Reserve and verify immutable npm releases for tested TypeScript commits."""

from __future__ import annotations

import base64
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
PREFIX = "typescript-v"


class ReleaseError(RuntimeError):
    pass


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ReleaseError(message)


def request(
    host: str, path: str, data: dict[str, Any] | None = None
) -> dict[str, Any] | list[Any] | None:
    headers = {"User-Agent": "native-dlm-typescript-release", "Accept": "application/json"}
    if host == "api.github.com":
        headers["Authorization"] = f"Bearer {os.environ['GH_TOKEN']}"
        headers["X-GitHub-Api-Version"] = "2022-11-28"
    if data is not None:
        headers["Content-Type"] = "application/json"
    connection = http.client.HTTPSConnection(host, timeout=30)
    try:
        connection.request(
            "POST" if data is not None else "GET",
            path,
            json.dumps(data) if data is not None else None,
            headers,
        )
        response = connection.getresponse()
        if response.status == 404:
            return None
        require(200 <= response.status < 300, "Release metadata request failed.")
        content = response.read(8_000_001)
        require(len(content) <= 8_000_000, "Release metadata exceeds the safe size.")
        value = json.loads(content)
        require(isinstance(value, (dict, list)), "Invalid release metadata.")
        return value
    finally:
        connection.close()


def github(path: str, data: dict[str, Any] | None = None) -> dict[str, Any] | list[Any] | None:
    return request("api.github.com", "/" + path, data)


def version(value: str) -> tuple[int, int, int]:
    require(
        bool(re.fullmatch(r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)", value)), "Invalid version."
    )
    parts = value.split(".")
    return int(parts[0]), int(parts[1]), int(parts[2])


def validate_receipt(receipt: dict[str, Any]) -> None:
    require(
        receipt.get("schema") == 1 and receipt.get("project") == PROJECT, "Invalid release record."
    )
    version(receipt["version"])
    require(bool(re.fullmatch(r"[a-f0-9]{40}", receipt["source"])), "Invalid release source.")
    require(
        type(receipt["artifact_run"]) is int and receipt["artifact_run"] > 0,
        "Invalid artifact run.",
    )
    require(
        bool(
            re.fullmatch(rf"typescript-release-{receipt['source']}-[1-9]\d*", receipt["artifact"])
        ),
        "Invalid artifact name.",
    )
    require(receipt["filename"] == f"{PROJECT}-{receipt['version']}.tgz", "Invalid package name.")
    require(bool(re.fullmatch(r"[a-f0-9]{64}", receipt["sha256"])), "Invalid package hash.")
    require(
        bool(re.fullmatch(r"sha512-[A-Za-z0-9+/]{86}==", receipt["integrity"])),
        "Invalid package integrity.",
    )


def context() -> tuple[str, dict[str, Any]]:
    repo = os.environ["GITHUB_REPOSITORY"]
    require(bool(re.fullmatch(r"[\w.-]+/[\w.-]+", repo)), "Invalid repository identity.")
    run = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))[
        "workflow_run"
    ]
    require(
        run["conclusion"] == "success"
        and run["event"] == "push"
        and run["head_branch"] == "main"
        and run["head_repository"]["full_name"] == repo
        and bool(re.fullmatch(r"[a-f0-9]{40}", run["head_sha"])),
        "Only successful main-push CI may release.",
    )
    live = github(f"repos/{repo}/actions/runs/{run['id']}")
    require(
        live is not None
        and all(
            live.get(key) == run.get(key)
            for key in (
                "id",
                "head_sha",
                "workflow_id",
                "run_attempt",
                "event",
                "conclusion",
                "head_branch",
            )
        )
        and live.get("path") == ".github/workflows/typescript-ci.yml",
        "CI run does not match the trigger.",
    )
    jobs = github(
        f"repos/{repo}/actions/runs/{run['id']}/attempts/{run['run_attempt']}/jobs?per_page=100"
    )
    require(
        isinstance(jobs, dict) and jobs.get("total_count", 101) <= 100, "Invalid CI job inventory."
    )
    checks = [job for job in jobs["jobs"] if job["name"] == "TypeScript checks"]
    require(
        len(checks) == 1
        and checks[0]["head_sha"] == run["head_sha"]
        and checks[0]["run_id"] == run["id"]
        and checks[0]["run_attempt"] == run["run_attempt"]
        and checks[0]["status"] == "completed"
        and checks[0]["conclusion"] == "success"
        and any(
            step["name"] == "TypeScript release eligible" and step["conclusion"] == "success"
            for step in checks[0]["steps"]
        ),
        "Required TypeScript checks did not pass for the tested commit.",
    )
    return repo, run


def records(repo: str) -> list[dict[str, Any]]:
    refs = github(f"repos/{repo}/git/matching-refs/tags/{PREFIX}")
    require(isinstance(refs, list), "Invalid release tag inventory.")
    result = []
    for ref in refs:
        require(ref["object"]["type"] == "tag", "Release tags must be annotated records.")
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
    require(len({item["source"] for item in result}) == len(result), "Duplicate release sources.")
    require(len({item["version"] for item in result}) == len(result), "Duplicate release versions.")
    return sorted(result, key=lambda item: version(item["version"]))


def remote(receipt: dict[str, Any]) -> bool:
    metadata = request("registry.npmjs.org", f"/{PROJECT}/{receipt['version']}")
    if metadata is None:
        return False
    require(
        isinstance(metadata, dict)
        and isinstance(metadata.get("dist"), dict)
        and metadata.get("name") == PROJECT
        and metadata.get("version") == receipt["version"]
        and metadata.get("dist", {}).get("integrity") == receipt["integrity"],
        "npm contains a conflicting release; do not overwrite it.",
    )
    return True


def check_package_inventory(ledger: list[dict[str, Any]]) -> None:
    metadata = request("registry.npmjs.org", f"/{PROJECT}")
    if metadata is not None:
        require(
            isinstance(metadata, dict) and isinstance(metadata.get("versions"), dict),
            "Invalid npm package inventory.",
        )
        versions = metadata["versions"]
        allowed = {item["version"] for item in ledger}
        if "0.1.0" in versions:
            baseline = versions["0.1.0"]
            require(
                isinstance(baseline, dict)
                and isinstance(baseline.get("dist"), dict)
                and bool(os.environ.get("NPM_BASELINE_INTEGRITY"))
                and baseline["dist"].get("integrity") == os.environ["NPM_BASELINE_INTEGRITY"],
                "The npm bootstrap version requires a verified baseline integrity.",
            )
            allowed.add("0.1.0")
        require(
            set(versions) <= allowed,
            "npm contains an unrecorded release; reconcile package ownership before publishing.",
        )


def plan(repo: str, run: dict[str, Any]) -> dict[str, Any]:
    ledger = records(repo)
    existing = [item for item in ledger if item["source"] == run["head_sha"]]
    if existing:
        return existing[0]
    prior = []
    for page in range(1, 11):
        response = github(
            f"repos/{repo}/actions/workflows/{run['workflow_id']}/runs?event=push&branch=main&per_page=100&page={page}"
        )
        require(isinstance(response, dict), "Invalid CI run inventory.")
        prior.extend(response["workflow_runs"])
        if len(response["workflow_runs"]) < 100:
            break
    else:
        raise ReleaseError("CI history exceeds the inventory limit.")
    by_source = {item["source"]: item for item in ledger}
    for item in prior:
        if item["run_number"] >= run["run_number"]:
            continue
        require(item["status"] == "completed", "Earlier TypeScript CI has not completed.")
        if item["conclusion"] == "success":
            require(
                item["head_sha"] in by_source,
                "An earlier successful TypeScript CI has not released.",
            )
            require(remote(by_source[item["head_sha"]]), "An earlier npm release is incomplete.")
    for item in ledger:
        require(remote(item), "An earlier npm release is incomplete.")
    check_package_inventory(ledger)
    if ledger:
        comparison = github(f"repos/{repo}/compare/{ledger[-1]['source']}...{run['head_sha']}")
        require(comparison["status"] == "ahead", "Release source is out of order.")
    comparison = github(f"repos/{repo}/compare/{run['head_sha']}...main")
    require(comparison["status"] in {"ahead", "identical"}, "Tested source is no longer on main.")
    latest = version(ledger[-1]["version"]) if ledger else (0, 1, 0)
    require(latest[:2] == (0, 1), "Major or minor releases require a reviewed design.")
    return {"version": f"0.1.{latest[2] + 1}", "source": run["head_sha"]}


def verify_local(directory: Path, receipt: dict[str, Any]) -> None:
    validate_receipt(receipt)
    require(
        {item.name for item in directory.iterdir()} == {receipt["filename"], "release.json"},
        "Unexpected release files.",
    )
    package = directory / receipt["filename"]
    require(package.is_file() and not package.is_symlink(), "Invalid package file.")
    content = package.read_bytes()
    require(
        hashlib.sha256(content).hexdigest() == receipt["sha256"], "Package hash does not match."
    )
    require(
        "sha512-" + base64.b64encode(hashlib.sha512(content).digest()).decode()
        == receipt["integrity"],
        "Package integrity does not match.",
    )


def output(values: dict[str, Any]) -> None:
    with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as file:
        file.writelines(f"{key}={value}\n" for key, value in values.items())


def main() -> None:
    command = sys.argv[1]
    repo, run = context()
    if command == "plan":
        chosen = plan(repo, run)
        existing = "filename" in chosen
        chosen.setdefault("artifact_run", int(os.environ["GITHUB_RUN_ID"]))
        chosen.setdefault(
            "artifact", f"typescript-release-{run['head_sha']}-{os.environ['GITHUB_RUN_ATTEMPT']}"
        )
        output(
            {key: chosen[key] for key in ("version", "source", "artifact", "artifact_run")}
            | {"existing": str(existing).lower()}
        )
        return
    directory = Path(sys.argv[2])
    if command == "manifest":
        files = list(directory.iterdir())
        require(len(files) == 1 and files[0].is_file(), "Expected one npm package.")
        content = files[0].read_bytes()
        receipt = {
            "schema": 1,
            "project": PROJECT,
            "version": os.environ["RELEASE_VERSION"],
            "source": run["head_sha"],
            "artifact_run": int(os.environ["GITHUB_RUN_ID"]),
            "artifact": os.environ["RELEASE_ARTIFACT"],
            "filename": files[0].name,
            "sha256": hashlib.sha256(content).hexdigest(),
            "integrity": "sha512-" + base64.b64encode(hashlib.sha512(content).digest()).decode(),
        }
        validate_receipt(receipt)
        (directory / "release.json").write_text(
            json.dumps(receipt, sort_keys=True), encoding="utf-8"
        )
        return
    receipt = json.loads((directory / "release.json").read_text(encoding="utf-8"))
    verify_local(directory, receipt)
    require(receipt["source"] == run["head_sha"], "Artifact is not from tested source.")
    if command == "reserve":
        chosen = plan(repo, run)
        require(
            chosen["version"] == receipt["version"] and "filename" not in chosen,
            "Release assignment changed.",
        )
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
    require(receipt in records(repo), "Artifact has no matching immutable release tag.")
    require(command in {"verify", "complete", "github-release"}, "Unknown release command.")
    if command == "verify":
        output({"published": str(remote(receipt)).lower(), "filename": receipt["filename"]})
        return
    if command == "complete":
        for _ in range(24):
            if remote(receipt):
                return
            time.sleep(5)
        raise ReleaseError("npm release is not visible; rerun the original release.")
    require(remote(receipt), "npm release is incomplete.")
    tag_name = PREFIX + receipt["version"]
    body = (
        f"Published {PROJECT} {receipt['version']}.\n\n"
        f"Tested source: {receipt['source']}\n\nSHA-256: `{receipt['sha256']}`\n"
    )
    expected = {
        "tag_name": tag_name,
        "name": f"{PROJECT} {receipt['version']}",
        "body": body,
        "draft": False,
        "prerelease": False,
    }
    release = github(f"repos/{repo}/releases/tags/{tag_name}")
    if release is None:
        release = github(
            f"repos/{repo}/releases",
            expected | {"target_commitish": receipt["source"], "make_latest": "false"},
        )
    require(
        isinstance(release, dict)
        and all(release.get(key) == value for key, value in expected.items()),
        "GitHub Release conflicts with the release record.",
    )


if __name__ == "__main__":
    try:
        main()
    except (
        ReleaseError,
        KeyError,
        TypeError,
        ValueError,
        OSError,
        http.client.HTTPException,
    ) as error:
        message = (
            str(error)
            if isinstance(error, ReleaseError)
            else "Invalid release state or unavailable service."
        )
        print(f"::error::{message}", file=sys.stderr)
        sys.exit(1)
