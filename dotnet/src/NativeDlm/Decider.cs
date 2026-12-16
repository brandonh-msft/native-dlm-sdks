namespace NativeDlm;

using System.Net.Http.Headers;
using System.Globalization;
using System.Text;
using System.Text.Json;

/// <summary>Evaluates choices, yes/no questions, and scores with System One.</summary>
public sealed class Decider : IDisposable
{
    private const string Scope = "https://cognitiveservices.azure.com/.default";
    private readonly Uri _endpoint;
    private readonly string _model;
    private readonly string? _apiKey;
    private readonly DecisionTokenProvider? _credential;
    private readonly HttpClient _client;
    private readonly TimeSpan _timeout;
    private bool _disposed;

    /// <summary>Connects to TypeSafe with an API key or Foundry with a token provider.</summary>
    /// <param name="url">HTTPS service base URL, optionally including a gateway path.</param>
    /// <param name="model">TypeSafe model alias or Foundry deployment name.</param>
    /// <param name="apiKey">TypeSafe bearer key. Supply either this or <paramref name="credential"/>.</param>
    /// <param name="credential">Foundry token provider. The caller owns its credential.</param>
    /// <param name="timeout">HTTP timeout, excluding credential acquisition. Defaults to 30 seconds.</param>
    /// <param name="transport">Optional caller-owned handler. It must not redirect or replay requests.</param>
    public Decider(string url, string model, string? apiKey = null, DecisionTokenProvider? credential = null,
        TimeSpan? timeout = null, HttpMessageHandler? transport = null)
    {
        if (!Uri.TryCreate(url, UriKind.Absolute, out Uri? uri) || uri.Scheme != Uri.UriSchemeHttps ||
            string.IsNullOrEmpty(uri.Host) || !string.IsNullOrEmpty(uri.UserInfo) ||
            !string.IsNullOrEmpty(uri.Query) || !string.IsNullOrEmpty(uri.Fragment))
        {
            throw new ArgumentException("url must be an HTTPS base URL without credentials, query, or fragment", nameof(url));
        }
        if ((apiKey is null) == (credential is null))
        {
            throw new ArgumentException("Provide exactly one API key or credential.");
        }
        if (apiKey is not null && !IsBearer(apiKey))
        {
            throw new ArgumentException("Invalid API key.", nameof(apiKey));
        }
        ArgumentException.ThrowIfNullOrWhiteSpace(model);
        double milliseconds = (timeout ?? TimeSpan.FromSeconds(30)).TotalMilliseconds;
        if (milliseconds <= 0 || milliseconds > int.MaxValue)
        {
            throw new ArgumentOutOfRangeException(nameof(timeout));
        }
        _timeout = TimeSpan.FromMilliseconds(Math.Ceiling(milliseconds));
        _endpoint = new Uri(uri.AbsoluteUri.TrimEnd('/') + (credential is null
            ? "/v1/systemone" : "/providers/microsoft/v1/systemone"));
        _model = model;
        _apiKey = apiKey;
        _credential = credential;
        _client = new HttpClient(transport ?? new SocketsHttpHandler
        {
            AllowAutoRedirect = false,
            UseCookies = false
        }, transport is null)
        {
            Timeout = Timeout.InfiniteTimeSpan
        };
    }

    /// <summary>Returns the original selected choice.</summary>
    public async Task<T> ChooseAsync<T>(string prompt, IReadOnlyList<T> choices, object state,
        CancellationToken cancellationToken = default) where T : IChoice =>
        (await ChooseResultAsync(prompt, choices, state, cancellationToken).ConfigureAwait(false)).Choice;

    /// <summary>Returns the original selected choice, wire answer, and response metadata.</summary>
    public async Task<ChoiceResult<T>> ChooseResultAsync<T>(string prompt, IReadOnlyList<T> choices, object state,
        CancellationToken cancellationToken = default) where T : IChoice
    {
        ArgumentNullException.ThrowIfNull(choices);
        if (choices.Count is < 1 or > 255)
        {
            throw new ArgumentException("Invalid choice criteria.", nameof(choices));
        }
        Dictionary<string, T> options = new(StringComparer.Ordinal);
        Dictionary<string, string> criteria = new(StringComparer.Ordinal);
        foreach (T choice in choices)
        {
            string? optionKey = choice?.Key;
            string? description = choice?.Description;
            if (choice is null || string.IsNullOrWhiteSpace(optionKey) ||
                string.IsNullOrWhiteSpace(description) || !options.TryAdd(optionKey, choice))
            {
                throw new ArgumentException("Invalid choice key or description.", nameof(choices));
            }
            criteria.Add(optionKey, description);
        }
        Evaluation<JsonElement> result = await EvaluateAsync(prompt, state, "choice", criteria, cancellationToken).ConfigureAwait(false);
        JsonElement answer = result.Answer;
        RequireType(answer, "choice");
        string key = StringProperty(answer, "choice");
        double confidence = ProbabilityProperty(answer, "confidence");
        Dictionary<string, double> probabilities = ReadProbabilities(answer, criteria.Keys);
        if (!options.TryGetValue(key, out T? selected) || probabilities[key] < probabilities.Values.Max())
        {
            throw new InvalidResponseException();
        }
        if (selected.Key != key || selected.Description != criteria[key])
        {
            throw new ArgumentException("Selected choice changed during the request.", nameof(choices));
        }
        return new ChoiceResult<T>(selected, new ChoiceAnswer(key, confidence, probabilities), result.Model, result.Usage);
    }

    /// <summary>Returns whether the yes probability meets the inclusive threshold.</summary>
    public async Task<bool> DecideAsync(string prompt, object state, double threshold = 0.5,
        CancellationToken cancellationToken = default)
    {
        if (!IsProbability(threshold))
        {
            throw new ArgumentOutOfRangeException(nameof(threshold));
        }
        return (await DecideResultAsync(prompt, state, cancellationToken).ConfigureAwait(false)).Answer.Noul >= threshold;
    }

    /// <summary>Returns the raw yes probability and response metadata.</summary>
    public async Task<Evaluation<NoulAnswer>> DecideResultAsync(string prompt, object state,
        CancellationToken cancellationToken = default)
    {
        Evaluation<JsonElement> result = await EvaluateAsync(prompt, state, "noul", null, cancellationToken).ConfigureAwait(false);
        RequireType(result.Answer, "noul");
        return new Evaluation<NoulAnswer>(new NoulAnswer(ProbabilityProperty(result.Answer, "noul")), result.Model, result.Usage);
    }

    /// <summary>Returns the expected score on the zero-based rubric scale.</summary>
    public async Task<double> ScoreAsync(string prompt, IReadOnlyList<object> criteria, object state,
        CancellationToken cancellationToken = default) =>
        (await ScoreResultAsync(prompt, criteria, state, cancellationToken).ConfigureAwait(false)).Answer.Score;

    /// <summary>Returns the expected score, rubric, and response metadata.</summary>
    public async Task<Evaluation<ScoreAnswer>> ScoreResultAsync(string prompt, IReadOnlyList<object> criteria, object state,
        CancellationToken cancellationToken = default)
    {
        ArgumentNullException.ThrowIfNull(criteria);
        if (criteria.Count is < 1 or > 10)
        {
            throw new ArgumentException("Invalid score criteria.", nameof(criteria));
        }
        JsonElement[] levels = criteria.Select(level => Snapshot(level, "criteria")).ToArray();
        Evaluation<JsonElement> result = await EvaluateAsync(prompt, state, "score", levels, cancellationToken).ConfigureAwait(false);
        JsonElement answer = result.Answer;
        RequireType(answer, "score");
        double score = NumberProperty(answer, "score");
        double confidence = ProbabilityProperty(answer, "confidence");
        string[] keys = Enumerable.Range(0, levels.Length).Select(i => i.ToString(CultureInfo.InvariantCulture)).ToArray();
        Dictionary<string, double> probabilities = ReadProbabilities(answer, keys);
        JsonElement legendElement = Property(answer, "legend", JsonValueKind.Object);
        Dictionary<string, JsonElement> legend = new(StringComparer.Ordinal);
        foreach (JsonProperty property in legendElement.EnumerateObject())
        {
            if (!legend.TryAdd(property.Name, property.Value.Clone()))
            {
                throw new InvalidResponseException();
            }
        }
        if (score < 0 || score > levels.Length - 1 || legend.Count != levels.Length ||
            keys.Where((key, index) => !legend.TryGetValue(key, out JsonElement value) || !JsonElement.DeepEquals(value, levels[index])).Any())
        {
            throw new InvalidResponseException();
        }
        return new Evaluation<ScoreAnswer>(new ScoreAnswer(score, confidence, legend, probabilities), result.Model, result.Usage);
    }

    /// <summary>Closes the HTTP client without disposing the caller's handler or credential.</summary>
    public void Dispose()
    {
        _disposed = true;
        _client.Dispose();
    }

    private async Task<Evaluation<JsonElement>> EvaluateAsync(string prompt, object state, string type, object? criteria,
        CancellationToken cancellationToken)
    {
        ArgumentNullException.ThrowIfNull(prompt);
        JsonElement snapshot = Snapshot(state, "state");
        ObjectDisposedException.ThrowIf(_disposed, this);
        Dictionary<string, object> question = new() { ["type"] = type, ["instructions"] = prompt };
        if (criteria is not null)
        {
            question["criteria"] = criteria;
        }
        string body = JsonSerializer.Serialize(new
        {
            model = _model,
            state = snapshot,
            questions = new Dictionary<string, object> { ["decision"] = question }
        });
        string token = _apiKey ?? await GetTokenAsync(cancellationToken).ConfigureAwait(false);
        using HttpRequestMessage request = new(HttpMethod.Post, _endpoint);
        request.Headers.Authorization = new AuthenticationHeaderValue("Bearer", token);
        request.Content = new StringContent(body, Encoding.UTF8, "application/json");
        using CancellationTokenSource deadline = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken);
        deadline.CancelAfter(_timeout);
        try
        {
            using HttpResponseMessage response = await _client.SendAsync(request, HttpCompletionOption.ResponseHeadersRead, deadline.Token).ConfigureAwait(false);
            if (!response.IsSuccessStatusCode)
            {
                throw new ApiException((int)response.StatusCode);
            }
            using Stream content = await response.Content.ReadAsStreamAsync(deadline.Token).ConfigureAwait(false);
            using JsonDocument document = await JsonDocument.ParseAsync(content, cancellationToken: deadline.Token).ConfigureAwait(false);
            JsonElement root = document.RootElement;
            string model = StringProperty(root, "model");
            JsonElement answers = Property(root, "answers", JsonValueKind.Object);
            if (answers.EnumerateObject().Count() != 1)
            {
                throw new InvalidResponseException();
            }
            JsonElement decision = Property(answers, "decision", JsonValueKind.Object);
            JsonElement usage = Property(root, "usage", JsonValueKind.Object);
            return new Evaluation<JsonElement>(decision.Clone(), model,
                new Usage(TokenCount(usage, "input_tokens"), TokenCount(usage, "output_tokens")));
        }
        catch (JsonException)
        {
            throw new InvalidResponseException();
        }
        catch (Exception exception) when (exception is HttpRequestException or IOException ||
            exception is OperationCanceledException && !cancellationToken.IsCancellationRequested)
        {
            throw new TransportException("System One request could not complete");
        }
    }

    private async Task<string> GetTokenAsync(CancellationToken cancellationToken)
    {
        string? token;
        try
        {
            token = await _credential!(Scope, cancellationToken).ConfigureAwait(false);
        }
        catch (OperationCanceledException) when (cancellationToken.IsCancellationRequested)
        {
            throw;
        }
        catch (Exception exception) when (exception is not OutOfMemoryException and not StackOverflowException)
        {
            throw new AuthenticationException("Azure credential could not acquire a token");
        }
        if (token is null || !IsBearer(token))
        {
            throw new AuthenticationException("Credential returned an invalid bearer token");
        }
        return token;
    }

    private static bool IsBearer(string? value) =>
        !string.IsNullOrEmpty(value) && value.All(character => character is >= '!' and <= '~');

    private static JsonElement Snapshot(object? value, string field)
    {
        try
        {
            JsonElement result = JsonSerializer.SerializeToElement(value);
            if (result.ValueKind is (JsonValueKind.String or JsonValueKind.Object or JsonValueKind.Array) &&
                HasFiniteNumbers(result))
            {
                return result;
            }
        }
        catch (Exception exception) when (exception is not OutOfMemoryException and not StackOverflowException)
        {
            throw new ArgumentException($"Invalid {field}.");
        }
        throw new ArgumentException($"Invalid {field}.");
    }

    private static bool HasFiniteNumbers(JsonElement value) => value.ValueKind switch
    {
        JsonValueKind.Number => value.TryGetDouble(out double number) && double.IsFinite(number),
        JsonValueKind.Object => value.EnumerateObject().All(property => HasFiniteNumbers(property.Value)),
        JsonValueKind.Array => value.EnumerateArray().All(HasFiniteNumbers),
        _ => true
    };

    private static JsonElement Property(JsonElement value, string name, JsonValueKind kind)
    {
        if (value.ValueKind != JsonValueKind.Object || !value.TryGetProperty(name, out JsonElement result) ||
            result.ValueKind != kind)
        {
            throw new InvalidResponseException();
        }
        return result;
    }

    private static string StringProperty(JsonElement value, string name) =>
        Property(value, name, JsonValueKind.String).GetString()!;

    private static double NumberProperty(JsonElement value, string name)
    {
        JsonElement number = Property(value, name, JsonValueKind.Number);
        if (!number.TryGetDouble(out double result) || !double.IsFinite(result))
        {
            throw new InvalidResponseException();
        }
        return result;
    }

    private static bool IsProbability(double value) => double.IsFinite(value) && value is >= 0 and <= 1;

    private static double ProbabilityProperty(JsonElement value, string name)
    {
        double number = NumberProperty(value, name);
        return IsProbability(number) ? number : throw new InvalidResponseException();
    }

    private static long TokenCount(JsonElement value, string name)
    {
        JsonElement number = Property(value, name, JsonValueKind.Number);
        if (!number.TryGetInt64(out long result) || result is < 0 or > 9007199254740991L)
        {
            throw new InvalidResponseException();
        }
        return result;
    }

    private static void RequireType(JsonElement value, string expected)
    {
        if (StringProperty(value, "type") != expected)
        {
            throw new InvalidResponseException();
        }
    }

    private static Dictionary<string, double> ReadProbabilities(JsonElement answer, IEnumerable<string> expected)
    {
        JsonElement source = Property(answer, "probabilities", JsonValueKind.Object);
        Dictionary<string, double> result = new(StringComparer.Ordinal);
        foreach (JsonProperty property in source.EnumerateObject())
        {
            if (property.Value.ValueKind != JsonValueKind.Number || !property.Value.TryGetDouble(out double value) ||
                !IsProbability(value) || !result.TryAdd(property.Name, value))
            {
                throw new InvalidResponseException();
            }
        }
        if (!result.Keys.ToHashSet(StringComparer.Ordinal).SetEquals(expected))
        {
            throw new InvalidResponseException();
        }
        return result;
    }
}
