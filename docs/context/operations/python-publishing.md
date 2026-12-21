# Python CI and PyPI publishing

> Publishing remains disabled until all three release flags and registry settings
> are configured. Enable them only after authorization and registry setup.
> Recover interrupted releases with their original version and artifacts first.

The GitHub repository is
[`brandonh-msft/native-dlm-sdks`](https://github.com/brandonh-msft/native-dlm-sdks).
The PyPI distribution is `native-dlm`; Python imports use `native_dlm`.
TypeScript and .NET target GitHub Packages. All three packages have a recovered
0.1.7 release and a public GitHub Release record. Publishing flags remain off
until the every-commit workflow is integrated and its activation checks pass.
Every new release assigns the same version to all three packages.

## What runs

`python-ci.yml`, named **Python CI**, runs on every PR targeting `main` and every
push to `main`. It also supports merge queues. Its stable job name is
**Python checks**. A small change-detection job reads the complete Git diff.
Every main push starts the Python 3.13, 3.14 and 3.15 matrix, including
documentation-only changes. PRs and merge groups still use change detection. Each runs
Ruff lint/format, strict Pyright, offline tests with the Azure extra,
release-helper tests, and a package build.

| Changed path on a PR or merge group | Python checks |
|---|---|
| `python/**` | Required: SDK, tests, package metadata, lockfile, Python version, license and packaged README |
| `typescript/**`, `dotnet/**` and their build helpers | Required: Python and TypeScript matrices run for synchronized release validation |
| `.github/workflows/python-ci.yml`, `.github/workflows/synchronized-publish.yml` | Required: Python validation and publishing behavior |
| `.github/scripts/python_changes.py`, `python_release.py`, their `test_python_*.py` files, `ruff.toml`, `pyrightconfig.json` | Required: Python change detection and release tooling |
| Root `.editorconfig`, `.gitignore`, `LICENSE` | Required: shared formatting, build inventory and licensing inputs |
| Root `README.md`, `docs/**` and unrelated workflows | Matrix skipped unless the same change also touches a relevant path; main pushes always run it |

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

On a multi-commit main push, `ci_sources.py` lists every first-parent commit
between the push's before and after SHAs, oldest first. All three language
workflows check out and test each listed source separately. Coverage artifact
names include the source SHA. Each workflow keeps its stable required aggregate
and adds a source-specific aggregate that the release helper verifies.
All checks in the push must pass before any source in that push can release.
Pushes with more than 80 main commits fail explicitly instead of exceeding
GitHub's matrix limit or testing only the newest commit.

`synchronized-publish.yml` wakes after any SDK's CI completes when
`SYNC_AUTOMATIC_PUBLISH_ENABLED` is `true`. It can also run manually from
`main` with a full lowercase source SHA. A 15-minute schedule catches up when
workflow events are delayed, replaced in the concurrency queue, or missed.
Automatic runs find the oldest unfinished main commit after
`SYNC_AUTOMATIC_START_SHA`; the waking event does not choose the package source.
All three source-specific CI aggregates must pass for that exact commit and
attempt, and every language matrix must execute. The release build always
revalidates all three SDKs, including .NET 10 tests and coverage, before
packing at one version. Documentation-only main commits also publish. Trusted scripts,
not executable artifacts from CI, drive the release.

Publishing requires `SYNC_PYPI_PUBLISH_ENABLED`, `SYNC_NPM_PUBLISH_ENABLED`,
and `SYNC_NUGET_PUBLISH_ENABLED` to all equal the lowercase string `true`.
Keep the old `PYPI_PUBLISH_ENABLED` and
`NPM_PUBLISH_ENABLED` variables unset or false: older workflow runs use them
and do not record npm upload attempts.
Credentials and package permissions must also be ready. A missing or
incomplete release blocks later releases. The
previous Python-only workflow published `0.1.1`; this does not establish that
the new synchronized workflow has been configured or run.

Set `SYNC_RECOVERY_ONLY` to `true` before enabling the publishing flags for
0.1.7 recovery. While it is true, only a manual run selecting
`recover_0_1_7` can plan a release. Automatic publishing also requires the
separate `SYNC_AUTOMATIC_PUBLISH_ENABLED` opt-in, which defaults to off.
For normal automatic releases, set that opt-in to `true` and leave
`SYNC_RECOVERY_ONLY` unset or false.

## Enable every-commit releases

Keep all publishing flags false until this workflow change is reviewed and
integrated through a protected PR. Do not push directly to main or bypass its
required checks. The user has authorized activation after integration and
release-history verification, not publishing from an unmerged worktree.

1. Verify the 0.1.7 tag receipt, all three registry packages and their hashes,
   and the public `synchronized-v0.1.7` GitHub Release. Its title, source and
   body must match the receipt-derived metadata used by the finalization
   helper, not just its tag. Resolve any partial or
   uncertain upload first. No older release run may be active or queued.
2. Verify the integrated commit's Python, TypeScript and .NET push CI runs.
   Each must contain a successful source-specific aggregate for that SHA.
   Confirm the App settings below and the `pypi`, `npm`, and `nuget`
   environments permit main deployments without an approval wait when
   unattended publishing is intended.
3. Set `SYNC_AUTOMATIC_START_SHA` to the full first-parent SHA immediately
   before the integrated workflow commit. This boundary is excluded; the
   integration commit and every later first-parent main commit are included.
   Review that exact boundary before setting it. Do not point it at the old
   0.1.7 source: that would request releases for the historical recovery work.
4. Keep `PYPI_PUBLISH_ENABLED` and `NPM_PUBLISH_ENABLED` unset or false. Keep
   `SYNC_RECOVERY_ONLY` false. Enable `SYNC_PYPI_PUBLISH_ENABLED`,
   `SYNC_NPM_PUBLISH_ENABLED`, and `SYNC_NUGET_PUBLISH_ENABLED`, then enable
   `SYNC_AUTOMATIC_PUBLISH_ENABLED` last. Read back every setting.
5. Monitor the next release run, or wait for the catch-up schedule. Verify
   its selected source, all three package versions and hashes, and the final
   GitHub Release. Enabled settings alone do not prove that publishing completed.

Read-only review on December 21, 2026 confirmed that the recovered 0.1.7
packages match their receipt, but its manually created GitHub Release has
different title, source and body metadata. Automatic activation must remain
off until an authorized operator reconciles that public record with
`github_release_metadata()` in the release helper. This change does not edit
that record, move its tag, rebuild its artifacts or republish its packages.

The boundary must remain on main's first-parent history. The scanner fails
after 1000 commits rather than truncating the inventory. Before reaching that
limit, review that every earlier source has a complete release, then advance
the boundary to a completed release source. Never advance it over untested,
failed, or unfinished work.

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
| [actions/create-github-app-token](https://github.com/actions/create-github-app-token/releases/tag/v3.4.0) | 3.4.0 |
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
| Workflow filename | `synchronized-publish.yml` |
| Environment name | `pypi` |

Use the filename, not `.github/workflows/synchronized-publish.yml` or the workflow's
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
3. Protect tags matching **synchronized-v*** against updates and deletion, with no
   unrestricted bypass. Allow the release workflow to create new matching
   tags. Do not impose a tag-creation rule that blocks its `GITHUB_TOKEN`;
   resolve that policy explicitly rather than adding a broad bypass or PAT.
   The workflow never changes main, force-pushes, deletes tags or updates releases.
4. Update the existing PyPI trusted publisher to the new workflow filename.
   Configure GitHub Packages as described in the
   [TypeScript publishing guide](typescript-publishing.md) and
   [NuGet publishing guide](dotnet-publishing.md). Do not enable publishing
   without separate authorization. After approval, all
   three publishing variables and registry protections must be ready together.

## Version and retry rules

With unchanged source versions, the next release increments the patch after
the highest recorded release. A version bump in any source manifest
requests that exact version for all three packages. Conflicting, previously used,
or downgraded versions stop the release. Builds receive the shared version
without changing the source commit. The workflow records an annotated
**synchronized-vX.Y.Z** tag, reruns checks, and validates the Python wheel
and source archive with Twine.

The annotated tag points to the **exact CI-tested source commit**. Its JSON
message records distribution hashes and the artifact's workflow run/name.
Artifacts are uploaded before reserving the tag and retained for 90 days.
No generated source commit or extra main push is needed, so there is no
version-bump CI loop.

If reservation fails, keep publishing disabled until the failure and remote
state are understood. Reservation repeats the read-only planning checks, then
creates an annotated tag object and its reference in two separate API calls.
An absent tag reference does not prove that no tag object was created.
The shared HTTP helper reports a fixed operation category and HTTP status,
or reports that the status is unavailable for a transport failure. It never
prints request paths, credentials, payloads or response bodies, and it does
not retry requests. Do not retry an uncertain write just to collect diagnostics.

Check the failed job's effective `GITHUB_TOKEN` permissions and matching tag
rules before changing access. A `contents: write` declaration alone does not
prove that every operation is allowed. Tagging an older source whose workflow
files differ from the current default branch may require separate workflow
permission; treat this as a hypothesis until failure evidence confirms it.
See the [older-commit tagging report](https://github.com/orgs/community/discussions/121022);
it is supporting evidence, not proof of this run's failure.
`GITHUB_TOKEN` has no configurable `workflows` permission. If that restriction
is confirmed, obtain owner approval for a narrowly scoped GitHub App integration
rather than changing the tested source, weakening tag rules or adding a broad
token. Limit it to this repository, with Contents and Workflows write access
and Actions and Packages read access for reservation's planning checks.
Any integration must retain the existing CI, receipt and registry checks.

### Recover the interrupted 0.1.7 release

The 0.1.7 build in run
[50224793010](https://github.com/brandonh-msft/native-dlm-sdks/actions/runs/50224793010)
succeeded, but reservation failed. The exact 403 cause is not confirmed.
No publisher ran in that original run. Later attempts published npm and NuGet
0.1.7; PyPI was absent during the recovery investigation. The retained artifact
expires on March 18, 2027; if it is missing or expired, stop and investigate
rather than rebuilding it.

The recovery option accepts only that run's original artifact and receipt. It
checks the run, jobs, artifact ID and digest, receipt hash, package hashes,
original CI attempts, release order, registry inventory and tag state. It
requires the existing npm and NuGet packages to match the receipt before any
upload, and it never uploads either package during recovery. It does not replace
the source or relax tag protections. The App credential is used for tag reservation, npm upload-attempt tags and
GitHub Release creation, including when a tested source predates a workflow
change. It is not used to upload packages. GitHub revokes each installation
token when its job ends.
The original reserved 0.1.7 release always requires the explicit recovery
option, even after recovery-only mode is cleared.

Before recovery, an owner must:

1. [Register a private GitHub App](https://docs.github.com/en/apps/creating-github-apps/registering-a-github-app/registering-a-github-app)
   under the repository owner's account. Disable its webhook. Give it
   repository permissions Contents and Workflows **read and write**, and
   Actions and Packages **read-only**. Do not select additional permissions.
2. Install the App on **only** `brandonh-msft/native-dlm-sdks`. Generate a
   private key in the App settings. In repository Settings > Secrets and
   variables > Actions, save the App client ID as variable
   `RELEASE_APP_CLIENT_ID` and the complete private key as secret
   `RELEASE_APP_PRIVATE_KEY`. Do not paste the key into chat or commit it.
   Registry and CI checks continue to use the workflow's `GITHUB_TOKEN`;
   confirm that token can read the relevant package inventories.
3. Keep all publishing flags false while checking the existing tag and registry
   state. Do not proceed if a prior write or package upload remains uncertain.
   Confirm npm and NuGet match the retained receipt and PyPI is absent or
   matches it. Verify the PyPI trusted publisher configuration.
4. After this change is reviewed, merged, its required checks pass, and the
   owner authorizes recovery, ensure
   no older release runs are running or queued, and set
   `SYNC_AUTOMATIC_PUBLISH_ENABLED` to false. Set `SYNC_RECOVERY_ONLY` to
   `true` while all three synchronized flags remain false. Confirm the setting
   before enabling the three synchronized flags. Manually run
   `synchronized-publish.yml` on `main` with source
   `624f2378f439a6bd431203801fde538227aa28fa` and select
   `recover_0_1_7`. Monitor that single run. Disable all three synchronized
   flags after it finishes or fails. Reconcile any failure before retrying.
   Clear `SYNC_RECOVERY_ONLY` only after all flags are false and no release
   runs remain active or queued.

The App permissions may not fix the 403 if another policy caused it. A
failure remains a blocker; do not broaden permissions or bypass protection.
The normal release path uses the same narrowly scoped App for those metadata
writes. Registry reads and package uploads still use the workflow token or
PyPI OIDC.

The entire release workflow is serialized with `cancel-in-progress: false`.
GitHub may replace a pending run; the main history and immutable release tags,
not the workflow queue, are the durable work list. Each wake handles one oldest
pending source. The scheduled scan keeps finding pending sources until the
backlog is empty. Duplicate CI notifications cannot assign another version to
an already completed source. A tag alone does not count as completion: package
hashes and the exact public GitHub Release metadata must also be verified.

Idle scans batch annotated tag objects and GitHub Releases and use the fully
fetched local checkout for first-parent history. They do not download all
historical packages on every timer tick. Metadata snapshots are reused only
within one command; planning and reservation run separately and still verify
registry inventory and package hashes before advancing. A 100-release idle
scan uses four GitHub requests, including the final empty release-list page.
CI discovery inspects pages incrementally and checks jobs only for sources
inside the activation window, stopping at the newest applicable run.

Missing or running CI leaves the oldest source pending. Failed or cancelled
CI blocks the queue and publishes nothing for that source. Rerun all jobs for
that source's original push CI; later successful sources do not jump ahead.
A genuine failure in an immutable main source requires an owner recovery
decision; a newer fix does not make the older source tested. Partial uploads,
hash conflicts, missing artifacts, and uncertain npm attempts also stop the
queue. Reconcile them using the original receipt and artifacts before retrying.
An existing reserved source reuses the CI run IDs and attempt numbers in its
original receipt. Older receipts keep their original CI job format; new
releases require the source-specific checks. Missing packages for that pending
receipt do not prevent selecting it for recovery, but incomplete earlier
releases and uncertain npm attempts still block progress.
Manual dispatch can recover an existing reserved source; a new release must
use the oldest pending source while the automatic boundary is configured.

The older release-eligibility rules apply only before automatic activation:
A release-eligible CI run strictly before commit `624f2378f439a6bd431203801fde538227aa28fa`
is bootstrap history. That commit includes the Node 22 support change; it is
the earliest source for a new synchronized release. A new release cannot use
an older or unrelated commit, even if its CI passed. Runs at or after this
boundary still require a matching release record before a later source can
release. Existing release receipts and registry files remain subject to
verification; recovery of an existing older receipt still uses its original
source and artifacts.

After recovery and verification of all three packages and the release record,
follow the activation procedure above. Do not enable the old workflow first.
A newer source cannot release behind the last tag.
GitHub permits workflow reruns only within 30 days of the initial run. If that
bootstrap CI run expires before a successful release, use manual dispatch only
if the original required successful CI runs and their job details remain
available for verification. If they do not, stop publishing. Do not bypass
the source-history guard or release an untested source. Obtain
repository-owner approval for a new bootstrap boundary at a later `main`
commit that includes the required support change and has successful required
SDK CI runs that remain rerunnable within GitHub's window. Review all earlier
eligible CI and release records, then update `SYNC_RELEASE_START` and this
procedure together before enabling publishing; the new boundary deliberately
treats earlier successful CI as bootstrap history. Manually dispatch that exact
source or rerun a successful SDK CI run for it. If a safe later boundary
cannot be established, reconcile the earlier eligible sources with their
original verified receipts and artifacts before proceeding.
If CI finishes out of order after activation, the scanner still selects the
oldest pending source. Later CI events and the schedule wake the same scan;
they never choose a newer source merely because its checks finished first.

| Failure or rerun | Required behavior |
|---|---|
| Same source already tagged | Reuse its shared version and original artifact; never allocate another patch |
| Only some packages published | Rerun the original release to complete the missing packages at the same version |
| Tag API response lost | Rerun; discover the existing immutable tag before allocating |
| Some files uploaded | Verify existing filename/SHA-256 pairs, upload missing files, then verify completeness |
| Upload succeeded but PyPI metadata is delayed | Poll read-only metadata for up to 120 seconds; fail if both matching files are still not visible |
| Existing filename has different bytes | Stop; `skip-existing` cannot hide the conflict |
| Manual/unrecorded PyPI version | Stop and reconcile the version ledger; never guess or overwrite |
| Artifact expired or unavailable | Stop; restore the exact retained bytes from a verified backup, not a rebuilt substitute |
| Network/OIDC/upload error | Fail visibly; resolve it and rerun the original release, not a new version |
| Main rewritten or source older than last release | Stop; no tag or package overwrite |
| GitHub Release missing after all uploads | Rerun the original workflow; create the release using its existing tag and verified artifacts |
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

The synchronized workflow creates a published, non-prerelease GitHub Release
only after all three packages verify their uploads. Its `synchronized-vX.Y.Z` tag
points to the tested commit, and its notes contain hashes for all packages.
It does not upload GitHub release assets or mark the release as latest.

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
- [GitHub rerun workflow limit](https://docs.github.com/en/actions/managing-workflow-runs/re-running-a-workflow)
- [GitHub Releases REST API](https://docs.github.com/en/rest/releases/releases#create-a-release)
- [PyPI pending publishers and name availability](https://docs.pypi.org/trusted-publishers/creating-a-project-through-oidc/)
- [PyPI OIDC publishing](https://docs.pypi.org/trusted-publishers/using-a-publisher/)
- [Python package metadata](https://packaging.python.org/en/latest/guides/writing-pyproject-toml/)
