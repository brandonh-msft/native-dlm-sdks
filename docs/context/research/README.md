# Research

Authoritative source: https://docs.typesafe.ai/api/system-one (read 2026-12-09).
POST `/v1/systemone`, bearer authorization, required model/state/questions.
Choice criteria are a mapping (1-255 entries); score criteria are ordered
(1-10 levels). Responses require model, named answers, and usage.
Noul answers contain a 0-1 probability. Choice/score answers include confidence
and probability maps; scores also include a rubric legend.
The documented choice answer is a criterion with the highest probability; ties
remain valid. Last checked 2026-12-15.

Pydantic's [PEP 695 support tracking](https://github.com/pydantic/pydantic/issues/9782)
targets v2.11; the library's lower bound is 2.11 because its typed result model
uses the native generic class syntax. Exact lower-bound execution remains
unverified due historical-wheel mirror/TLS failures; current resolved versions
and an isolated built wheel are exercised.

The corrected choice API maps each option's key to its description and keeps
per-call state as the separate evaluation context; the original matching
object returns locally. It does not send an unexplained list of bare labels.

Dev-container tooling follows the existing Ruff/Pyright configuration.
[VS Code's Python tutorial](https://code.visualstudio.com/docs/python/python-tutorial)
and the Microsoft Python/Pylance Marketplace listings support Python test/editor
integration and Pyright-based language support. [Astral's editor guide](https://docs.astral.sh/ruff/editors/setup/)
and [Ruff's Marketplace listing](https://marketplace.visualstudio.com/items?itemName=charliermarsh.ruff)
identify the maintained linter/formatter; its public source/release API showed
recent activity and no archive flag. No redundant Black extension is added.
The [official Python dev-container image](https://github.com/devcontainers/images/tree/main/src/python)
is the reference implementation for the Python/vscode-user base.

Feature manifests resolve for GitHub CLI, Copilot CLI, PowerShell and uv.
MCR independently resolves the Python base image. These checks do not replace
the failed engine-dependent validator or prove a successful container startup.

## Foundry Native Decisions

[Microsoft's model-specific guide](https://learn.microsoft.com/azure/foundry/foundry-models/how-to/use-foundry-models-microsoft-decision)
documents resource-root `/providers/microsoft/v1/systemone`, deployment name in
`model`, and shared System One questions/results. Its Python example explicitly
uses `get_bearer_token_provider` with
`https://cognitiveservices.azure.com/.default`; do not substitute the generic
Foundry `https://ai.azure.com/.default` scope. Azure API keys use `api-key`, a
different scheme from TypeSafe's bearer key; this change adds Entra auth only.

[ManagedIdentityCredential](https://learn.microsoft.com/python/api/azure-identity/azure.identity.managedidentitycredential)
supports managed-identity hosting environments, defaults to system-assigned
identity, accepts a user-assigned `client_id`, and owns a closable transport.
The SDK does not own the supplied credential. Ordinary local development needs
an explicitly selected developer credential instead of assuming MI exists.
Least-privilege deployment access must be configured by the operator; no role
assignment or live Azure inference/authentication was performed.
