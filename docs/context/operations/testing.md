# Testing

All commands run from the repository root and need no inference credentials.
`uv run` resolves the project automatically; do not run a separate sync first.

| Command | Scope |
|---|---|
| `uv run --directory python --extra azure pytest` | Offline contract/auth suite and localhost HTTP round trip |
| `uv run --directory python --extra azure ruff check .` | Lint source/tests |
| `uv run --directory python --extra azure ruff format --check .` | Formatting |
| `uv run --directory python --extra azure pyright` | Strict static typing |
| `uv build --directory python` | Source archive and wheel |

The public library paths are tested with HTTPX MockTransport and a short-lived
loopback server. The server is shut down/joined by its fixture. Status errors
are not retried, redirects are not followed, and provider error bodies are not
exposed in exception messages.

Wheel verification:

```powershell
uv run --isolated --no-project --with .\python\dist\native_dlm_python-0.1.0-py3-none-any.whl python -c "from pathlib import Path; import native_dlm; p=Path(native_dlm.__file__); assert 'site-packages' in str(p); assert (p.parent / 'py.typed').is_file()"
```

Negative oracle validation: the localhost test's expected endpoint was changed
to `/intentionally-wrong-endpoint`; the test failed as expected, then the
expectation was restored. Initial contract tests also failed before the
implementation existed.

No live provider, subjective model-quality, load, or CI-only proof is claimed.
The runtime dependency floor uses Pydantic 2.11 for PEP 695 generic support;
the attempted minimum-version matrix could not download its historical wheel
metadata from the configured mirror (404), and the public index fallback failed
TLS negotiation. Main locked-environment and isolated-wheel checks pass; the
minimum-version matrix is unverified, not a product test failure.

Foundry tests use a fake synchronous Azure credential and the real Azure Identity
bearer provider, never IMDS or a live identity endpoint. They exercise native
provider routing, deployment routing, exact scope/header, cached token reuse and
early renewal, sanitized acquisition failure, shared response validation,
credential ownership and non-replayed authorization errors.

This Windows ARM64 host's mirror required a source build of cryptography without
the necessary OpenSSL toolchain. Verification instead uses the existing x64
Python 3.13.18 in an isolated ignored `python/.venv-azure`, selected through
`UV_PROJECT_ENVIRONMENT`; the original environment is preserved. No dependency
versions were overridden. Base and Azure-extra wheels are checked separately.
