# .NET CI and GitHub Packages publishing

The NuGet package is `NativeDlm`. It targets only .NET 10 and has no runtime
package dependencies. The approved destination is:

```text
https://nuget.pkg.github.com/brandonh-msft/index.json
```

Publishing remains disabled until all three release flags are enabled.
Do not enable repository publishing variables without separate authorization
and registry setup.

## Package badge snapshots

The README's GitHub Packages badges use snapshots, not live registry queries.
The `Package badge snapshots` workflow selects the latest completed
schema-2 release, checks its immutable receipt against each package using
authenticated registry verification, and writes badge JSON to the separate
`package-badge-snapshots` branch. It does not publish packages or update `main`.
The SDK CI workflows run on pushes to `main`, not on snapshot branch pushes.

The workflow is disabled unless `PACKAGE_BADGES_ENABLED` is `true`. Do not
enable it without authorization. The GitHub App configured for releases
needs permission to create and update the snapshot branch. Before enabling,
restrict who can update that branch and ensure the app is allowed to write.
On the first successful run the workflow creates the branch and both badges.
Until then, the badges show an error because their data is unavailable.

The workflow runs after synchronized release runs and every six hours, and
supports a manual dispatch from `main`. A failed package verification writes
an error badge for that package. If the workflow cannot find a valid release,
cannot start, or cannot update the branch, earlier snapshots remain in place.
Check its run history and the `badges/metadata.json` check time before relying
on a version. GitHub and Shields caches and workflow delays can make snapshots
stale; the Python badge has its own PyPI cache. Never use a badge to decide
whether to retry an upload or recover a release.

## CI and release checks

`.NET CI` uses only the .NET 10 SDK. A cheap change-detection job and the stable
`.NET checks` aggregate run on main pushes, pull requests, and merge-queue
checks. Every main push runs the build, tests, coverage upload, and pack,
including documentation-only changes. Multi-commit pushes test each
first-parent main source separately. PRs and merge groups run those checks
only for `dotnet/**`, shared formatting/license inputs, and .NET or
synchronization helpers.
Changed .NET inputs cannot pass with skipped or failed tests.

A synchronized release requires the same-source CI aggregates for all three
SDKs. The release build always builds and tests all SDKs before recording
artifacts, even when only one language changed. .NET line coverage must reach
80%. After automatic activation, the release scanner processes main sources
oldest first and catches up on a 15-minute schedule. See
[every-commit activation and recovery](python-publishing.md#enable-every-commit-releases).
Packing verifies the `NativeDlm` identity, assigned version, `net10.0`
library and XML documentation, and absence of runtime package dependencies.

## Registry setup before a future authorized release

Create a `nuget` environment restricted to `main`. Configure required reviewers
if releases need approval. Require the three SDK aggregate checks in branch
protection and protect `synchronized-v*` tags against deletion and updates.

The workflow uses repository `GITHUB_TOKEN` permissions: `packages: read` for
planning and verification, and `packages: write` only for publishers. The
NuGet package's `RepositoryUrl` associates it with this repository. If the
package already exists, grant this repository Actions access before enabling
releases. Do not substitute a personal access token to bypass missing access.

The publishing job creates a temporary NuGet configuration outside the
checkout, authenticates to the owner feed, and deletes that configuration when
the step exits. It never writes credentials into a tracked file. Check package
visibility after first publication; GitHub Packages starts packages as private.

After separate authorization and registry setup, enable
`SYNC_PYPI_PUBLISH_ENABLED`, `SYNC_NPM_PUBLISH_ENABLED`, and
`SYNC_NUGET_PUBLISH_ENABLED` together. Keep the old `PYPI_PUBLISH_ENABLED` and
`NPM_PUBLISH_ENABLED` variables unset or false to prevent older workflow runs
from publishing without npm attempt records. PyPI trusted publishing, npm package access, NuGet package access,
and environment protections must all be ready first. This guide does not
authorize those actions.

For consumers, configure the owner feed in user-level NuGet settings and use
a classic personal access token with `read:packages`. Keep that token out of
the repository. An authorized GitHub Actions repository can use its own
`GITHUB_TOKEN`. Then install with `dotnet add package NativeDlm --version X.Y.Z`.
See [GitHub's NuGet registry guide](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-nuget-registry)
for feed authentication.

## Same-version retries and partial releases

### Read-only 0.1.7 diagnostics

With the diagnostic workflows merged to `main`, run only these checks:

```shell
gh workflow run nuget-diagnostics.yml --ref main
gh workflow run npm-diagnostics.yml --ref main
```

Both require a manual run on this repository's `main` branch. They use only
`contents: read`, `actions: read`, and `packages: read`, with the short-lived
Actions token. They download the retained artifact from run `50224793010`,
check the original receipt hash, and verify every local package hash.
They do not build, publish, change tags, enable flags, or start a release.

The NuGet check reports the service-index HTTP status and downloads
`NativeDlm` 0.1.7 from the fixed HTTPS GitHub Packages owner endpoint.
It compares the archive's SHA-256 with the retained receipt. The diagnostic
allows one HTTP 302 from that endpoint to the exact HTTPS host
`nugetregistryv2prod.blob.core.windows.net`. It sends no GitHub token,
cookies, or referrer to storage, and never follows a second redirect.
It rejects user information, explicit ports, fragments, ambiguous Location
headers, and other hosts, including subdomains and suffix lookalikes.
A hostname-only probe reports a syntactically valid ASCII DNS host even when
the allowlist rejects it. It never logs user information, ports, signed paths,
or queries, and never requests an unapproved target.
Downloads are limited to 32 MB, 30 seconds per socket operation,
and a checked 60-second deadline across both requests. The job also has a
five-minute timeout.

[NuGet's API overview](https://learn.microsoft.com/nuget/api/overview#http-status-codes)
allows GET requests to return 301 or 302 with a `Location` header.
[GitHub's official meta API](https://docs.github.com/en/rest/meta/meta#get-github-meta-information)
lists GitHub's domain names. On 2026-12-18, the hostname-only diagnostic
observed `nugetregistryv2prod.blob.core.windows.net`, and live
`GET https://api.github.com/meta` explicitly listed that exact host under
`domains.packages`. Check the current official list with:

```shell
gh api meta --jq '.domains.packages'
```

The allowlist pins that observed host, not every Azure Blob account or every
domain in the API response. This diagnostic handles only the observed 302
status and this one host, not every redirect allowed by NuGet.
If the live target differs, stop and establish trust before changing the
allowlist. Production NuGet archive verification shares these validation and
transfer-limit helpers. Diagnostics do not authorize release recovery.

The npm check reads package-root metadata, validates the package name and
version, and compares SHA-512 integrity with the receipt. This confirms
metadata integrity, not a fresh download of npm archive bytes.

Logs contain fixed operation names and statuses, not tokens, response bodies,
or response headers. A 404, authentication error, unapproved redirect, malformed metadata,
or hash mismatch fails the check; none proves that retrying publication is safe.
Leave all publishing flags false after diagnostics. A successful check alone
does not authorize resuming the interrupted release.

### Release recovery behavior

New immutable receipts use schema 2: one source commit, version, original
artifact run/name, CI attempts, and SHA-256 hashes for Python, npm, and NuGet
archives. The npm receipt also records SHA-512 integrity. Pre-tag reruns use
attempt-specific artifact names; tagged reruns reuse the original artifact
bytes and version without rebuilding.

.NET 10 packaging uses the `PackageOutputPath` MSBuild property rather than
`--output`: the SDK fails when `--output` ends in a directory named `dotnet`.
The .NET CI package check uses the same destination as the release build.

All three read-only preflight jobs must pass before any publisher runs.
NuGet verification discovers the package-download endpoint from the service
index and permits only HTTPS on the approved owner feed. Feed metadata requests
never follow redirects. Archive verification permits one HTTP 302 to the exact
HTTPS host `nugetregistryv2prod.blob.core.windows.net`, without forwarding the
GitHub token or other credentials. It rejects every subsequent redirect and
compares the downloaded `.nupkg` bytes with the immutable SHA-256 hash.
The same strict target validation and transfer limits used by diagnostics apply.
Only a 404 from the original owner feed may mean absence; a 404 from redirected
storage fails closed instead of allowing another upload.
Authentication failures, unexpected endpoints, conflicting bytes, and unknown
published versions stop the release instead of appearing as an absent package.

If some packages publish and another fails, rerun the original workflow.
Matching published packages are skipped. Missing packages publish at the same
version from the original artifact. A NuGet duplicate response is not proof
of success: the follow-up byte check must still match. Missing packages are
polled for up to 120 seconds; conflicts and service failures stop immediately.
Later versions remain blocked until the interrupted release completes.
The explicit 0.1.7 recovery is stricter: npm and NuGet must already match the
receipt, and neither package can be uploaded during that recovery.

Historical schema-1 receipts remain two-package records. Recovery uses their
original Python/npm artifacts and CI provenance; it neither adds a NuGet
package to an old receipt nor rewrites the tag. A new release after that
history uses schema 2 and includes all three SDKs.

Do not delete or move tags, overwrite packages, or rebuild expired artifacts
as substitutes. Restore verified original bytes if the retained artifact has
expired. The GitHub Release is created only after every package in the receipt
verifies. See [Python publishing](python-publishing.md) for shared ordering,
artifact retention, trusted publishing, and recovery rules.
