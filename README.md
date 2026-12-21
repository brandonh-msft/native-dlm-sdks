# Native Decision Language Model (DLM) SDKs

Idiomatic inline decisions backed by the [System One API](https://docs.typesafe.ai/api/system-one).
This repository houses language SDKs.

| SDK | Package / import | Documentation | Build and test |
|---|---|---|---|
| Python 3.13+<br>[![PyPI version](https://img.shields.io/pypi/v/native-dlm)](https://pypi.org/project/native-dlm/) | `native-dlm` / `native_dlm` | [Usage and API](python/README.md) | [![Python CI](https://github.com/brandonh-msft/native-dlm-sdks/actions/workflows/python-ci.yml/badge.svg?branch=main)](https://github.com/brandonh-msft/native-dlm-sdks/actions/workflows/python-ci.yml?query=branch%3Amain) |
| TypeScript / Node 22+<br>[![npm verified snapshot](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fbrandonh-msft%2Fnative-dlm-sdks%2Fpackage-badge-snapshots%2Fbadges%2Ftypescript.json)](https://github.com/brandonh-msft/native-dlm-sdks/pkgs/npm/native-dlm) | `@brandonh-msft/native-dlm` | [Usage and API](typescript/README.md) | [![TypeScript CI](https://github.com/brandonh-msft/native-dlm-sdks/actions/workflows/typescript-ci.yml/badge.svg?branch=main)](https://github.com/brandonh-msft/native-dlm-sdks/actions/workflows/typescript-ci.yml?query=branch%3Amain) |
| .NET 10<br>[![NuGet verified snapshot](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fbrandonh-msft%2Fnative-dlm-sdks%2Fpackage-badge-snapshots%2Fbadges%2Fdotnet.json)](https://github.com/brandonh-msft/native-dlm-sdks/pkgs/nuget/NativeDlm) | `NativeDlm` | [Usage and API](dotnet/README.md) | [![.NET CI](https://github.com/brandonh-msft/native-dlm-sdks/actions/workflows/dotnet-ci.yml/badge.svg?branch=main)](https://github.com/brandonh-msft/native-dlm-sdks/actions/workflows/dotnet-ci.yml?query=branch%3Amain) |

The Python badge uses PyPI. The GitHub Packages badges show the last verified
release snapshots, not live registry versions. Checks and badge caches can lag.
See the [snapshot status and check time](https://github.com/brandonh-msft/native-dlm-sdks/blob/package-badge-snapshots/badges/metadata.json) and
[workflow runs](https://github.com/brandonh-msft/native-dlm-sdks/actions/workflows/package-badges.yml).
See [badge setup and limitations](docs/context/operations/dotnet-publishing.md#package-badge-snapshots).

Choices carry both a key and a description. Each call supplies the state to
evaluate, and selection returns the original matching choice object rather
than just its key. Boolean decisions and rubric-based scores fit directly into
ordinary control flow. See each SDK guide for examples and response metadata.

All three SDKs support TypeSafe API keys and Microsoft Foundry with injected Azure
credentials, including system/user-assigned managed identity. See the
[Python](python/README.md#microsoft-foundry-and-managed-identity) and
[TypeScript](typescript/README.md#microsoft-foundry) Foundry guides and the
[.NET](dotnet/README.md#microsoft-foundry).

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

Tests use offline transports and fixtures, never credentials or paid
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

CI checks Node 22, 24, and 26.
For .NET, run from `dotnet` so `global.json` selects only the .NET 10 SDK:

```powershell
Set-Location dotnet
dotnet test NativeDlm.slnx -p:CollectCoverage=true -p:CoverletOutputFormat=cobertura -p:Threshold=80 -p:ThresholdType=line
dotnet pack src\NativeDlm\NativeDlm.csproj -c Release
```

All three SDKs release together at the same version. After automatic release
activation, every main commit, including documentation changes, waits for all
three SDK CIs before publishing. Python uses PyPI;
TypeScript and .NET use GitHub Packages. Publishing remains disabled until
all release flags and registry settings are configured. See the
[PyPI setup](docs/context/operations/python-publishing.md) and
[npm setup](docs/context/operations/typescript-publishing.md) and
[NuGet setup](docs/context/operations/dotnet-publishing.md)
for permissions and recovery.

## Cross-language contract

[AGENTS.md](AGENTS.md) defines mandatory behavioral parity for every implemented
SDK. New features, fixes, and contract changes must update all supported SDKs,
their tests, and their docs together. Future SDKs are not supported until they
implement the current shared contract; language-specific API spellings may differ.

## License

[MIT](LICENSE). Author and maintainer: `brandonh-msft`.
