# Todo

## Rules

Keep active work here; move verified summaries to `todo-done.md`. Preserve other
sessions' work. Pending work runs only after its named dependencies complete.
Blocked work needs a reason and resume condition. Human-required work needs an
explicit owner decision. Never infer commit, push, merge, or publish authority.

## Objective

Add Python CI and first-time PyPI publishing.

## Current Focus

Hand off the reviewed [CI and publishing plan](docs/plans/2026-12-15-kb-python-ci-release-manifest.md)
to the Project for remote delivery and protection settings.

## Active Work

No local implementation remains. Preserve the uncommitted worktree for Project
reconciliation; the SDK fixes are included from the updated main base.

## Human Required

- Configure the required `Python checks` main rule and immutable `python-v*`
  tag protection. The pending publisher is user-confirmed; the `pypi`
  environment and enable variable were verified. Deliver the workflows only
  after the package owner reviews metadata and licensing.

## Parked / Cold Storage

Earlier SDK plans remain untouched. Their history is not cleanup authority.

## Blocked

None for local implementation. Remote publishing and repository settings are
outside current execution authority.
