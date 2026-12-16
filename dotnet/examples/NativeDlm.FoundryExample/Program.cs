using Azure.Core;
using Azure.Identity;
using NativeDlm;

string endpoint = RequiredEnvironmentVariable("AZURE_FOUNDRY_ENDPOINT");
string deployment = RequiredEnvironmentVariable("AZURE_DECISION_DEPLOYMENT");
string? clientId = Environment.GetEnvironmentVariable("AZURE_CLIENT_ID");
ManagedIdentityId identity = string.IsNullOrEmpty(clientId)
    ? ManagedIdentityId.SystemAssigned
    : ManagedIdentityId.FromUserAssignedClientId(clientId);

ManagedIdentityCredential credential = new(identity);
using Decider decider = new(endpoint, deployment, credential: async (scope, cancellationToken) =>
    (await credential.GetTokenAsync(new TokenRequestContext([scope]), cancellationToken)).Token);

Evaluation<NoulAnswer> result = await decider.DecideResultAsync(
    "Is this relevant?", "A support request");
Console.WriteLine($"{result.Model}: {result.Answer.Noul}");

static string RequiredEnvironmentVariable(string name) =>
    Environment.GetEnvironmentVariable(name)
    ?? throw new InvalidOperationException($"Set {name} before running this example.");
