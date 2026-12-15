import io
from pathlib import Path

import pytest

import python_changes as changes


@pytest.mark.parametrize(
    "path",
    [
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
        "python/src/native_dlm/client.py",
        "python/tests/test_client.py",
        "python/pyproject.toml",
        "python/uv.lock",
        "python/.python-version",
        "python/LICENSE",
        "python/README.md",
    ],
)
def test_python_build_and_validation_inputs_require_checks(path: str) -> None:
    assert changes.affects_python([path])


@pytest.mark.parametrize(
    "paths",
    [
        [],
        ["README.md", "docs/context/operations/testing.md"],
        ["dotnet/src/Client.cs", "dotnet/README.md"],
        ["typescript/package.json", "typescript/src/client.ts"],
        [".github/workflows/dotnet-ci.yml", ".github/dependabot.yml"],
        ["python-not-an-sdk/README.md"],
    ],
)
def test_unrelated_sdk_and_documentation_changes_skip_python(paths: list[str]) -> None:
    assert not changes.affects_python(paths)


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
    assert output.read_text() == "python=true\n"


def test_unrelated_diff_outputs_explicit_false(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    output = tmp_path / "output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    with io.TextIOWrapper(io.BytesIO(b"docs/guide.md\0dotnet/src/Client.cs\0")) as stdin:
        monkeypatch.setattr("sys.stdin", stdin)
        changes.main()
    assert output.read_text() == "python=false\n"
