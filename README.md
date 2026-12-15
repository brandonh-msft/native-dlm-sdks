# Native DLM SDKs

[![PyPI version](https://img.shields.io/pypi/v/native-dlm)](https://pypi.org/project/native-dlm/)
[![Python CI](https://github.com/brandonh-msft/native-dlm-sdks/actions/workflows/python-ci.yml/badge.svg?branch=main)](https://github.com/brandonh-msft/native-dlm-sdks/actions/workflows/python-ci.yml?query=branch%3Amain)

Idiomatic inline decisions backed by the [System One API](https://docs.typesafe.ai/api/system-one).
This repository houses language SDKs.

| SDK | Package / import | Documentation |
|---|---|---|
| Python 3.13+ | `native-dlm` / `native_dlm` | [Usage and API](python/README.md) |
| TypeScript / Node 20+ | `native-dlm` | [Usage and API](typescript/README.md) |

The TypeScript package is not yet published to npm.

Choices carry both a key and a description. Each call supplies the state to
evaluate, and selection returns the original matching choice object rather
than just its key. Boolean decisions and rubric-based scores fit directly into
ordinary control flow. See each SDK guide for examples and response metadata.

Both SDKs support TypeSafe API keys and Microsoft Foundry with injected Azure
credentials, including system/user-assigned managed identity. See the
[Python](python/README.md#microsoft-foundry-and-managed-identity) and
[TypeScript](typescript/README.md#microsoft-foundry) Foundry guides.

## Development

Install [uv](https://docs.astral.sh/uv/), then run from the root.
Development and release builds target Python 3.15; the package supports Python
3.13+ and CI tests 3.13, 3.14 and 3.15. CPython does not designate LTS releases.

```shell
uv sync --directory python --extra azure
uv run --directory python --extra azure pytest
uv run --directory python --extra azure ruff check .
uv run --directory python --extra azure ruff format --check .
uv run --directory python --extra azure pyright
uv build --directory python
```

Tests use fixtures and a localhost HTTP server, never credentials or paid
inference. Build artifacts go to `python/dist/`. The source package and tests
live under `python/src/` and `python/tests/`.

For TypeScript, install [pnpm](https://pnpm.io/) and run:

```shell
pnpm --dir typescript install --frozen-lockfile
pnpm --dir typescript lint
pnpm --dir typescript format
pnpm --dir typescript typecheck
pnpm --dir typescript coverage
pnpm --dir typescript build
```

CI checks Node 20, 22, 24, and 26. Foundry needs Node 22 or later.
The [npm release workflow](docs/context/operations/typescript-publishing.md)
stays disabled until its trusted publisher is configured and explicitly enabled.

`Python CI` runs on PRs targeting `main` and pushes to `main`.
Python checks run only when Python package or build inputs change. Unrelated docs
and other SDKs complete the required `Python checks` status without running Python.
The separate publishing workflow creates a patch-version tag, publishes to PyPI,
and creates a GitHub Release only after relevant main-push CI passes. See the
[first-time PyPI setup](docs/context/operations/python-publishing.md) for the
required repository settings, package metadata and retry behavior.

## Cross-language contract

[AGENTS.md](AGENTS.md) defines mandatory behavioral parity for every implemented
SDK. New features, fixes, and contract changes must update all supported SDKs,
their tests, and their docs together. Future SDKs are not supported until they
implement the current shared contract; language-specific API spellings may differ.

## License

[MIT](LICENSE). Author and maintainer: `brandonh-msft`.
