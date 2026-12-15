---
date: 2026-12-09
topic: inline-decision-library
brainstorm_style: kb-brainstorm
---

# Inline Decision Library

## Problem Frame

Python callers need model decisions inline in conditions, equality checks, and
numeric comparisons without constructing System One request envelopes.

## Research Summary

[System One](https://docs.typesafe.ai/api/system-one), verified 2026-12-09,
requires POST `/v1/systemone`, bearer authentication, model, state, and named
questions. Noul returns probability, not truth; score levels are zero-indexed.
Choice criteria have 1-255 entries, score rubrics 1-10.
Confidence: high for documented wire behavior; live inference is unverified.

## Requirements

- R1: Export one constructor, `Decider(url, model, *, api_key=... OR credential=...)`.
  Do not expose a redundant lowercase alias or a separate Azure factory.
  Exactly one authentication method is required: `api_key` selects TypeSafe;
  `credential` selects Foundry. URL is a server/resource base URL; append the
  appropriate provider path without discarding an encoded gateway base path.
- R2: `choose(prompt, choices, *, state)` accepts a sequence of objects with
  unique nonblank string `key` and nonblank string `description`. Send
  `{key: description}` in System One criteria, and return the entire original
  matching object, equality-comparable and preserving its identity and type.
  Supply a validated `Choice` type; accept equivalent attribute objects and
  key/description dictionaries. Bare labels and undescribed options are errors.
- R3: `decide(prompt, *, state, threshold=0.5)` returns a native bool using
  probability >= threshold, including the tie. Threshold is finite and in [0,1].
- R4: `score(prompt, criteria, *, state)` returns a native float. Criteria are
  ordered descriptions; result scale is [0, len(criteria)-1].
- R5: `choose_result` returns `ChoiceResult[T]` with `.choice` holding the
  original matching object, `.answer` preserving the raw `ChoiceAnswer` whose
  `.choice` is the wire key, plus actual response model and usage. Other result
  methods retain `Evaluation[NoulAnswer]` and `Evaluation[ScoreAnswer]`.
  Noul result exposes its probability without conflating it with a bool.
- R6: Strictly validate requests/responses, answer names/types, finite
  probability/range values, returned labels/rubric, and required metadata.
  Malformed responses raise an explicit library error, never a default decision.
  Forward-compatible extra fields are ignored; known fields are strict.
- R7: Explicit errors distinguish HTTP status, transport, and response-contract
  failures. No implicit retries or follow-redirects that could duplicate paid
  calls or leak credentials. Finite timeout, close/context-manager lifecycle.
  Never log prompts, state, credentials, or raw provider error bodies.
- R8: Ship a typed src-layout distribution, directly related docs, and offline
  tests including a real localhost HTTP round trip.
- R9: House implemented SDKs in language directories, starting only with
  `python/`. Preserve the Python package/import identity and runtime behavior.
  Keep root overview/shared KB docs and add root AGENTS.md enforcing behavioral
  parity across all implemented SDKs for contract changes, features and fixes.
  Idiomatic spellings can differ; unsupported/pending SDKs are not parity.
- R10: Add a dev container for the actual Python tooling and relocated package.
  Follow the installed dev-container and host-Git-integration skills, keep host
  credentials/config exports out of version control, verify registry references
  and configuration, and distinguish runtime-unverified from tested.
- R11: Support Azure Foundry native Microsoft decision models using caller-owned
  synchronous Azure credentials, including system/user-assigned managed identity.
  Preserve TypeSafe API-key behavior and shared System One data models.
  Use the documented `/providers/microsoft/v1/systemone` route, deployment name
  in `model`, and `https://cognitiveservices.azure.com/.default` token scope.
  Renew bearer tokens without retrying billable decisions. Sanitize credential
  errors and reject invalid bearer tokens before HTTP. Never close an injected
  shared credential. Azure Identity is an optional dependency, not required for
  existing API-key users. Add offline routing/auth/refresh/error/lifecycle proof.
- R12: Validate the container with user-selected WSLC instead of Podman.
  Preserve the configured features, mounts and lifecycle; distinguish successful
  image/SDK smoke proof from unverified host-profile and editor integration.

## Success Criteria

Examples compile as valid Python; selected objects compare equal to their
originals, and bool/float outputs compose with ordinary Python operators.
Tests assert exact endpoint/auth/request fields and
API example responses, rejected inputs, HTTP/transport failures, malformed
responses, and resource lifecycle without credentials or paid calls.

## Scope Boundaries

No images, box, async, batching, retries, model discovery, env configuration
framework, hosting, telemetry backend, publication, PR, push, or merge.
Do not implement another language SDK or elaborate parity automation.

## Key Decisions

The user's correction supersedes the earlier key-only choice return: each
option must carry key/description context and the full matching object returns.
Explicit per-call state remains required; it is not replaced by descriptions.
User approved native bool/float values, score criteria, and separate typed
result methods. User separately approved runtime `httpx` and
Pydantic v2 plus pytest/Ruff/Pyright tooling. The package is the single
user-requested component `python/src/native_dlm`.
Errors propagate rather than configuring application logging/telemetry.

## Dependencies / Assumptions

Safe assumption: package import name `native_dlm` and distribution name
`native-dlm-python` reflect the repository name; renaming is reversible and
wheel/import checks catch mismatches.
Python 3.13+ compatibility follows the installed convention template and available
interpreter; no syntax requires a newer release.
No live model quality or latency claim is made.

## Alternatives Considered

Tier 1 (no library) fails the requested inline ergonomics.
Tier 2: this README-only repository has no reusable client; the System One
documentation provides wire examples, not this Python-native abstraction.
Tier 3: stdlib HTTP/JSON can transport requests but does not supply the approved
typed validation/HTTP composition; only domain translation is new code.
Reserved `if`/`is` method names are invalid Python; ordinary operators replace
them. Hidden state and implicit score scales were rejected by the approved API.
Returning only a choice key or fabricating a newly reconstructed choice fails
the user's full-object correction.
User subsequently rejects competing `decider()` / `Decider.from_azure()` styles.
A single constructor with explicit mutually exclusive auth keywords replaces
both without unreleased compatibility aliases.

## Outstanding Questions

No unresolved ask-now or research-first items. Packaging details are
defer-to-planning. Features listed as non-goals are parked, not promised.
R9/R10 are explicit subsequent user requests, not inferred scope.
R11 is an explicit subsequent request. The user confirms Foundry shares the
System One wire contract. The model-specific Microsoft guide independently
documents routing, bearer authentication, Cognitive Services scope and typed
questions/results; its scope takes precedence over generic Foundry guidance:
https://learn.microsoft.com/azure/foundry/foundry-models/how-to/use-foundry-models-microsoft-decision

## Requirements Self-Check

Goals, failure behavior, trust boundary, non-goals, and observable criteria are
consistent with the user decisions and published schema.
Review not required: no material product/architecture uncertainty remains in
this bounded synchronous adapter after the two user decisions.

## Next Steps

`kb-plan docs/brainstorms/2026-12-09-inline-decision-library-requirements.md`
