# TypeScript CI and GitHub Packages publishing

> Publishing remains disabled until all three release flags are enabled after
> authorization and registry setup. npm and NuGet both use GitHub Packages;
> Python continues to use PyPI.

The TypeScript package is `@brandonh-msft/native-dlm` in GitHub Packages.
Every new release publishes Python, TypeScript, and
.NET at the same version; never publish one package independently.
TypeScript CI also runs for merge queue entries and compares the merge group's
base and head commits to select checks.
Every main push runs the full Node matrix, including documentation-only
changes. Multi-commit pushes test each first-parent main source separately.
After activation, the release scanner processes these sources oldest first
and uses a 15-minute schedule to catch up on missed CI notifications. See
[every-commit activation](python-publishing.md#enable-every-commit-releases)
before enabling the publishing flags.

## Before enabling

1. Confirm that the repository can create and write the package under the
   `brandonh-msft` account. Check the package's Actions access if it already
   exists. The `repository` field links the package to this repository.
2. Create the `npm` environment and restrict deployments to `main`. Protect
   `synchronized-v*` and `synchronized-npm-attempt-v*` tags from updates and
   deletion while allowing the workflow to create them. Review the PyPI setup
   and synchronized release workflow.
3. Give this repository access to the package if it already exists. The
   workflow uses `GITHUB_TOKEN` with package read permission to plan and
   verify, and package write permission to publish. Do not store a long-lived
   npm token.
4. Review the package visibility after its first publication. GitHub Packages
   creates npm packages as private by default.

The workflow must not publish as part of routine local validation. Publishing
requires explicit authorization and all three package destinations must be ready.

## Installing

In the consuming project, map the package scope to GitHub Packages:

```text
@brandonh-msft:registry=https://npm.pkg.github.com
```

GitHub Packages requires authentication even for public npm packages. Use a
personal access token (classic) with `read:packages` for local installs, then
run `pnpm add @brandonh-msft/native-dlm`. Store the token in user-level npm
configuration, not in the project or Git. GitHub Actions can use `GITHUB_TOKEN`
when the repository has access to the package.

## Releases and retries

For read-only checks of the partial 0.1.7 release, use the
[diagnostic workflows](dotnet-publishing.md#read-only-017-diagnostics).
They leave publishing disabled and do not retry an upload.

When source versions do not change, release builds increment the latest
recorded patch. A version bump in any SDK requests that exact version for
all three builds, without changing the source commit. The release process validates
the tested source, records immutable artifacts, and verifies registry contents.
If only some packages publish, recover the others at the same version
before assigning a new version. Never overwrite an existing version or
rebuild an expired artifact to replace its recorded bytes.
Before npm upload, the publisher checks the registry again. If an earlier
upload was attempted but the package is not yet visible, it stops instead of
uploading again. Each attempt has an immutable `synchronized-npm-attempt-v*`
tag tied to the original release receipt. The workflow records it immediately
before upload, after npm setup succeeds.

If GitHub Packages confirms the matching version, rerun normally. If it is
absent, a 404 alone does not prove that the upload failed. An authorized
operator must establish that none of the listed attempts uploaded the version,
including by contacting GitHub if needed. If that cannot be established, stop.
If confirmed, set the repository variable `NPM_CONFIRMED_ABSENT_ATTEMPTS` to
the comma-separated exact attempt tag names for this version, with no spaces,
and rerun the original release only if it uses the current safeguards.
For a release run using an older workflow, dispatch the current synchronized
workflow manually with its original source SHA. For the special 0.1.7 receipt,
also select the explicit recovery option. The workflow reuses the reserved
receipt and artifacts.
Each new attempt creates a new tag and needs its own confirmation if it
is also uncertain. Clear the variable after the release is verified.
Never move or delete attempt tags. This procedure does not enable
publishing or change the original release receipt.

For a schema-1 release, older workflow runs did not record npm attempts. Also
include `synchronized-npm-legacy-v<VERSION>-<SOURCE_SHA>` in the variable after
confirming that no older run uploaded the version. Instead of rerunning the
original release workflow, dispatch the current synchronized workflow with the
original source SHA. It reuses
the existing receipt and original artifacts. Keep the legacy publishing
variables disabled as described in the Python publishing guide; otherwise an
old workflow can run without creating an attempt tag.

If an earlier CI run or release is still in progress, wait for it to finish.
The automatic scanner keeps the oldest source pending and catches up after
its checks and release succeed. A failed earlier CI or partial upload blocks
later releases until reconciled; do not create or move tags manually.

See [Python publishing](python-publishing.md) for PyPI setup and recovery.
See [NuGet publishing](dotnet-publishing.md) for .NET package access and verification.
See [GitHub's npm registry guide](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-npm-registry)
for authentication and package access.
