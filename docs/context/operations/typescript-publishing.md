# TypeScript CI and npm publishing

The npm package name is `native-dlm`. The public package page showed no package
when checked, but that does not reserve the name. Confirm availability and
ownership again before enabling a release.

## CI

`TypeScript CI` runs on changes to `typescript/`, its two workflows, and its
release helper and tests. It checks Node 20, 22, 24, and 26. Node 20 covers
API-key use; Foundry requires Node 22 or later. CI uploads coverage for the
supported Foundry runtimes and enforces the coverage threshold. It makes no
paid model calls. Python's separate required check remains present for
unrelated changes and does not make TypeScript changes eligible for PyPI.

## Before enabling

Publishing is **off by default**. No repository environment, variable, tag
rule, or npm trusted publisher is created by these files.

1. Confirm that you control the npm name and can configure an npm trusted
   publisher. npm's current instructions configure a trusted publisher in the
   package settings; an unpublished package may require a separate, explicitly
   authorized bootstrap publication. Do not publish a bootstrap package as
   part of routine CI setup.
2. Configure npm's trusted publisher for owner `brandonh-msft`, repository
   `native-dlm-sdks`, workflow `typescript-publish.yml`, and environment `npm`.
   Allow direct `npm publish`. Check npm's current setup instructions and timing
   requirements before creating the configuration.
3. If an owner separately publishes the reviewed `0.1.0` bootstrap package,
   verify its npm SHA-512 integrity and set the repository variable
   `NPM_BASELINE_INTEGRITY` to that exact value. The workflow rejects any
   unrecorded npm version or a bootstrap hash that does not match.
4. Create the GitHub `npm` environment, restrict deployments to `main`, and
   use required reviewers if appropriate. Protect `typescript-v*` tags from
   changes and deletion while allowing the workflow to create new tags.
5. After reviewing the workflow, trusted publisher, package ownership, and
   repository protections, set `NPM_PUBLISH_ENABLED` to `true`. This is an
   explicit human action. Do not add a long-lived npm token.

## Versioning and retry

The source version stays at `0.1.0`; release builds assign patch versions
starting at `0.1.1`. Releases are serialized. The workflow checks the exact
successful main-push CI attempt, checks out that source SHA, reruns the checks,
and creates an artifact before reserving an annotated `typescript-v*` tag.
The tag records the source, artifact location, and package hashes. A GitHub
Release is created only after npm reports the matching package integrity.

On retry, a source with a tag reuses the recorded artifact and version.
An existing npm version with different bytes stops the release. A missing
artifact, unrecorded npm version, failed check, out-of-order commit, or
unfinished earlier release also stops it. Artifacts expire after 90 days;
resolve an expired artifact manually rather than rebuilding over the tag.
If CI succeeded while publishing was disabled, rerun earlier successful
TypeScript CI releases in order before releasing a later commit.
