# Project Map

Bootstrap: 2026-12-09
Bootstrap confidence: verified

## What This Is

A multi-language SDK repository for inline decisions using
[System One](https://docs.typesafe.ai/api/system-one). Python is the only
implemented SDK; root AGENTS.md enforces parity for future supported SDKs.

## How To Run

`uv run --directory python python -c "from native_dlm import Decider; print(Decider.__name__)"`
installs and imports the library. Real decisions need a caller-provided API key
or Foundry deployment plus injected Azure credential (`--extra azure`);
see [usage](../../python/README.md).

## How To Test

Use `uv run --directory python --extra azure pytest` for offline contract/auth/localhost tests.
See [testing](operations/testing.md) for all root commands and wheel proof.

## Current Architecture

One component: `python/src/native_dlm`. HTTPX provides the synchronous transport;
Pydantic validates typed boundary models. No service, UI, database, or deployment.

## Subsystem Index

| Area | Read This | Use When | Confidence |
|---|---|---|---|
| Inline Python client | [Architecture index](architecture/README.md) | Public API and System One boundary | Verified |
| Verification | [Testing](operations/testing.md) | Contract and package checks | Verified |
| Python CI and publishing | [Publishing](operations/python-publishing.md) | PR checks, patch tags, first-time PyPI setup and retries | Local implementation; live publishing unverified |

## Current Work Pointers

See the [work board](../../todo.md) and
[CI/publishing plan](../plans/2026-12-15-kb-python-ci-release-manifest.md).
The original SDK [manifest](../plans/2026-12-09-001-kb-inline-decision-library-manifest.md)
remains historical evidence.

## Known Sharp Edges

System One noul is a probability, not a boolean. Scores use explicit ordered
criteria indexed from zero. Python `if` and `is` cannot be method names.

## Research Index

[External contract](research/README.md).

## Do Not Repeat

Do not omit request state or score criteria, invent wire fields, or make paid
calls during tests. No package publication or PR is authorized.

## Maintenance Notes

Installed KB checker binaries are unavailable; use project-native checks.
