---
manifest_schema: 3
objective_contract: true
model_tier_contract: true
workspace_isolation_contract: true
proof_governor_contract: true
pre_slice_review_contract: true
workflow_shape: pipeline-change
status: reviewed
pre_slice_review:
  status: not-required
  source: direct-chat
  mode: requirements-wide
  not_required_reason: User resolved the durable version decision; authoritative GitHub and PyPI documentation supports the trust and retry model. No unresolved product choice remains.
delivery_authority:
  commit: false
  push_topic: false
  open_pr: false
  merge_remote_default: false
  publish_now: false
slices:
  - id: python-ci-release
    plan: 2026-12-15-python-ci-release-plan.md
    blockers: []
    status: done
---

# Python CI and PyPI publishing

## Requirements

Run lint, format, strict typing and offline Azure-extra tests on PRs targeting
main and pushes to main. Publish only after successful push CI, never PR CI.
The user selected one patch increment per successful main push, with protected
release tags and no source-version commits. Future tags are approved; no remote
write or publication is authorized during this implementation.

Record exact tested source SHA, release version and distribution hashes in an
immutable annotated tag. Reuse retained artifacts on retry; reject conflicting
PyPI files, expired recovery artifacts, manual version conflicts and out-of-order
releases. Serialize the entire release, without canceling pending runs.
Revalidate package behavior after changing only the build workspace version.
Separate build permissions from tag-write and OIDC publishing permissions.

## Boundaries and source evidence

Only Python is implemented. The user's later naming instruction authorizes
renaming the distribution to `native-dlm` in the manifest, READMEs, workflows
and AGENTS.md. Keep `native_dlm` imports and preserve SDK behavior. No other
worktree may be edited.
Packaging support belongs to the existing declared Python component.
Use existing uv/Hatchling/pytest/Ruff/Pyright tooling; release helpers use the
standard library. No new package dependencies or speculative SDKs.

- [GitHub workflow events](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#workflow_run)
- [GitHub concurrency](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/control-workflow-concurrency)
- [PyPI pending publishers](https://docs.pypi.org/trusted-publishers/creating-a-project-through-oidc/)
- [PyPI trusted publishing](https://docs.pypi.org/trusted-publishers/using-a-publisher/)

## Workspace evidence

The harness owns this linked worktree on
`brandonh-msft/python-ci-pypi-publishing`, initially at
`bb6c85f01cb2773cad6f581e568eb315f86d9f0a`. The installed recovery survey verified
the main baseline, clean index and local protections. The work-queue claim
is owned by `b93c882b-b551-43bb-a3e4-acf87e500332`.
The worktree was safely fast-forwarded to the SDK fixes on main at
`a7b91988ddc52ab35491efdb1cfbcd5f823b31b0`. Tracked and untracked edits were
hash-verified in a session-owned backup. Only this session's overlapping
README edits were temporarily reversed and reapplied; no commit, stash,
overwrite of another session's work, amend or push occurred.
No native KB checker is installed. Its portable preparation helper only creates
new `codex/` worktrees and cannot adopt this harness-owned workspace; no second
worktree or invented preparation receipt is used. Direct Git identity checks,
the shared claim and project-native checks provide the bounded local evidence.

## Gate ledger

Requirements self-check: resolved. DAG: one slice, no dependencies.
Expected files and local proof: specified in the slice.
Plan-to-work: passed for bounded local implementation after the verified survey
and claim. This is not a native preparation or delivery receipt.
Allowed next action: implement this slice in the current worktree, without
commits or remote writes.

## Done check

Workflow validation, offline release-helper tests and package checks pass.
The first-time guide gives exact publisher properties and branch-check setup,
with remaining live checks clearly marked unverified.

## Local completion evidence

Source and helper lint/format, strict typing, 126 tests plus 17 subtests, builds,
isolated renamed-wheel import, real 0.1.1 build/manifest CLI and negative hash
oracle pass. Actionlint passes supported syntax; its missing `queue: max`
support is independently checked against GitHub documentation, not silently
treated as a complete live-workflow proof.

One read-only reliability review verified the 19-file proof fingerprint and
reported P0=0, P1=0, P2=0. Later edits only update documentation/status evidence.
No production or API parity behavior changed in this workstream.

Work-to-complete: passed for local implementation and documented limitations.
Complete-to-ship: local implementation reviewed; delivery is not authorized.
The Project owns remote reconciliation. Environment `pypi` and variable `true`
were read back; branch protection and tag rules remain missing. No workflow
delivery, tag creation or live publication is claimed.
