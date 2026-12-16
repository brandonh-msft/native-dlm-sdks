# Eval Map

Checked: 2026-12-09

## App Pattern

Python library wrapping an external decision API; primary workflow verified
from the user's request and the public System One schema.

## Primary Workflows

| Workflow | Surface | Current Proof | Gap | Priority |
|---|---|---|---|---|
| Inline choice/boolean/score | Python API and HTTP | `python/tests/test_client.py`, `python/tests/test_http.py` | Live decision quality not evaluated | High |
| Errors and malformed responses | HTTP trust boundary | Strict schema/error tests | No gap for offline scope | High |
| Python CI and immutable patch publishing | GitHub events, tag ledger and PyPI files | Release-helper tests and actual versioned-build/manifest CLI | Live Actions/OIDC/tag protection and PyPI publication unverified | High |

## Existing Harnesses

pytest, Ruff, Pyright, and Hatchling in `python/pyproject.toml`.

## Canonical Commands

See [testing commands](operations/testing.md).

## Scaffolding Decisions

Contract tests predated implementation and failed on its missing import.
The HTTPS mock-transport test exercises the public client, bearer header,
endpoint, request JSON and native bool result without a network connection.

smoke-eval-validation:
- pass-command: `uv run --directory python pytest`
- pass-result: exit 0, 85 tests passed, including original-object and URL regressions
- negative-check: expected endpoint replaced with `/intentionally-wrong-endpoint`
- negative-command (historical localhost test): `uv run pytest tests\test_http.py::test_real_http_inline_decision -q`
- negative-result: failed-as-expected, exit 1
- reverted: yes, restored `/v1/systemone` immediately afterward

## Deterministic vs LLM-Judged

All local proofs are deterministic. Decision quality is not measurable without
the user's task-specific dataset and paid service access.

## Credentials / Session Requirements

Local checks need none. Live inference is not authorized by this task.

## Dashboard / Export Options

None required.

## Open Eval Gaps

Live provider behavior remains unverified; offline tests prove contract wiring.
Minimum dependency versions could not be downloaded in this environment; see
the exact limitation in [testing operations](operations/testing.md).

## CI and publishing proof

Release assignment, event eligibility, out-of-order refusal, artifact integrity,
manual-upload conflicts and partial-upload recovery are deterministic checks.
The integrated package/helper suite passes 126 tests and 17 subtests. The
versioned-build smoke runs the real manifest CLI and checks actual distribution
hashes. A changed expected digest fails with the artifact-integrity error,
without changing the artifact; the negative expectation is not saved.
See [proof commands](operations/testing.md) and
[first-time publishing prerequisites](operations/python-publishing.md).
Live tag/OIDC/upload proof is deferred until owner-approved delivery.
