---
id: python-ci-release
status: done
blockers: []
model_tier: large
execution_owner: current
owner_reason: trust-required
owning_component: python/src/native_dlm
test_level: integration
functional_risk: release authorization and immutable artifact mapping
execution_class: verification-only
cost_tier: 3
cheaper_option_ruled_out: GitHub and PyPA actions handle execution and upload, but do not assign retry-safe patch versions or verify conflicting files.
model_requirements: Cross-job trust, immutable version records, failure recovery and standard-library tests.
escalation_triggers: Protected-source changes, unknown publisher ownership, live publication, settings changes or tag-protection bypass.
token_budget: 12000
expected_files:
  - .github/workflows/python-ci.yml
  - .github/workflows/python-publish.yml
  - .github/scripts/python_release.py
  - .github/scripts/test_python_release.py
  - docs/context/operations/python-publishing.md
  - .github/scripts/ruff.toml
  - .github/scripts/pyrightconfig.json
touch: [.github, docs/context, docs/plans, todo.md, todo-done.md]
do_not_touch: [python/src, python/tests, config]
shared_edits: Additive KB pointers only; reconcile later with the Project.
proof_check: uv run --directory python --extra azure pytest ../.github/scripts/test_python_release.py -q
---

# Deliver Python CI and safe release automation

1. Use pinned verified actions and stable `Python checks` job name. Run every
   requested event without path filters or main-CI cancellation.
2. Validate workflow_run repository, conclusion, branch, original event and
   triggering SHA. Build only that source; privileged helpers come from the
   default workflow revision, not downloaded CI artifacts.
3. Serialize release jobs. Validate earlier push-CI completion/publication before
   assigning the next patch. Record hashes, source and artifact run in a tag.
4. Build without tag-write or OIDC access. Recheck lint, format, typing and tests
   after workspace-only version replacement. Keep original source unchanged.
5. Reuse exact artifacts on retry; hash-check local and existing PyPI files
   before skip-existing upload. Verify completion afterward. Fail explicitly
   on conflicts or missing recovery artifacts.
6. Explain PyPI properties, recommended metadata, environment/tag protection and
   required-check setup. Never claim that YAML enforces branch protection.

## Proof

Offline helper tests cover event filtering, patch assignment, out-of-order
completion, manual uploads, retry mapping and partial-upload hash conflicts.
Workflow validation checks YAML/action expressions. Run existing Python checks
if the local host can resolve its Azure dependencies; record genuine blockers.
Live tag/OIDC/environment and PyPI upload checks are not authorized.

## Completion

The user's later naming request permits manifest and README/AGENTS updates.
The existing `native_dlm` namespace and SDK behavior are preserved.
Ruff/Pyright helper configuration was added as discovered tooling scope:
it extends existing lint rules and the existing test-assert exception.
Local checks and one reliability review pass. The Project configured the
environment and enable variable, but live release execution remains pending.
