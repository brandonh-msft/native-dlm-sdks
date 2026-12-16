# Memory Maintenance

graphify-size-check: 2026-12-09 code_files=0 project_md_bytes=0 decision=skip reason=README-only repository before bootstrap

Coverage inventory: README/title is mapped in PROJECT.md; no source, packaging,
CI, contribution templates, or release workflows existed at bootstrap.
Route test: inline client -> architecture/README.md; verification -> operations/testing.md;
contract -> research/README.md. Commands remain explicitly pending.

graphify-size-check: 2026-12-09 code_files=6 project_md_bytes=1794 decision=skip reason=single-library component with direct file map

Final refresh: the route test now resolves exact source files, public methods,
request/response invariants, package build/import, and executed offline proof
from PROJECT.md and its architecture/testing pointers. No invisible subsystems
or unresolved coverage gaps remain. No graph tooling is warranted.

CI/release coverage refresh: Python CI -> `.github/workflows/python-ci.yml`;
PyPI/version tags -> `operations/python-publishing.md` and
`.github/workflows/python-publish.yml`; retry invariants ->
`.github/scripts/python_release.py` and its tests. The Project, architecture,
operations and eval indexes now point to this workflow. No new SDK component
was added. Local proof is distinct from pending live publication/protection.
The old SDK plans remain historical, not cleanup targets. The current shared
release is in `.github/workflows/synchronized-publish.yml` and
`.github/scripts/synchronized_release.py`.
