# Decisions

2026-12-09: User initially approved native return values and subsequently
corrected choices to require key/description objects and return the entire
original selected object (equality-comparable), not a string key.
Explicit per-call state and score rubric; threshold defaults
to 0.5 with inclusive comparison; separate typed result methods expose metadata.
Synchronous calls only. No PR, publication, or merge.

2026-12-09: User requested a multi-language SDK repository, starting with Python
under `python/`, plus root AGENTS.md enforcing behavioral parity. No second SDK
or parity framework is authorized. User also requested a dev container following
installed setup/Git-integration skills; runtime limits must be explicit.

2026-12-09: User requests Foundry decision models with managed identity and
confirms the shared System One wire contract. Reuse the existing client through
the shared client; inject a caller-owned synchronous credential and Azure Identity's
cached/renewing bearer provider. Use the model-specific Microsoft provider path
and Cognitive Services scope, not generic Foundry scope. Azure support is an
optional extra; keep existing API-key consumers independent of Azure packages.
Credential errors are sanitized, with no inference replay or silent fallback.

2026-12-09: User rejects competing `decider()` / `Decider.from_azure()` styles.
The unreleased API now has one `Decider(url, model, *, api_key=... OR credential=...)`
constructor and no compatibility aliases/factories. Auth keywords explicitly
select the TypeSafe or Foundry route; decision semantics stay shared.
User also selects WSLC instead of Podman for container validation.
