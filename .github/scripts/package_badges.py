"""Publish verified GitHub Packages badge snapshots on a separate branch."""

import base64
import http.client
import json
import os
import re
import sys
import xml.etree.ElementTree as ET
from datetime import UTC, datetime
from typing import Any

import python_release
import synchronized_release as release
import typescript_release

REPOSITORY = "brandonh-msft/native-dlm-sdks"
BRANCH = "package-badge-snapshots"
PACKAGES = {"typescript": "npm verified", "dotnet": "nuget verified"}
ERRORS = (
    release.ReleaseError,
    python_release.ReleaseError,
    typescript_release.ReleaseError,
    KeyError,
    ValueError,
    OSError,
    http.client.HTTPException,
    ET.ParseError,
)


def latest_completed_receipt(repo: str) -> dict[str, Any]:
    for receipt in reversed(release.records(repo)):
        if receipt["schema"] != 2:
            continue
        path = f"/repos/{repo}/releases/tags/{release.TAG_PREFIX}{receipt['version']}"
        value = python_release.https_json("api.github.com", path, missing_ok=True)
        if value is None:
            continue
        actual = release.object_value(json.loads(value), "Invalid GitHub release.")
        expected = release.github_release_metadata(receipt)
        release.require(
            all(actual.get(key) == value for key, value in expected.items()),
            "GitHub release does not match the immutable receipt.",
        )
        return receipt
    raise release.ReleaseError("No completed synchronized release is available.")


def snapshots(receipt: dict[str, Any], verified_at: str) -> tuple[dict[str, Any], bool]:
    results: dict[str, Any] = {}
    failed = False
    for package, label in PACKAGES.items():
        try:
            if not release.remote_package(receipt, package):
                raise release.ReleaseError("The package is absent.")
        except ERRORS:
            results[package] = {
                "schemaVersion": 1,
                "label": label,
                "message": "verification failed",
                "isError": True,
            }
            failed = True
        else:
            results[package] = {
                "schemaVersion": 1,
                "label": label,
                "message": f"v{receipt['version']}",
                "color": "blue",
            }
    results["metadata"] = {
        "checkStartedAt": verified_at,
        "release": f"{release.TAG_PREFIX}{receipt['version']}",
        "packages": {
            name: "failed" if badge.get("isError") else "verified"
            for name, badge in results.items()
        },
    }
    return results, failed


def publish(repo: str, source: str, badges: dict[str, Any]) -> None:
    release.require(repo == REPOSITORY, "Badge snapshots require the configured repository.")
    release.require(bool(re.fullmatch(r"[a-f0-9]{40}", source)), "Invalid snapshot source.")
    release.require(bool(os.environ.get("RELEASE_APP_TOKEN")), "Badge App token is required.")
    ref = python_release.https_json(
        "api.github.com", f"/repos/{repo}/git/ref/heads/{BRANCH}", missing_ok=True
    )
    if ref is None:
        release.github_tag_write(
            f"repos/{repo}/git/refs", {"ref": f"refs/heads/{BRANCH}", "sha": source}
        )
        head = source
    else:
        ref_object = release.object_value(json.loads(ref), "Invalid badge branch.")
        head = release.object_value(ref_object.get("object"), "Invalid badge branch head").get(
            "sha"
        )
        release.require(
            type(head) is str and bool(re.fullmatch(r"[a-f0-9]{40}", head)),
            "Invalid badge branch head.",
        )
    additions = [
        {
            "path": f"badges/{name}.json",
            "contents": base64.b64encode(
                (json.dumps(value, sort_keys=True) + "\n").encode()
            ).decode(),
        }
        for name, value in badges.items()
    ]
    response = release.object_value(
        release.github_tag_write(
            "graphql",
            {
                "query": (
                    "mutation($input:CreateCommitOnBranchInput!) { "
                    "createCommitOnBranch(input:$input) { commit { oid } } }"
                ),
                "variables": {
                    "input": {
                        "branch": {"repositoryNameWithOwner": repo, "branchName": BRANCH},
                        "expectedHeadOid": head,
                        "message": {"headline": "Update package badge snapshots"},
                        "fileChanges": {"additions": additions},
                    }
                },
            },
        ),
        "Invalid badge snapshot response.",
    )
    release.require(not response.get("errors"), "Could not update badge snapshots.")
    data = release.object_value(response.get("data"), "Missing badge snapshot response.")
    commit = release.object_value(
        data.get("createCommitOnBranch"), "Missing badge snapshot commit."
    )
    created = release.object_value(commit.get("commit"), "Missing badge snapshot commit.")
    oid = created.get("oid")
    release.require(
        type(oid) is str and bool(re.fullmatch(r"[a-f0-9]{40}", oid)),
        "Invalid badge snapshot commit.",
    )


def main() -> None:
    repo = os.environ["GITHUB_REPOSITORY"]
    release.require(repo == REPOSITORY, "Badge snapshots require the configured repository.")
    receipt = latest_completed_receipt(repo)
    verified_at = datetime.now(UTC).isoformat(timespec="seconds")
    badges, failed = snapshots(receipt, verified_at)
    publish(repo, os.environ["GITHUB_SHA"], badges)
    if failed:
        raise release.ReleaseError("One or more package badge verifications failed.")


if __name__ == "__main__":
    try:
        main()
    except ERRORS:
        print("Package badge verification or publication failed.", file=sys.stderr)
        sys.exit(1)
