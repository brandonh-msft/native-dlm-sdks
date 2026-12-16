# TypeScript CI and GitHub Packages publishing

The TypeScript package is `@brandonh-msft/native-dlm` in GitHub Packages.
It is not published yet. A release must publish the Python and TypeScript
packages at the same version; never publish either package independently.

## Before enabling

1. Confirm that the repository can create and write the package under the
   `brandonh-msft` account. Check the package's Actions access if it already
   exists. The `repository` field links the package to this repository.
2. Create the `npm` environment and restrict deployments to `main`. Protect
   `synchronized-v*` tags from updates and deletion while allowing the workflow
   to create them. Review the PyPI setup and synchronized release workflow.
3. Give this repository access to the package if it already exists. The
   workflow uses `GITHUB_TOKEN` with package read permission to plan and
   verify, and package write permission to publish. Do not store a long-lived
   npm token.
4. Review the package visibility after its first publication. GitHub Packages
   creates npm packages as private by default.

The workflow must not publish as part of routine local validation. Publishing
requires explicit authorization and both registries must be ready.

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

When neither source version changes, release builds increment the latest
recorded patch. A version bump in either SDK requests that exact version for
both builds, without changing the source commit. The release process validates
the tested source, records immutable artifacts, and verifies registry contents.
If only one registry accepts a release, recover the other at the same version
before assigning a new version. Never overwrite an existing version or
rebuild an expired artifact to replace its recorded bytes.

If an earlier CI run or release is still in progress, wait for it to finish,
then rerun the later synchronized release. Process waiting releases in commit
order; do not create or move tags manually.

See [Python publishing](python-publishing.md) for PyPI setup and recovery.
See [GitHub's npm registry guide](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-npm-registry)
for authentication and package access.
