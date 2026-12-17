namespace NativeDlm;

using System.Text.Json;

/// <summary>Obtains an access token for the Foundry scope supplied by the client.</summary>
/// <param name="scope">The Azure scope for the decision service.</param>
/// <param name="cancellationToken">Cancels token acquisition.</param>
/// <returns>The bearer token, without a scheme prefix.</returns>
public delegate ValueTask<string> DecisionTokenProvider(string scope, CancellationToken cancellationToken);

/// <summary>Provides the label and context to send for a choice.</summary>
public interface IChoice
{
    /// <summary>Gets the unique label within a choice list.</summary>
    string Key { get; }
    /// <summary>Gets the description the service uses to evaluate this choice.</summary>
    string Description { get; }
}

/// <summary>A choice with value equality over its key and description.</summary>
public sealed record Choice(string Key, string Description) : IChoice;
/// <summary>Token counts reported by the provider.</summary>
public sealed record Usage(long InputTokens, long OutputTokens);
/// <summary>The provider's raw yes probability.</summary>
public sealed record NoulAnswer(double Noul)
{
    /// <summary>Gets the wire answer type.</summary>
    public string Type => "noul";
}
/// <summary>The selected wire key, confidence, and choice probabilities.</summary>
public sealed record ChoiceAnswer(string Choice, double Confidence, IReadOnlyDictionary<string, double> Probabilities)
{
    /// <summary>Gets the wire answer type.</summary>
    public string Type => "choice";
}
/// <summary>The expected score, confidence, and probability for each rubric level.</summary>
public sealed record ScoreAnswer(double Score, double Confidence, IReadOnlyDictionary<string, JsonElement> Legend, IReadOnlyDictionary<string, double> Probabilities)
{
    /// <summary>Gets the wire answer type.</summary>
    public string Type => "score";
}
/// <summary>A typed answer and the model and token counts reported by the provider.</summary>
public sealed record Evaluation<T>(T Answer, string Model, Usage Usage);
/// <summary>The original choice alongside its wire answer and response metadata.</summary>
public sealed record ChoiceResult<T>(T Choice, ChoiceAnswer Answer, string Model, Usage Usage);

/// <summary>Base exception for System One operation failures.</summary>
public class DecisionException(string message) : Exception(message);
/// <summary>Foundry credentials could not supply a valid bearer token.</summary>
public sealed class AuthenticationException(string message) : DecisionException(message);
/// <summary>The HTTP request or response stream failed or timed out.</summary>
public sealed class TransportException(string message) : DecisionException(message);
/// <summary>The response failed to match the System One contract.</summary>
public sealed class InvalidResponseException() : DecisionException("System One returned an invalid response");
/// <summary>The service returned a non-success HTTP status.</summary>
public sealed class ApiException(int statusCode) : DecisionException($"System One returned HTTP {statusCode}")
{
    /// <summary>Gets the HTTP status code without exposing the response body.</summary>
    public int StatusCode { get; } = statusCode;
}
