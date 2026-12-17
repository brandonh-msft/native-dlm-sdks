# Architecture

The declared components are `python/src/native_dlm`, `typescript/src`, and
`dotnet/src/NativeDlm`.
Each component owns its package and build configuration.

| First file | Responsibility |
|---|---|
| `python/src/native_dlm/__init__.py` | Public constructors, typed results, errors |
| `python/src/native_dlm/client.py` | Inline choose/decide/score, metadata methods, HTTP boundary |
| `python/src/native_dlm/models.py` | Strict request/response models, Choice/ChoiceResult, JSON state |
| `python/src/native_dlm/errors.py` | Sanitized auth, status, transport, and response-contract errors |
| `python/pyproject.toml` | Hatchling distribution, dependencies, Ruff/Pyright/pytest configuration |

`Decider` owns one HTTPX connection pool. Each public evaluation makes one
synchronous POST with a single named question (`decision`), bearer auth, model,
and explicit state. Result methods validate model/usage and the appropriate
answer, then match choice keys or score rubric to the caller's request.
The selected choice must have a highest reported probability; ties are valid.
Choices require key/description objects and send criteria mapping each key to
its description. Selection returns the exact original object with generic type
preserved; `ChoiceResult[T]` retains it alongside raw wire metadata.
Convenience methods return the object/bool/float without a second request.

Noul conversion is inclusive (`probability >= threshold`, default 0.5). Scores
are expected zero-based rubric positions, never normalized percentages.
Unknown response fields are ignored for forward compatibility; known fields
are strict. Python has no local inference, automatic retries, redirects, persistence,
async calls, logging configuration, telemetry backend, or automatic credential construction.

`Decider(resource_url, deployment, credential=...)` reuses this
boundary with `/providers/microsoft/v1/systemone` and the deployment as model.
Optional Azure Identity supplies a cached/renewing bearer provider for the
verified Cognitive Services scope. Each call obtains a current token before
HTTP. Credential acquisition errors are sanitized; credentials stay caller-owned.
`Decider(url, model, api_key=...)` uses TypeSafe's static bearer key.
API keys and Azure tokens must contain only printable non-space ASCII characters.
Client request validation errors omit rejected values and exception chains.
Both backends share one constructor; no lowercase alias or provider factory is public.

Server base paths retain their raw URL encoding when appending `/v1/systemone`.
HTTPS is required for both providers. Context management or `close()`
releases resources. Failures are exceptions, not default decisions.

Tests live in `python/tests/test_client.py` (wire/decision semantics) and
`python/tests/test_http.py` (HTTP transport and failure/lifecycle behavior).
`python/tests/test_azure.py` covers Foundry routing/auth/refresh and credential ownership offline.
The `py.typed` marker ships in the wheel. A developer-local `uv.lock` is ignored
so personal index/mirror configuration does not become this library's policy.

The distribution is `native-dlm`; the import namespace remains `native_dlm`.
See [CI and publishing](../operations/python-publishing.md) for the workflow
trust boundary, immutable tag records and retry handling.

## TypeScript

`typescript/src/index.ts` provides the same decision contract with asynchronous
methods and the Fetch API. A choice result retains the original object. An
optional Azure Identity peer provides cached tokens for Foundry calls. The
client rejects redirects and does not retry decisions. Offline tests cover the
wire format, credential handling, validation, and HTTP behavior.
See [TypeScript CI and publishing](../operations/typescript-publishing.md) for
the release gate and npm setup.

## .NET

`dotnet/src/NativeDlm` provides asynchronous calls using `HttpClient` and an
injected token callback for Foundry, with no Azure package dependency. It returns
the original selected choice and rejects changes to that choice during a
request. Tests use an in-memory HTTP handler. The shared release workflow
packs it at the same version as Python and TypeScript and verifies its
GitHub Packages bytes before completing a release. Publishing remains disabled.
See [.NET CI and publishing](../operations/dotnet-publishing.md).
