---
manifest_schema: 3
id: inline-decision-library
workflow_shape: single-component-feature
objective_contract: true
model_tier_contract: true
workspace_isolation_contract: true
proof_governor_contract: true
pre_slice_review_contract: true
requirements: docs/brainstorms/2026-12-09-inline-decision-library-requirements.md
requirements_sha256: 1f65bb5be6b60f6723eeccee52e246da24d5c3cc188110a6a5821768b5099539
pre_slice_review:
  status: not-required
  source: docs/brainstorms/2026-12-09-inline-decision-library-requirements.md
  source_sha256: 1f65bb5be6b60f6723eeccee52e246da24d5c3cc188110a6a5821768b5099539
  mode: requirements-wide
  selected_personas_json: '[]'
  completed_personas_json: '[]'
  failed_personas_json: '[]'
  unresolved_p0: 0
  unresolved_p1: 0
  not_required_reason: Explicit choice/layout/container and Foundry managed-identity requests; one SDK component, shared wire models and verified native endpoint/scope, caller-owned credentials, no unresolved product decisions; installed setup skills govern container configuration.
status: in_progress
done_check: uv run --directory python --extra azure pytest && uv run --directory python --extra azure ruff check . && uv run --directory python --extra azure ruff format --check . && uv run --directory python --extra azure pyright && uv build --directory python
slices:
  - id: inline-decisions
    plan: docs/plans/2026-12-09-001-feature-inline-decisions-plan.md
    blockers: []
    status: in_progress
plan_run_worktree:
  mode: adopted-harness
  branch: brandonh-msft-inline-decision-library
  base: 96a40558972fffc7ab0f2e4c0948bd56320fb53e
  execution: shared-serial
  lifecycle_owner: app
delivery_authority:
  commit: false
  push_topic: false
  open_pr: false
  merge_remote_default: false
  push_remote_default: false
  integrate_remote_default: false
---

# Inline Decision Library

> Scope note: This document records the broader preserved work, including
> container and board files that are not included in the SDK/docs commit.
> Container validation and lifecycle status below are historical evidence,
> not claims about files present in this commit.

## Objective and Traceability

The sole slice implements R1-R12, one library with three closely related decision
types. There is no separate runtime, release component, or unrelated work.
User approved both product semantics and the direct dependency set.
No prior implementation exists. Stdlib transport alone cannot deliver the
requested domain API; approved dependencies supply HTTP and schema validation.

## Historical Gate Ledger (Initial Implementation)

- brainstorm-to-plan: passed. User decisions resolve the two material questions;
  requirements self-check names non-goals, failure behavior, and wire evidence.
- plan-to-work: passed. One existing declared component, one slice, empty
  dependency DAG, explicit acceptance and offline proof, no unresolved product
  questions, and matching requirements SHA-256 verified with Get-FileHash.
  allowed_next_action: kb-work docs/plans/2026-12-09-001-kb-inline-decision-library-manifest.md
- workspace: adopted app worktree verified by `git worktree list --porcelain`,
  branch/HEAD/root commands. Only task-owned bootstrap/docs dirt exists.
  No native checker or plan receipt API is installed. No native refusal was
  bypassed; equivalent Git identity evidence and live shared queue govern this
  one executor. Do not prepare a nested worktree.
- execution: current owner, context-required; authority remains local edits only.
- slice-inline-decisions-to-done: passed. Public contract and localhost API
  proof satisfy R1-R8; 74 tests pass. No unresolved dependent work.
- work-to-complete: passed.
  allowed_next_action: kb-finalize docs/plans/2026-12-09-001-kb-inline-decision-library-manifest.md
- complete-to-ship: passed. Project-native exact execution-input proof,
  functional API proof, one local structured contract review, zero open P0/P1,
  and durable memory refresh are recorded below.
  allowed_next_action: kb-complete docs/plans/2026-12-09-001-kb-inline-decision-library-manifest.md
- completion: local implementation endpoint reached under this assignment's
  explicit no-PR authority. Uncommitted task files are persisted in the
  app-owned worktree. No `local-durable` Git delivery/cleanup receipt is
  fabricated: commit, push, remote integration, and retirement remain unrequested.

## Proof Governor

Run initial failing tests, focused contract proof, then one final aggregate.
Use actual project commands instead of unavailable `cmd/kbcheck`.
No model inference, credentials, or remote mutation is part of verification.

## Prior Evidence (Invalidated by Choice Correction)

Proof: `docs/plans/2026-12-09-inline-decision-library-proof.json`.
Review: `docs/plans/2026-12-09-inline-decision-library-review.md`.
Execution fingerprint:
`a4a8bdcfd2b0ae2f92dbbdb3e2400641288dd2f5c6c301dbb80383366495b36c`.
Base HEAD remains `96a40558972fffc7ab0f2e4c0948bd56320fb53e`; no implementation
commit was requested. The fingerprint, not unchanged HEAD, identifies the work.

scope-verified-files: all 13 exact execution inputs in the proof, requirements
source, slice plan, this manifest, proof/review records, `todo.md`,
`todo-done.md`, and the eight `docs/context` route/architecture/operation/
research/decision/eval/maintenance files created by the KB bootstrap.

QA: Ruff passes; qa-browser skipped because no UI path exists.
Functional classification: functional-api, narrow risk.
Review: local structured contract emphasis; no open actionable findings.
Follow-up: two URL issues fixed, none blocked.
Knowledge: map and testing operations refreshed; no unrelated learning work.
Build storage: not-applicable (no Cargo). Cleanup: temporary assertion reverted;
stable caches retained; app-owned current worktree preserved.
Minimum dependency-floor matrix remains unverified due mirror/TLS failures;
resolved-environment and isolated-wheel checks pass.

## User-Directed Choice Revision

The user corrected R2/R5: choices require key/description objects and return
the original matching object. This replaces the earlier key-only interpretation.
Existing implementation proof/review and completion gates above are historical,
not authority for the revised execution inputs. Current work-to-complete and
complete-to-ship are pending until the revised proofs pass.

Revision stays in the same manifest, slice, app worktree, and declared component.
The original completed queue entry cannot reopen; the bounded revision claim
is `inline-decision-library-choice-objects`, on the same semantic resource
`code:inline-decision-library`, not a new workstream.
No new dependency, feature family, delivery, or publishing authority is added.

Revision plan-to-work: passed; source SHA-256 refreshed to the current
requirements, same single-slice DAG and component, explicit user correction and
verified System One criteria contract. allowed_next_action:
`kb-work docs/plans/2026-12-09-001-kb-inline-decision-library-manifest.md`.
Acceptance: exact criteria
mapping and state; original object identity/equality/type for Choice,
key/description mappings and attribute objects; generic detailed result with
raw wire answer retained; duplicate keys, missing/blank descriptions and unknown
response keys fail explicitly. Native decide/score behavior stays unchanged.
Expected files: existing client/models/exports, focused choice tests, README,
requirements, same slice/manifest and affected context/proof/review records.
Owner: current, context-required. Proof: focused choice regressions followed by
the existing aggregate and isolated-wheel smoke. No new file/component needed.

## Ordered User Follow-Ups

R9: relocate the existing Python SDK/config/tests/usage to `python/`, keeping
import/distribution identity and one component (declaration path updated).
Add root README and root AGENTS.md with mandatory behavioral parity rules.
No other SDK, parity runner, or separate workstream is introduced.

R10: then add `.devcontainer/` and `.vscode/extensions.json` using installed
skills, adapted to `python/`, and root setup guidance. Host Git exports and
credentials remain ignored/local. Registry/config/runtime proof must be honest;
unavailable container execution cannot be reported as a successful build.

These are explicit user changes to the same deliverable. Existing slice stays
serial: choice correction -> SDK move/instructions -> devcontainer -> aggregate.
Expected paths expand to the moved `python/` files, root README/AGENTS,
`.devcontainer/`, `.vscode/extensions.json`, component declaration and affected
shared KB docs. Existing dependencies and delivery restrictions are unchanged.

## Current Revision Evidence and Blocker

R1-R9 SDK correction/layout and R11 Foundry auth are verified: 99 tests, Ruff lint/format, strict
Pyright, source/wheel build and isolated installed-wheel/py.typed smoke pass
from the relocated package. Root README and AGENTS parity rules are current.

R10 files exist. All validator structure/script/feature checks pass. MCR
independently resolves the Python image, but the required validator exits 1
because Podman has no usable connection. No successful container build/run
is claimed. COPILOT_HOME is unset on this host. Host-Git integration, GPG Bridge
container settings and the user-approved Insiders Default profile installation
pass; workspace-specific enablement remains a manual UI check.

Current work-to-complete/complete-to-ship remain blocked. Current proof is a
partial, exact-input receipt, not a passing integrated receipt. A new integrated
semantic review is not dispatched until deterministic container proof passes.
The prior review is historical and cannot certify this revision.

Resume: meet host prerequisites, follow `.devcontainer/README.md`, rerun the
required validator and actual container SDK checks, refresh proof and perform
one integrated review. No commits/PRs/publishing or engine/VM provisioning
have been performed. Keep the revision queue blocked on the same resource.

Historical pre-Foundry partial proof bound 32 execution inputs:
`cb74c0f090fe9d20c80396163921e547ea1f282480ff3080feffb752625ec939`.
Proof SHA-256:
`98bca05cdf5b2e03abc699de3809bf12411efbcee400b7c69a11aee8541bef36`.
These identify the earlier blocked revision only, not current inputs or an
all-passing integrated receipt. R11's refreshed proof supersedes these hashes.

## Foundry Managed-Identity Follow-Up (R11)

User explicitly requests Azure managed identity and confirms the shared System
One contract. Model-specific Microsoft documentation verifies the Microsoft
provider path, deployment-in-model routing, Cognitive Services scope and
per-request cached/renewing token provider. Generic Foundry auth guidance uses
a different scope, so it is not substituted for this native decision endpoint.

Existing component/slice/worktree continue; preserve all container changes.
Expected changes: existing client/errors/exports, focused auth tests, optional
Azure Identity extra, Python/root usage and parity instructions, dependency
setup commands, and current context/proof/board. No provisioning, credentials,
paid calls, additional SDK, commit, PR or publishing authority is added.
R11 SDK proof now passes: 99 source tests and 99 installed-Azure-wheel tests;
lint, formatting, strict typing, distribution build, dependency consistency and
isolated base/extra installation checks pass. The base wheel runs an API-key
call without Azure and emits the optional-install guidance for `from_azure`.
No Azure credentials, live identity calls or paid inference were used.

Verification uses existing x64 Python 3.13.18 in an isolated ignored environment
because this ARM64 host's cryptography source build lacks OpenSSL; no transitive
versions were overridden. Original environment preserved. Azure Identity is a
direct optional dependency; azure-core is provided transitively.

R10's engine/manual-enable blocker remains separate and unresolved. The required
validator was rerun after adding the Azure extra to container setup: all other
checks pass; Podman still cannot connect. Overall manifest and integrated review
remain blocked, not complete. Prior review is historical.

Current partial proof binds 33 source/config/usage inputs:
`86e1599b1abdbce9023453ed658806649177677db6787808f4387430dd3213a3`.
Proof SHA-256:
`c0a16f5e5695763c0a864fd94fe3203b42c5e4328a2d0b8db1f6178bb54128e3`.
Requirements and pre-slice source bindings match the updated R1-R11 source.
Unchanged-input container checks are explicitly marked carried-forward in the
receipt; this is still not an all-passing integrated receipt.

## User-Directed Constructor Cleanup and WSLC Validation

The user rejects competing lowercase/class-factory construction styles.
Consolidate on `Decider(url, model, *, api_key=... OR credential=...)`; remove
the unreleased lowercase alias, Azure factory and generic token callback surface.
Exactly one auth method selects the documented provider route. Preserve all
decision semantics, credential ownership, lazy optional imports and sanitized
failures. Same component/slice; refresh affected tests, usage and context.

The user also directs WSLC instead of Podman for container validation (R12).
Use the actual native engine; do not fake Docker responses or treat an isolated
SDK smoke as proof of all configured host-profile/editor lifecycle integrations.
Previous receipt/fingerprints above are historical until this revision is proved.
