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

## Existing Harnesses

pytest, Ruff, Pyright, and Hatchling in `python/pyproject.toml`.

## Canonical Commands

See [testing commands](operations/testing.md).

## Scaffolding Decisions

Contract tests predated implementation and failed on its missing import.
The local HTTP test exercises the public client, bearer header, endpoint,
request JSON and native bool result over an actual socket.

smoke-eval-validation:
- pass-command: `uv run --directory python pytest`
- pass-result: exit 0, 85 tests passed, including original-object and URL regressions
- negative-check: expected endpoint replaced with `/intentionally-wrong-endpoint`
- negative-command (before relocation): `uv run pytest tests\test_http.py::test_real_http_inline_decision -q`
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
