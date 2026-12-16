# Repository guide

## Layout and scope

This is a multi-language SDK monorepo for the System One decision API.
Python, TypeScript, and .NET are implemented SDKs with synchronized releases:

- `python/`: Python distribution, package manifest, local lock/environment,
  source, tests, and language-specific usage.
- `typescript/`: TypeScript package, lockfile, source, tests, and usage.
- `dotnet/`: .NET 10 SDK, solution, source, tests, and usage.
- `docs/context/`, `docs/brainstorms/`, `docs/plans/`: shared context and workflow
  requirements, plans, and evidence. Keep these accurate when scope changes.
- `config/architecture-components.json`: declared source component boundary.

Keep future SDKs in their own language directories. Do not put language package
manifests or SDK source at the root, create speculative SDK scaffolds, or rename
the Python distribution `native-dlm` or import `native_dlm` during layout
changes. Root README is the overview; `python/README.md` owns Python usage.

## Setup and checks

Use Python 3.13+ and uv. Run from the root:

```shell
uv sync --directory python --extra azure
uv run --directory python --extra azure pytest
uv run --directory python --extra azure ruff check .
uv run --directory python --extra azure ruff format --check .
uv run --directory python --extra azure pyright
uv build --directory python
```

For focused tests: `uv run --directory python --extra azure pytest tests/test_azure.py -q`.
Build outputs are in `python/dist/`; never publish them without authorization.
There is no application server, database, or credential setup for offline tests.
Do not make paid/live model calls as part of routine validation.

Python uses a typed `src` layout, Hatchling, HTTPX, and Pydantic v2. Preserve
`py.typed`, strict Pyright, and Ruff checks/formatting. Add focused behavioral
regressions in the existing tests rather than weakening checks or swallowing
errors. Keep dependencies direct and changes proportionate.

TypeScript uses pnpm. Run `pnpm --dir typescript install --frozen-lockfile`,
`pnpm --dir typescript typecheck`, `pnpm --dir typescript coverage`, and
`pnpm --dir typescript build`. Run `pnpm --dir typescript lint` and
`pnpm --dir typescript format` for lint and formatting checks. API-key use supports Node 20+; Foundry use
requires Node 22+ and the optional `@azure/identity` peer. Do not publish
packages without authorization.

.NET targets only .NET 10. Run from `dotnet` so `global.json` selects the SDK:

```shell
Set-Location dotnet
dotnet test NativeDlm.slnx -p:CollectCoverage=true -p:CoverletOutputFormat=cobertura -p:Threshold=80 -p:ThresholdType=line
dotnet pack src\NativeDlm\NativeDlm.csproj -c Release
```

Do not publish packages without authorization.

## Mandatory cross-language parity

Use https://docs.typesafe.ai/api/system-one as the wire contract. Every
**implemented** SDK must agree on behavior, not identical API spelling:

- Keep client construction coherent and discoverable. Python has one
  `Decider(url, model, *, api_key=... OR credential=...)` constructor, not
  redundant aliases or separate provider factories. Require exactly one auth
  method; explicit API-key/credential selection chooses TypeSafe/Foundry routing.
- Send required model, explicit per-call state, and correctly typed questions
  to `POST /v1/systemone` for TypeSafe with bearer API-key authentication.
  Require HTTPS for TypeSafe API-key endpoints and Foundry endpoints in all SDKs.
  Foundry uses `/providers/microsoft/v1/systemone`, an Entra bearer token, and
  the deployment name in `model`. State is the content being
  evaluated, not a substitute for describing the available choices.
- Support injected Azure credentials (synchronous in Python and asynchronous in
  TypeScript, with a token-provider callback in .NET), including system/user-assigned
  managed identity. Use the model-specific documented scope
  `https://cognitiveservices.azure.com/.default`, not generic Foundry scope.
  Require HTTPS; obtain a current token on every call through the Azure SDK's
  caching/renewal provider. Never close caller-owned credentials, silently fall
  back to an API key, or replay a decision after an authentication failure.
  Azure integration is optional for API-key-only consumers. See the
  [native decision guide](https://learn.microsoft.com/azure/foundry/foundry-models/how-to/use-foundry-models-microsoft-decision).
- Accept 1-255 choices with nonblank string `key` and `description`, reject
  duplicate keys, and send `criteria: {key: description}`. Return the entire
  original matching object, equality-comparable according to its language/type;
  preserve type/identity where the language permits. A detailed result exposes
  the same selected object plus the raw provider key and response metadata.
- Expose noul as a probability in detailed results. Boolean convenience uses
  the inclusive rule `probability >= threshold`, default 0.5; accept only finite
  thresholds in [0, 1].
- Require an explicit ordered score rubric with 1-10 levels. Scores are finite,
  potentially fractional expectations on the zero-based rubric scale, not a
  hard-coded universal scale. Validate returned score bounds and rubric keys.
- Validate known response fields strictly, including answer type, selected key,
  probabilities, legend, confidence, and usage. Unknown additive response fields
  may be ignored. Never silently coerce invalid responses or invent defaults.
- Preserve explicit input/authentication/API/transport/invalid-response failures.
  Never expose API keys, tokens, provider bodies, or request state in error messages.
  In Python and TypeScript, `timeout` bounds HTTP requests, not the whole call;
  Azure credential acquisition follows its provider's own timeout behavior.
  Keep finite HTTP timeouts, no implicit retries, and no redirect credential forwarding.

A feature, bug fix, or API-contract change must update **every implemented SDK**
and corresponding tests/docs in the same change. Inventory implemented SDKs first;
do not declare parity while any implementation is pending. Language-specific
APIs, error types, and resource-management patterns should remain idiomatic.
When adding another SDK, port the current shared behavior and focused contract
cases before marking it supported. Do not add a parity framework merely to
enforce these instructions.

## Synchronized SDK releases

Every supported SDK package must use the same release version. A change or
version bump in any one SDK must trigger a release of every supported SDK at
that exact version. Plan and validate all packages together; do not publish
one SDK independently. Recover interrupted releases using their original
version and artifacts before assigning another version. Add new SDKs to the
shared release process before marking them supported.

## Secrets

Keep credentials, environments, caches, and build outputs out of Git.
