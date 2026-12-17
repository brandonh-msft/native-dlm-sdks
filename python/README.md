# native-dlm

Inline, typed Python decisions backed by the
[System One API](https://docs.typesafe.ai/api/system-one).
Requires Python 3.13 or newer.

## Get started

From this SDK's `python/` directory, `uv run` installs the project automatically:

```powershell
uv run python -c "from native_dlm import Decider; print(Decider.__name__)"
```

To use the published package in another project, run `uv add native-dlm` or
`python -m pip install native-dlm`. The Python import is `native_dlm`;
Python identifiers cannot contain hyphens.

To develop against a local SDK checkout instead, run
`uv add D:\path\to\native-dlm-sdks\python` in the consuming project.

```python
import os

from native_dlm import Choice, Decider

message = {"subject": "Refund", "body": "I was charged twice this month."}
billing = Choice(key="billing", description="Invoices, charges, payments, and refunds")
support = Choice(key="support", description="Product help and troubleshooting")

with Decider(
    "https://api.typesafe.ai",
    "jev-latest",
    api_key=os.environ["TYPESAFE_API_KEY"],
) as d:
    if d.choose("Route this message", [billing, support], state=message) == billing:
        print("Send to billing")

    if d.decide("Does this need a refund?", state=message, threshold=0.8):
        print("Review refund")

    if (
        d.score(
            "How urgent is this?",
            ["Can wait", "Needs attention this week", "Needs attention today"],
            state=message,
        )
        > 1
    ):
        print("Prioritize")
```

Each method makes **one synchronous, potentially billable request**.
Use a context manager or call
`close()` when finished. Do not share a client across processes.

## Microsoft Foundry and Managed Identity

Install the published optional Azure integration with
`uv add "native-dlm[azure]"` or `python -m pip install "native-dlm[azure]"`.
For a local SDK dependency, use
`uv add D:\path\to\native-dlm-sdks\python --extra azure`.
From this SDK checkout, run commands with `uv run --extra azure ...`.
API-key-only users do not need Azure Identity.

Use the **resource endpoint**, such as
`https://my-resource.services.ai.azure.com`, and an existing Microsoft decision
**deployment name**, not its catalog model name or a project/operation URL:

```python
import os

from azure.identity import ManagedIdentityCredential

from native_dlm import Decider

with (
    ManagedIdentityCredential() as credential,
    Decider(
        os.environ["AZURE_FOUNDRY_ENDPOINT"],
        os.environ["AZURE_DECISION_DEPLOYMENT"],
        credential=credential,
    ) as d,
):
    if d.decide("Does this need a refund?", state="I was charged twice."):
        print("Review refund")
```

`ManagedIdentityCredential()` selects the system-assigned identity. For a
user-assigned identity, use `ManagedIdentityCredential(client_id="its-client-id")`.
Enable that identity on a supported Azure host and grant it inference access to
the Foundry deployment. Creating a credential does not grant access or create an
identity. An ordinary local machine/dev container has no managed identity;
for local development, explicitly inject an appropriately configured
`DefaultAzureCredential` instead if you want developer sign-in.

With `credential=`, `Decider` appends `/providers/microsoft/v1/systemone` and sends the deployment
as `model`, using `Authorization: Bearer <Entra token>`. It requests
`https://cognitiveservices.azure.com/.default`, as documented for the
[native Microsoft decision endpoint](https://learn.microsoft.com/azure/foundry/foundry-models/how-to/use-foundry-models-microsoft-decision),
not the scope used by some other Foundry APIs. HTTPS is required.
Choices, state, thresholds, rubrics, validation and detailed results are identical
to TypeSafe calls; the returned model may differ from the deployment name.

Reuse both client and credential. Azure Identity's bearer provider caches tokens
and renews them before expiry; acquisition is lazy, on the first decision.
`Decider.close()` closes only its HTTP pool, **not your credential**. The example
closes both in reverse order. The inference timeout does not bound credential
acquisition; configure credential networking separately through Azure Identity.
Azure credential failures become sanitized `AuthenticationError`s. HTTP 401/403
remain `APIError`s; neither causes an inference retry or API-key fallback.

Both backends use the same constructor:
`Decider(url, model, api_key=...)` for TypeSafe or
`Decider(url, model, credential=...)` for Foundry. Supply exactly one
authentication keyword. `model` is the TypeSafe model alias or Foundry deployment
name. API-key authentication uses TypeSafe's bearer-key scheme, not Foundry's
separate `api-key` header.

On Windows ARM64, Azure Identity's cryptography dependency may require x64
Python when a compatible native wheel is unavailable.

## API

| Method | Return | Required inputs |
|---|---|---|
| `choose(prompt, choices, *, state)` | Original matching object (`T`) | 1-255 objects with unique `key` and explicit `description` |
| `decide(prompt, *, state, threshold=0.5)` | `bool` | Finite threshold from 0 to 1 |
| `score(prompt, criteria, *, state)` | `float` | Ordered rubric of 1-10 levels |

`state` is explicit on every call: a string, JSON object, or JSON array.
Nested values must be valid JSON, with string object keys and finite numbers.
Score levels may also be JSON objects/arrays.
Every choice needs a nonblank string `key` and `description`: the key identifies
the option, while its description tells the decision model when to select it.
These become System One `criteria: {key: description}`; `state` remains the
separate content being evaluated. Bare string options, absent/blank descriptions,
duplicate keys, empty choice lists, and missing score rubrics are errors.

`choose` returns the **original matching object**, not its key or a reconstructed
copy. `Choice` supports value equality, so compare with `== billing`; identity
(`selected is billing`) is preserved too. The generic API also accepts your
key/description attribute objects (for example dataclasses) and dictionaries:

```python
billing_option = {"key": "billing", "description": "Invoices, charges, and refunds"}
support_option = {"key": "support", "description": "Product troubleshooting"}
# With a configured client d:
selected = d.choose("Route this message", [billing_option, support_option], state=message)
if selected == billing_option:
    print("Send to billing")
```

If the selected object's key or description changes during the request,
`choose` and `choose_result` raise `ValueError` rather than return a mismatched object.

`decide` returns `probability >= threshold`: at the default threshold an exact
0.5 is **True**, not an abstention. Choose a policy appropriate to your risk.
Use `decide_result` if you need to handle uncertainty explicitly.

Scores retain the API's scale: level positions are `0, 1, ...`, and the returned
expected score may be fractional. A three-level rubric returns a value in
`[0, 2]`, not a normalized percentage. There is no implicit default rubric.
The response legend must match the requested JSON rubric: booleans differ from
numbers, array order matters, and object key order does not.

Python reserves `if` and `is`, so use `decide(...)`, `==`, `is True`, and normal
numeric comparisons instead of `.if(...)` or `.is(...)`.

### Metadata without another request

Use the corresponding `*_result` method **instead of** the native-value method:

```python
with Decider("https://api.typesafe.ai", "jev-latest", api_key="your-api-key") as d:
    result = d.choose_result(
        "What is the tone?",
        [
            Choice(key="angry", description="Hostile"),
            Choice(key="calm", description="Polite or neutral"),
        ],
        state="Please help with my subscription.",
    )
    print(result.choice, result.answer.confidence)
    print(result.answer.probabilities)
    print(result.model, result.usage.input_tokens, result.usage.output_tokens)

    probability = d.decide_result("Is this billing?", state=message).answer.noul
    rating = d.score_result("Urgency?", ["Can wait", "Urgent"], state=message)
    print(probability, rating.answer.score, rating.answer.legend)
```

Choice results are `ChoiceResult[T]`: `.choice` is the original selected
object, while `.answer.choice` is the raw System One key. `.answer` retains
the provider's confidence/probabilities; `.model` and `.usage` retain metadata.
The selected choice must have a highest probability; ties are accepted.
Noul/score results remain `Evaluation[NoulAnswer]` and `Evaluation[ScoreAnswer]`.
Noul exposes the raw probability as `.answer.noul`.
Choice and score retain confidence/probabilities; score also retains its legend.
The response's actual model name may differ from the requested alias.
Unknown future response fields are ignored; known fields are strictly validated.

## HTTP behavior and errors

`url` is the **server base URL**, not the full operation URL. The client appends
`/v1/systemone` for TypeSafe or `/providers/microsoft/v1/systemone` for Foundry,
preserving any gateway base path. HTTPS is required for both providers.
Embedded credentials, URL query strings, and fragments are rejected.
For the API-key constructor, authentication uses `Authorization: Bearer <api_key>`.
API keys must contain only printable non-space ASCII characters.
`timeout=30.0` configures HTTPX's finite per-operation network timeout in seconds;
this is not a total wall-clock deadline.

No automatic retries or redirects: failures must not silently duplicate a paid
decision or forward a bearer token elsewhere. Errors never become default
choices, scores, or booleans:

```python
from native_dlm import (
    APIError,
    AuthenticationError,
    DecisionError,
    InvalidResponseError,
    TransportError,
)

try:
    with Decider("https://api.typesafe.ai", "jev-latest", api_key="your-api-key") as d:
        approved = d.decide("Approve?", state="Example request")
except APIError as error:
    print(error.status_code)  # includes redirects, 4xx, and 5xx
except (AuthenticationError, TransportError, InvalidResponseError):
    raise  # caller chooses the recovery policy
except DecisionError:
    raise
```

Invalid caller inputs raise `ValueError` (including Pydantic's `ValidationError`);
request validation errors from `Decider` omit rejected values and exception chains.
Use after close raises `RuntimeError`. `InvalidResponseError` covers missing or
wrong answer types, metadata, invalid ranges, mismatched choices/rubrics, or a
selected choice that does not have a highest probability.
Error messages omit provider response bodies and transport details. The library
does not configure logging or emit prompts, state, keys, or tokens. Configure your own
HTTP logging carefully.

No async, batching, image/box support, or model discovery is included.

## Development

Run in `python/`, or use the root commands in [AGENTS.md](../AGENTS.md).
The development interpreter is Python 3.15; CI also tests 3.13 and 3.14.
The package minimum remains Python 3.13.

```powershell
uv run --extra azure pytest
uv run --extra azure ruff check .
uv run --extra azure ruff format --check .
uv run --extra azure pyright
uv build
```

Tests use HTTPX's in-process transport. They require
no API key and make no paid inference calls. They verify the documented wire
contract, not the quality of a live model's decisions.
`pytest` prints SDK coverage, writes `coverage.xml`, and fails below 80% coverage.
CI retains a separate XML artifact for each supported Python version.
The library does not pin a package index; configure an approved mirror locally
if needed. Its developer-local `uv.lock` is ignored rather than committing
machine-specific index URLs.