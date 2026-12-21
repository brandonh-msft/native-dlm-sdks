# Testing

All commands run from the repository root and need no inference credentials.
`uv run` resolves the project automatically; do not run a separate sync first.
Development targets Python 3.15 while retaining Python 3.13+ support.
For changes affecting Python, CI tests 3.13, 3.14 and 3.15; the stable
`Python checks` job requires all three to pass. Other changes skip the matrix
and complete that required status successfully. See the
[workflow path rules](python-publishing.md#what-runs).

The SDK suite prints per-module coverage and missing lines, writes
`python/coverage.xml`, and fails when total SDK coverage is below 80%.
CI uploads the XML as `python-coverage-<version>` for each matrix job, including
failed test runs when a report is available. Reports are retained for 14 days.
Coverage measures `native_dlm`, not tests or release tooling.

## TypeScript

Run these commands from the repository root:

```shell
pnpm --dir typescript install --frozen-lockfile
pnpm --dir typescript lint
pnpm --dir typescript format
pnpm --dir typescript typecheck
pnpm --dir typescript coverage
pnpm --dir typescript build
python -m unittest discover -s .github/scripts -p "test_typescript_*.py"
python -m unittest discover -s .github/scripts -p "test_synchronized_release.py"
```

The TypeScript coverage gate requires 80% in each reported category. Tests use
mock responses and fake Azure credentials. CI tests Node 22, 24, and 26.
Foundry tests run on Node 22 or later. Release-helper tests
mock GitHub and npm metadata and do not publish packages.

## Python

| Command | Scope |
|---|---|
| `uv run --directory python --extra azure pytest` | Offline contract/auth suite |
| `uv run --directory python --extra azure ruff check .` | Lint source/tests |
| `uv run --directory python --extra azure ruff format --check .` | Formatting |
| `uv run --directory python --extra azure pyright` | Strict static typing |
| `uv build --directory python` | Source archive and wheel |

The public library paths are tested with HTTPX MockTransport. Status errors
are not retried, redirects are not followed, and provider error bodies are not
exposed in exception messages.

Wheel verification:

```powershell
uv run --isolated --no-project --with .\python\dist\native_dlm-0.1.0-py3-none-any.whl python -c "from pathlib import Path; import native_dlm; p=Path(native_dlm.__file__); assert 'site-packages' in str(p); assert (p.parent / 'py.typed').is_file()"
```

Historical negative oracle validation: the former localhost test's expected endpoint was changed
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

## CI and release checks

See [publishing setup and failure handling](python-publishing.md).
The new workflows use the same Python checks, with Azure dependencies enabled.
Release helpers use existing pytest, Ruff and Pyright development dependencies:

```powershell
uv run --directory python ruff check ..\.github\scripts
uv run --directory python ruff format --check ..\.github\scripts
uv run --directory python pyright --project ..\.github\scripts
uv run --directory python --extra azure pytest tests ..\.github\scripts\test_python_release.py -q
```

These checks pass against integrated main base
`a7b91988ddc52ab35491efdb1cfbcd5f823b31b0`: 126 tests and 17 subtests.
A build-only 0.1.1 copy also passed all 109 SDK tests and Twine 7.0.0 checks.
The actual manifest CLI recorded distribution hashes, then a deliberately wrong
expected hash failed for the intended artifact-integrity error; no source or
artifact was mutated. The rename was checked by installing the 0.1.0 wheel
in isolation, importing `native_dlm`, checking distribution name `native-dlm`,
and confirming `py.typed`.

The every-commit release workflows pass Actionlint 1.7.12 without ignored
diagnostics. They no longer depend on `concurrency.queue`: main history and
immutable release receipts hold pending work, and a schedule catches up on
replaced workflow events. Live execution of the new release workflow and new
package uploads are not claimed.

The release helpers pass 229 tests and 326 subtests, Ruff lint and formatting,
and strict Pyright. Focused cases cover documentation-only releases,
multi-commit push source lists, exact-source CI attempts, duplicate and reordered
notifications, failed or pending CI, unfinished releases, missing history,
and scheduled source selection. Review regressions also cover exact GitHub
Release metadata, original-attempt recovery after activation, source-specific
Python history, and a 100-release idle scan limited to four GitHub requests.

The action/dependency refresh passes 128 tests and 23 subtests on this host's
Python 3.13.18, 3.14.10 and 3.15.2. Source/helper lint, formatting, strict typing,
wheel/sdist build and strict Twine checks pass on 3.15.2 using the latest
packages available on the configured corporate feed.
See [version policy](python-publishing.md#dependency-and-interpreter-policy)
for the verified versions and the Python patch-availability limitation.
