# .NET SDK

Use .NET 10 to make inline decisions with the System One API. This package is
not published yet. Build it locally with `dotnet pack dotnet\src\NativeDlm`.
Run the example with `dotnet run --project dotnet\examples\NativeDlm.Example`
after setting `TYPESAFE_API_KEY`. It makes three billable requests.

```csharp
using NativeDlm;

using Decider decider = new(
    "https://api.typesafe.ai",
    "jev-latest",
    apiKey: Environment.GetEnvironmentVariable("TYPESAFE_API_KEY"));

Choice[] choices =
[
    new("billing", "Payments and refunds"),
    new("support", "Product troubleshooting")
];
Choice selected = await decider.ChooseAsync("Route this request", choices,
    new { message = "I was charged twice" });
bool urgent = await decider.DecideAsync("Is this urgent?", "Service unavailable");
double score = await decider.ScoreAsync("Rate urgency", ["Can wait", "Soon", "Now"],
    "Service unavailable");
Console.WriteLine($"{selected.Key}: urgent={urgent}, score={score}");
```

Each call sends one potentially billable request. Set `TYPESAFE_API_KEY` before
running the example. Pass a non-null API key or a Foundry token callback, but
not both. The client requires an HTTPS base URL and appends the operation path.
Dispose the client when finished.

Each choice implements `IChoice` with a nonblank key and description. Keys must
be unique; pass 1–255 choices. The selected object is the same instance supplied
by the caller. The client rejects a selected choice if its key or description
changes while the request is in flight.

Pass explicit state on each call: a string, JSON object, or JSON array. Use
`DecideResultAsync`, `ChooseResultAsync`, and `ScoreResultAsync` to retain the
provider answer, actual model, and token usage. A boolean is true when the
probability is greater than or equal to the threshold, which defaults to 0.5.
A score is a potentially fractional value on the zero-based scale defined by
the 1–10 ordered rubric levels.

## Microsoft Foundry

Install `Azure.Identity` in the consuming application and pass a callback that
uses your Azure credential. API-key callers need no Azure packages.

```csharp
using Azure.Core;
using Azure.Identity;
using NativeDlm;

DefaultAzureCredential credential = new();
using Decider decider = new(
    Environment.GetEnvironmentVariable("AZURE_FOUNDRY_ENDPOINT")!,
    Environment.GetEnvironmentVariable("AZURE_DECISION_DEPLOYMENT")!,
    credential: async (scope, cancellationToken) =>
        (await credential.GetTokenAsync(new TokenRequestContext([scope]), cancellationToken)).Token);
Evaluation<NoulAnswer> result = await decider.DecideResultAsync(
    "Is this relevant?", "A support request");
Console.WriteLine(result.Answer.Noul);
```

To run the [managed identity example](examples/NativeDlm.FoundryExample/Program.cs),
use an Azure host whose identity has access to the deployment. Set
`AZURE_FOUNDRY_ENDPOINT` to the resource endpoint and `AZURE_DECISION_DEPLOYMENT`
to the deployment name. Leave `AZURE_CLIENT_ID` unset for a system-assigned
identity or set it to the client ID of a user-assigned identity.

```powershell
dotnet run --project dotnet\examples\NativeDlm.FoundryExample
```

The credential requests
`https://cognitiveservices.azure.com/.default`. The client does not own the
credential. Azure Identity handles token caching and renewal.

The HTTP timeout defaults to 30 seconds and starts after credential acquisition.
The client does not follow redirects or retry. A caller-supplied transport is
responsible for maintaining those guarantees. Failures use `ApiException`,
`AuthenticationException`, `TransportException`, or `InvalidResponseException`;
invalid inputs use argument exceptions. Error messages omit provider bodies,
tokens, and request state.

## Development

Run from `dotnet` so `global.json` selects the .NET 10 SDK:

```powershell
Set-Location dotnet
dotnet test NativeDlm.slnx -p:CollectCoverage=true -p:CoverletOutputFormat=cobertura -p:Threshold=80 -p:ThresholdType=line
dotnet pack src\NativeDlm\NativeDlm.csproj -c Release
```

Tests use in-memory transports and do not call a live model.

The NuGet destination is GitHub Packages, not nuget.org. The synchronized
workflow builds, tests, and packs all three SDKs at one version before any
package publishes. Publishing remains hard-disabled; see the
[NuGet publishing guide](../docs/context/operations/dotnet-publishing.md).
