# TypeScript SDK

Make typed decisions using the System One API. Every call supplies the state to
evaluate. Calls return promises.

The package is not published yet. After publication, add this line to your
application's `.npmrc`:

```text
@brandonh-msft:registry=https://npm.pkg.github.com
```

Authenticate to GitHub Packages with a personal access token (classic) with
`read:packages`, then run `pnpm add @brandonh-msft/native-dlm`. Keep the token
out of your project files. To try a local checkout, run `pnpm install --frozen-lockfile`
and `pnpm build` in the checkout's `typescript` directory first. Then run
`pnpm add D:\path\to\native-dlm-sdks\typescript` from your application.

```typescript
import { Decider } from "@brandonh-msft/native-dlm";

const client = new Decider("https://api.typesafe.ai", "jev-latest", {
  apiKey: process.env.TYPESAFE_API_KEY!,
});

const options = [
  { key: "billing", description: "Payments and charges" },
  { key: "technical", description: "Software errors" },
];
const selected = await client.choose("Route this request", options, {
  state: { message: "I was charged twice" },
});
const isUrgent = await client.decide("Is this urgent?", {
  state: "Service unavailable",
});
const score = await client.score("Rate urgency", ["Can wait", "Soon", "Now"], {
  state: "Service unavailable",
});
client.close();
```

`choose` returns the original option. Each option needs a nonblank `key` and
`description`, and keys must be unique. Pass 1–255 options.

`decide` returns true when the service probability is at least `threshold`
(default 0.5). `score` returns a potentially fractional value on the zero-based
scale defined by the ordered rubric; provide 1–10 levels.

Use `chooseResult`, `decideResult`, or `scoreResult` to retain the raw answer,
actual model, and token usage. The service may return a model name different
from the requested alias. Decoded token counts must be nonnegative safe
integers. JSON notation such as `1.0` and `1e0` is accepted as `1`; JavaScript's
JSON parser does not retain the original notation and may round numbers before
validation.

## Microsoft Foundry

Supply an Azure token credential instead of `apiKey`. Install
`@azure/identity` 4.14.1 or later in your application, use Node 22 or later,
and use an HTTPS Foundry endpoint. API-key use also requires Node 22 or later
and does not require Azure. The SDK gets a current token for each call through
Azure's caching provider, using the
`https://cognitiveservices.azure.com/.default` scope. It does not close the
credential or retry decisions.

```shell
pnpm add @azure/identity
```

```typescript
import { DefaultAzureCredential } from "@azure/identity";
import { Decider } from "@brandonh-msft/native-dlm";

const credential = new DefaultAzureCredential();
const client = new Decider(
  "https://example.openai.azure.com",
  "deployment-name",
  {
    credential,
  },
);
const result = await client.decideResult("Is this relevant?", {
  state: "A support request",
});
client.close();
```

Both providers require HTTPS. The client uses a 30-second timeout by default;
`timeout` sets the HTTP request timeout in milliseconds, not a whole-call deadline.
Credential acquisition follows the credential provider's own timeout behavior;
configure its networking separately. The SDK does not close caller-owned
credentials. It does not follow redirects.
Failures use `APIError`,
`AuthenticationError`, `TransportError`, or `InvalidResponseError`; invalid
inputs throw `TypeError`. Provider bodies, tokens, and state are not included
in error messages.

## Development

Use pnpm. Run `pnpm install`, `pnpm lint`, `pnpm format`, `pnpm typecheck`,
`pnpm coverage`, and `pnpm build` from this directory. Tests do not make paid
model calls.
