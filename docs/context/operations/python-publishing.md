# Python CI and PyPI publishing

The GitHub repository is
[`brandonh-msft/native-dlm-sdks`](https://github.com/brandonh-msft/native-dlm-sdks).
The PyPI distribution is `native-dlm`; Python imports use `native_dlm`.
Only the Python SDK is implemented.

## What runs

`python-ci.yml`, named **Python CI**, runs on every PR targeting `main` and every
push to `main`. It also supports merge queues. Its stable job name is
**Python checks**. A small change-detection job reads the complete Git diff.
Only relevant changes start the Python 3.13, 3.14 and 3.15 matrix. Each runs
Ruff lint/format, strict Pyright, offline tests with the Azure extra,
release-helper tests, and a package build.

| Changed path | Python checks and release eligibility |
|---|---|
| `python/**` | Required: SDK, tests, package metadata, lockfile, Python version, license and packaged README |
| `.github/workflows/python-ci.yml`, `.github/workflows/python-publish.yml` | Required: Python validation and publishing behavior |
| `.github/scripts/python_changes.py`, `python_release.py`, their `test_python_*.py` files, `ruff.toml`, `pyrightconfig.json` | Required: Python change detection and release tooling |
| Root `.editorconfig`, `.gitignore`, `LICENSE` | Required: shared formatting, build inventory and licensing inputs |
| Root `README.md`, `docs/**`, other SDKs and unrelated workflows | Skipped unless the same change also touches a relevant path |

`python/README.md` is deliberately included: it becomes the package description.
PRs compare the merge base with the PR head, main pushes compare the complete
before/after range, and merge groups compare their base and head. Deletions and
both sides of renames count. NUL-delimited paths avoid newline ambiguity;
the local Git diff has no GitHub path-filter or changed-file API truncation limit.

The workflow itself has no `paths` filter: skipping a required workflow can leave
PR checks pending. Instead, the stable aggregate job succeeds after a verified
no-op or after all required matrix jobs pass. Change-detection failures, missing
outputs, canceled jobs and failed Python checks cannot produce a passing gate.
There are no paid inference calls, credentials or PR publishing.
The checkout and uv caches do not persist credentials or PR-supplied caches.

`python-publish.yml` runs after that workflow completes. It accepts only
successful CI originally triggered by a push to `main` in this repository.
It checks the triggering run again through GitHub's API and checks out its
exact tested SHA, not the latest main tip. Helpers come from the trusted
publishing-workflow revision; no downloaded CI artifact is executed.
Before installing build tooling or assigning a version, it reads the required
check's eligibility step from the exact successful CI run attempt and source SHA.
Unrelated pushes skip every build, tag, upload and GitHub Release job.
Older CI runs without the eligibility step retain their original release policy.

Publishing runs only when the repository variable `PYPI_PUBLISH_ENABLED`
equals the lowercase string `true`. The Project configured this variable and
the `pypi` environment; both were independently read back. The environment
allows deployment from `main` only. The delivered workflow published `0.1.1`.
Main now requires a pull request and up-to-date **Python checks**, with no
bypass. Matching release tags cannot be updated or deleted; creation is allowed.
The GitHub Release step is delivered. The action/dependency/interpreter refresh
described below is local and not yet delivered.

## Dependency and interpreter policy

Development and release builds target Python 3.15. CI checks 3.13, 3.14 and
3.15, while the library's `requires-python = ">=3.13"` and Ruff/Pyright
minimum-version targets remain unchanged. CPython has no LTS designation.
[Python's downloads page](https://www.python.org/downloads/) lists 3.15.3 as
the latest stable release; the available uv installation supplies 3.15.2.
This host also verified compatibility on 3.13.18 and 3.14.10.

Python package resolution uses the configured corporate feed, not alternate
download sources. The latest available direct versions verified for this update
are HTTPX 0.29.0, Pydantic 2.14.4, Azure Identity 1.27.1, Hatchling 1.33.0,
pytest 9.2.0, Ruff 0.17.6 and Pyright 1.1.414. Twine remains 7.0.0.
Public PyPI lists Ruff 0.17.7, but that version is unavailable on this feed.
Runtime and optional dependency ranges still allow older compatible versions;
the refreshed local lock resolves the latest available versions. Development
and build-tool minimums reflect this update. The lock remains ignored because
it can contain machine-specific feed locations; no credentials or feed URLs
are committed, and CI uses its configured package source.

Every action remains pinned to the verified upstream stable release commit:

| Action | Stable version |
|---|---|
| [actions/checkout](https://github.com/actions/checkout/releases/tag/v7.0.1) | 7.0.1 |
| [astral-sh/setup-uv](https://github.com/astral-sh/setup-uv/releases/tag/v10.4.2) | 10.4.2 |
| [actions/upload-artifact](https://github.com/actions/upload-artifact/releases/tag/v7.0.2) | 7.0.2 |
| [actions/download-artifact](https://github.com/actions/download-artifact/releases/tag/v8.0.2) | 8.0.2 |
| [pypa/gh-action-pypi-publish](https://github.com/pypa/gh-action-pypi-publish/releases/tag/v1.14.3) | 1.14.3, already current |

The workflows use GitHub-hosted Ubuntu runners, compatible with the updated
Node runtime. Checkout's unsafe fork option is not enabled. uv caching stays
disabled, artifact uploads retain their default archive format, and artifact
downloads now fail on digest mismatch by default. Existing receipt/hash
validation still runs before publication.

## PyPI Trusted Publisher properties

In [PyPI account publishing](https://pypi.org/manage/account/publishing/), use:

| Form property | Value |
|---|---|
| PyPI project name | `native-dlm` |
| GitHub owner | `brandonh-msft` |
| Repository name | `native-dlm-sdks` |
| Workflow filename | `python-publish.yml` |
| Environment name | `pypi` |

Use the filename, not `.github/workflows/python-publish.yml` or the workflow's
display name. If the repository, workflow filename or environment changes,
update the publisher before publishing.

The owner has confirmed creating the Trusted Publisher. This implementation
has not independently verified the private PyPI account configuration.
A pending publisher **does not reserve the package name**. It creates the
project only on first successful publication; someone else claiming the name
first invalidates it. Do not configure a different PyPI project name from
the distribution metadata.

No PyPI API token, username/password secret or Microsoft account is needed.
The publishing job uses GitHub OpenID Connect (OIDC) to obtain short-lived
PyPI credentials. Only that job has `id-token: write`; build jobs cannot
publish. Only the tag-reservation and GitHub Release jobs have `contents: write`;
the GitHub Release job has no OIDC publishing permission.

## Configure GitHub before enabling

1. Create the **pypi** environment in repository Settings > Environments.
   Allow deployment only from the default branch `main`. A `workflow_run`
   deployment uses the default-branch workflow ref, even though the package
   source is pinned to the triggering SHA. Require an owner reviewer for the
   first release if the repository plan supports it; disable self-review.
   Keep reviewers if every release should need approval; remove them only
   when unattended publishing is wanted.
2. Protect **main** with a ruleset or branch-protection rule. Require pull
   requests and the **Python checks** status check from **GitHub Actions**.
   Enable up-to-date checks or a merge queue. Run CI once if GitHub has not
   discovered the check name yet. Do not add the publishing job as a PR check:
   it is deliberately skipped for PRs. YAML alone cannot enforce merge rules.
3. Protect tags matching **python-v*** against updates and deletion, with no
   unrestricted bypass. Allow the release workflow to create new matching
   tags. Do not impose a tag-creation rule that blocks its `GITHUB_TOKEN`;
   resolve that policy explicitly rather than adding a broad bypass or PAT.
   The workflow never changes main, force-pushes, deletes tags or updates releases.
4. Review the package metadata below and ensure the Trusted Publisher matches.
   Then create repository Actions variable **PYPI_PUBLISH_ENABLED=true**.
   Enable only after all prerequisites are reviewed. The variable is already
   enabled. Repository rules are configured separately from workflow files.

## Version and retry rules

The source manifest stays at baseline **0.1.0**. The first release becomes
**0.1.1** with annotated tag **python-v0.1.1**. Later releases increment the patch
by one from the last recorded release. The build workspace alone gets the
assigned version. The workflow reruns lint, format, typing and tests after
that change, then validates the wheel and source archive with Twine.
Changing the baseline or major/minor release line needs an explicit update
to the release helper and baseline guard; do not silently edit it on main.

The annotated tag points to the **exact CI-tested source commit**. Its JSON
message records distribution hashes and the artifact's workflow run/name.
Artifacts are uploaded before reserving the tag and retained for 90 days.
No generated source commit or extra main push is needed, so there is no
version-bump CI loop.

The entire release workflow is serialized using GitHub's `queue: max`.
GitHub retains up to 100 pending runs; overflow runs must be rerun. Queue
order is not source order. Before a new version is assigned, the helper
requires earlier main push CI to finish and earlier successful Python-relevant
pushes to have complete releases. Successful no-op CI does not need a release and
does not block a later Python change. A newer source cannot release behind the last tag.
If CI finishes out of order, the newer release **fails safely**: rerun it after
the earlier release finishes. Failed earlier CI does not publish; if that
old CI later succeeds after a newer version was published, it cannot become
the newest package. Investigate that out-of-order run rather than rewinding
main or the version ledger.

| Failure or rerun | Required behavior |
|---|---|
| Same source already tagged | Reuse its version and original artifact; never allocate another patch |
| Tag API response lost | Rerun; discover the existing immutable tag before allocating |
| Some files uploaded | Verify existing filename/SHA-256 pairs, upload missing files, then verify completeness |
| Upload succeeded but PyPI metadata is delayed | Poll read-only metadata for up to 120 seconds; fail if both matching files are still not visible |
| Existing filename has different bytes | Stop; `skip-existing` cannot hide the conflict |
| Manual/unrecorded PyPI version | Stop and reconcile the version ledger; never guess or overwrite |
| Artifact expired or unavailable | Stop; restore the exact retained bytes from a verified backup, not a rebuilt substitute |
| Network/OIDC/upload error | Fail visibly; resolve it and rerun the original release, not a new version |
| Main rewritten or source older than last release | Stop; no tag or package overwrite |
| GitHub Release missing after completed PyPI upload | Rerun the original workflow; create the release using its existing tag and verified artifact |
| GitHub Release response lost | Read the release by tag on retry; reuse it only if its metadata matches the release record |
| Existing GitHub Release conflicts | Stop; do not edit, delete or replace it |

PyPI files are immutable, including deleted filenames. Do not delete a tag or
release to make a retry work. Keep a verified artifact backup for releases
that might need recovery after GitHub retention expires. A tag is a reserved
version record, **not proof of a completed PyPI upload**; the final verification
step confirms both distribution hashes.

After upload, the helper checks PyPI metadata immediately, then every 5 seconds
within a 120-second deadline. It waits only when the version returns 404 or
the visible files are a matching subset of the recorded wheel and source
distribution. Each request retains its 30-second network timeout; an in-flight
request can finish after the polling deadline. The helper does not start
another request at or after that deadline.

Unexpected filenames, different hashes, malformed metadata, authentication
errors and other service/network errors fail immediately. Polling never
reuploads files or changes tags, versions or artifacts. If the deadline expires,
inspect PyPI against the immutable release record before rerunning the original
failed jobs. Pre-upload checks, release ordering and GitHub Release checks
remain single reads.

## GitHub Releases

Future workflow executions create a published, non-prerelease GitHub Release
after verifying the PyPI upload. Its name is `native-dlm X.Y.Z` and its tag is
the existing `python-vX.Y.Z` tag pointing to the tested commit. Release notes
link to PyPI and that commit, and include the two distribution hashes plus a
fingerprint of the tag's release record. Distribution files remain on PyPI;
this step does not upload GitHub assets or mark the release as the repository's
latest release, so other language SDKs can use their own release policy.

The step checks for an existing release before creating one. Matching releases
are reused without mutation. A different tag, target, title, body, draft state
or prerelease state stops the workflow. An interrupted creation is recovered
by rereading the existing release on the next attempt, not by overwriting it.
The workflow's existing serialization covers this step too.

This change does not retrospectively create a GitHub Release for `0.1.1`.

## Package metadata: required vs recommended

| Property | Status and action |
|---|---|
| Available, valid project name | Required. `native-dlm` must still be available or owned by the publisher account |
| Valid version and build backend | Required. Existing `0.1.0`, Hatchling and build-system metadata are present; release versions are assigned as above |
| Distribution metadata and contents | Required. Build wheel/sdist, pass strict Twine checks, and preserve `native_dlm/py.typed` |
| Account access and two-factor authentication | Required for the PyPI owner account; configure account security and recovery without sharing codes or secrets |
| License and permission to distribute | MIT selected by the owner. The owner remains responsible for permission to distribute all included content |
| License metadata and file | Present: SPDX expression `MIT`, root `LICENSE`, and matching `python/LICENSE` included in release files |
| Authors/maintainers | Present: `brandonh-msft` for both; no public email address added |
| Project URLs | Present: homepage, source, issues and Python documentation under `https://github.com/brandonh-msft/native-dlm-sdks` |
| Description and README | Present; Twine checks rendering. Review Markdown links because local relative links may not work on PyPI |
| Python compatibility | `requires-python = ">=3.13"` remains unchanged. CI checks 3.13, 3.14 and 3.15; development and releases target 3.15 |
| Classifiers | Optional. Add accurate Python, audience and maturity classifiers only when supported by evidence |

License, author/maintainer and project URL choices are configured.
TestPyPI is optional and has a separate account/publisher configuration; this
workflow does not publish there.

## Local proof and limits

Run from the root:

```powershell
uv run --directory python --extra azure pytest ..\.github\scripts\test_python_release.py -q
uv run --directory python --extra azure ruff check .
uv run --directory python --extra azure ruff format --check .
uv run --directory python --extra azure pyright
uv run --directory python --extra azure pytest
uv build --directory python
```

Offline tests cover release assignment, trust gates, ordering, hash-based
recovery, and GitHub Release creation, matching retries and conflicts.
The delivered `0.1.1` release verified live OIDC publication and tag creation:
both PyPI file hashes matched the immutable tag. Immediate PyPI metadata
visibility initially failed verification; the original failed job succeeded
on retry after the hashes were checked. The new GitHub Release step has only
been validated locally. Never call a local build a published package.

Local validation passed on the integrated main base:
126 tests and 17 subtests, source/helper lint and format checks, strict typing,
renamed wheel import with `py.typed`, and wheel/sdist builds. A real build-only
version change to 0.1.1 passed all 109 SDK tests and Twine 7.0.0 checks. The
manifest CLI accepted the real distributions and rejected a deliberately wrong
digest. The original artifacts and source were not changed by that negative check.

The GitHub Release helper passes its 19 tests and 23 subtests, Ruff lint/format
and strict typing. No retrospective GitHub Release or remote mutation was
performed for this addition.

Actionlint 1.7.12 passes the workflow syntax it supports. It does not yet
recognize GitHub's documented `concurrency.queue: max`; validation ignored only
that exact diagnostic and checked the property separately against GitHub's
current concurrency documentation. The delivered workflow used it successfully;
the new job's live execution remains unverified.

The build receipt ignores uv's generated `.gitignore` marker and records only
the expected wheel/sdist; any other unexpected artifact file stops the release.

## Sources

- [GitHub workflow_run security and event rules](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#workflow_run)
- [GitHub concurrency and queue limits](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/control-workflow-concurrency)
- [GitHub Releases REST API](https://docs.github.com/en/rest/releases/releases#create-a-release)
- [PyPI pending publishers and name availability](https://docs.pypi.org/trusted-publishers/creating-a-project-through-oidc/)
- [PyPI OIDC publishing](https://docs.pypi.org/trusted-publishers/using-a-publisher/)
- [Python package metadata](https://packaging.python.org/en/latest/guides/writing-pyproject-toml/)
