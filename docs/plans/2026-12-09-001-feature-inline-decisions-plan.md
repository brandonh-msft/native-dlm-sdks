---
id: inline-decisions
title: Inline choice, boolean, and score decisions
status: blocked
owner: e540535a-d079-47b1-9796-1132c5ce1e9f
blockers: []
blocker_reason: Required container validator cannot connect to Podman; COPILOT_HOME unset; GPG workspace enablement manual check pending.
resume_condition: Meet documented host prerequisites, pass validator and container SDK proof, then refresh integrated review.
verification_mode: integration
test_level: functional-api
functional_risk: narrow
execution_class: shared-serial
model_tier: medium
model_requirements: typed Python, HTTP contracts, local tool use
escalation_triggers: new API semantics, new runtime dependency, paid calls
token_budget: 16000
cost_tier: 6
cheaper_option_ruled_out: README and stdlib HTTP do not implement approved typed decision semantics
owning_component: python/src/native_dlm
execution_owner: current
owner_reason: context-required
source_preference: automatic
selected_route: current orchestrator
telemetry: unavailable
proof_check: uv run --directory python --extra azure pytest
---

# Inline Decisions

## Context and Scope

Implement R1-R12 from the requirements source in this app-provided worktree.
The current owner retains the external contract and user-approved API context;
one tightly coupled adapter does not benefit from worker fan-out.
No context/impact packet is needed for a new single-component repository.
No native KB leases/checker exist: the shared work queue is the serialized
ownership authority for linked local worktrees, not a global lock.

## Expected Files

Keep package manifest/version/source/tests/usage under `python/`.
Root `.editorconfig`/`.gitignore` and shared KB docs remain at root.
Add root AGENTS.md with parity rules and root README overview.
Add `.devcontainer/` setup and `.vscode/extensions.json` using installed skills.
Update affected project context/board documents and component path.

## Ordered Execution

1. Define offline contract tests and package configuration; confirm tests fail
   before implementation. Preserve test oracles except explained corrections.
2. Implement all three typed/native decision paths and bounded HTTP boundary.
   Pass exact request/response and rejected-response cases.
3. Exercise the public client through a localhost HTTP server; assert the
   endpoint, bearer auth, body and native return value, and resource cleanup.
4. Document installation, URL/state/rubric/threshold policy, metadata, errors,
   and lifecycle; build/install the wheel and import its typed public API.
5. User follow-up R11: support `Decider(url, model, credential=...)`
   using the model-specific provider path and Cognitive Services token scope.
   Inject Azure Identity's cached/renewing bearer provider into the same client;
   preserve static-key calls. Credentials remain caller-owned; map Azure
   credential failures to a sanitized AuthenticationError, without HTTP replay.
   Add Azure Identity as an optional extra only, and focused offline tests.
   R10's unavailable container runtime does not prevent this SDK work.
6. User cleanup: one constructor and explicit mutually exclusive auth keywords;
   remove the unreleased lowercase alias, Azure factory and token callback surface.
   User-selected WSLC replaces Podman for current container validation.

## Acceptance and Scenarios

Original choice object / native bool / float composition, actual metadata, documented
request shapes, threshold boundary 0.5, score 1.7 on a three-level rubric,
unknown labels, malformed/missing answer fields, invalid probabilities,
non-JSON responses, 401/422/429/500, transport failure, closed client, and no
automatic retries/credential-bearing redirects.
Foundry adds exact native routing/scope/header/deployment assertions, token
reuse and renewal, sanitized acquisition failure, credential lifetime, invalid
tokens and unchanged API-key-only imports. Azure Identity is an explicitly scoped
optional runtime addition for R11, not a transitive-version override.

## Protected Oracles

Published System One example shapes and user-approved return semantics.
Tests must fail against absent implementation and a deliberately wrong endpoint.

## Boundary

No unrelated components, features, credential reads, network inference, or
delivery. Do not commit unless explicitly authorized; preserve changes locally.

## Outcome

Current revision: R1-R9 and R11 verified with 99 tests from source and an installed
Azure-extra wheel, quality/build checks and a base wheel without Azure packages.
R10 configuration is drafted; all static
validator checks except the unavailable Podman image check pass. Whole-task
completion and integrated review remain blocked; see the manifest.

Historical outcome below is invalidated for R2/R5 by the user's choice-object
correction. Re-execute in the same component/slice: key/description objects
map to wire criteria, and choose returns the original matching object, with
generic ChoiceResult preserving the object plus raw wire metadata. State,
boolean/score semantics and delivery boundaries remain unchanged.

R1-R8 implemented. `uv run pytest -q`: 74 passed; Ruff, formatting, strict
Pyright, source/wheel build, and isolated installed-wheel import passed.
Real HTTP smoke proof and intentionally broken endpoint detection are recorded
in `docs/plans/2026-12-09-inline-decision-library-proof.json`.
Forecast delta: `uv.lock` remains generated/local and ignored to avoid imposing
the machine's package mirror. Workflow proof/review records are required
supporting artifacts. No unrelated paths changed.
