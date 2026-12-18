import io
from pathlib import Path

import pytest

import python_changes as changes


def test_sdk_workflows_prioritize_pull_request_range_over_push_range() -> None:
    workflows = Path(__file__).parent.parent / "workflows"
    for workflow_name in ("python-ci.yml", "typescript-ci.yml", "dotnet-ci.yml"):
        workflow = (workflows / workflow_name).read_text(encoding="utf-8")
        assert (
            "BASE_SHA: ${{ github.event.pull_request.base.sha || "
            "github.event.merge_group.base_sha || github.event.before }}"
        ) in workflow
        assert (
            "HEAD_SHA: ${{ github.event.pull_request.head.sha || "
            "github.event.merge_group.head_sha || github.event.after }}"
        ) in workflow


@pytest.mark.parametrize(
    "path",
    [
        ".editorconfig",
        ".gitignore",
        "LICENSE",
        ".github/workflows/python-ci.yml",
        ".github/workflows/synchronized-publish.yml",
        ".github/scripts/python_changes.py",
        ".github/scripts/python_release.py",
        ".github/scripts/test_python_changes.py",
        ".github/scripts/test_python_release.py",
        ".github/scripts/synchronized_release.py",
        ".github/scripts/test_synchronized_release.py",
        ".github/scripts/typescript_changes.py",
        ".github/scripts/typescript_release.py",
        ".github/scripts/test_typescript_release.py",
        ".github/scripts/test_typescript_changes.py",
        ".github/scripts/pyrightconfig.json",
        ".github/scripts/ruff.toml",
        "python/src/native_dlm/client.py",
        "python/tests/test_client.py",
        "python/pyproject.toml",
        ".github/workflows/python-publish.yml",
        "python/uv.lock",
        "python/.python-version",
        "python/LICENSE",
        "python/README.md",
    ],
)
def test_python_build_and_validation_inputs_require_checks(path: str) -> None:
    assert changes.affects_python([path])


@pytest.mark.parametrize(
    "path",
    [
        "python/src/native_dlm/client.py",
        "python/tests/test_client.py",
        "python/pyproject.toml",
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
        ".github/scripts/synchronized_release.py",
        ".github/workflows/synchronized-publish.yml",
        ".github/scripts/release_changes.py",
    ],
)
def test_python_distribution_changes_are_release_eligible(path: str) -> None:
    assert changes.release_eligible([path])


def test_unrelated_documentation_does_not_release_python() -> None:
    assert not changes.release_eligible(["README.md"])


@pytest.mark.parametrize(
    "paths",
    [
        [],
        ["README.md", "docs/context/operations/testing.md"],
        ["python-not-an-sdk/README.md"],
    ],
)
def test_unrelated_sdk_and_documentation_changes_skip_python(paths: list[str]) -> None:
    assert not changes.affects_python(paths)


@pytest.mark.parametrize(
    "paths",
    [
        ["typescript/package.json"],
        ["dotnet/src/Client.cs", "dotnet/README.md"],
        [".github/workflows/dotnet-ci.yml", ".github/dependabot.yml"],
    ],
)
def test_other_sdk_inputs_run_python_matrix_without_python_eligibility(paths: list[str]) -> None:
    assert changes.affects_python(paths)
    assert not changes.release_eligible(paths)


def test_full_diff_is_not_truncated_and_handles_deleted_or_renamed_paths() -> None:
    assert changes.affects_python(
        [f"docs/{index}.md" for index in range(4000)] + ["python/LICENSE"]
    )
    assert changes.affects_python(["python/README.md", "docs/python-usage.md"])
    assert changes.affects_python(["docs/example.py", "python/src/native_dlm/example.py"])


def test_nul_delimited_paths_cannot_hide_a_python_change(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    output = tmp_path / "output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    with io.TextIOWrapper(io.BytesIO(b"docs/a\npython/fake.py\0python/README.md\0")) as stdin:
        monkeypatch.setattr("sys.stdin", stdin)
        changes.main()
    assert output.read_text() == "python=true\nrelease=true\n"


def test_unrelated_diff_outputs_explicit_false(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    output = tmp_path / "output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    with io.TextIOWrapper(io.BytesIO(b"docs/guide.md\0README.md\0")) as stdin:
        monkeypatch.setattr("sys.stdin", stdin)
        changes.main()
    assert output.read_text() == "python=false\nrelease=false\n"
