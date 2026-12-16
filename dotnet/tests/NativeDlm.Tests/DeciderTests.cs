namespace NativeDlm.Tests;

using System.Net;
using System.Text;
using System.Text.Json;

public sealed class DeciderTests
{
    private const string Noul = """{"type":"noul","noul":0.5}""";
    private const string ChoiceAnswer = """{"type":"choice","choice":"b","confidence":0.8,"probabilities":{"a":0.2,"b":0.8}}""";
    private const string ScoreAnswer = """{"type":"score","score":1.7,"confidence":0.9,"legend":{"0":"low","1":"mid","2":"high"},"probabilities":{"0":0.1,"1":0.2,"2":0.7}}""";

    [Fact]
    public async Task ChoiceSendsCriteriaAndReturnsOriginalObject()
    {
        TestHandler handler = new(async request =>
        {
            Assert.Equal("https://example.test/gateway/v1/systemone", request.RequestUri!.AbsoluteUri);
            Assert.Equal("Bearer key", request.Headers.Authorization!.ToString());
            using JsonDocument body = JsonDocument.Parse(await request.Content!.ReadAsStringAsync());
            Assert.Equal("model", body.RootElement.GetProperty("model").GetString());
            Assert.Equal("help", body.RootElement.GetProperty("state").GetProperty("text").GetString());
            JsonElement question = body.RootElement.GetProperty("questions").GetProperty("decision");
            Assert.Equal("Route?", question.GetProperty("instructions").GetString());
            Assert.Equal("First", question.GetProperty("criteria").GetProperty("a").GetString());
            return Response(ChoiceAnswer);
        });
        using Decider client = new("https://example.test/gateway/", "model", apiKey: "key", transport: handler);
        Choice[] choices = [new("a", "First"), new("b", "Second")];
        ChoiceResult<Choice> result = await client.ChooseResultAsync("Route?", choices, new { text = "help" }, TestContext.Current.CancellationToken);
        Assert.Same(choices[1], result.Choice);
        Assert.Equal("b", result.Answer.Choice);
        Assert.Equal("actual", result.Model);
        Assert.Equal(10, result.Usage.InputTokens);
        Assert.Same(choices[1], await client.ChooseAsync("Route?", choices, new { text = "help" }, TestContext.Current.CancellationToken));
    }

    [Fact]
    public async Task NoulAndScoreExposeNativeValuesAndMetadata()
    {
        using Decider noul = Client(_ => Response(Noul));
        Assert.True(await noul.DecideAsync("?", "", cancellationToken: TestContext.Current.CancellationToken));
        Assert.False(await noul.DecideAsync("?", "", 0.6, TestContext.Current.CancellationToken));
        Assert.Equal(0.5, (await noul.DecideResultAsync("?", Array.Empty<object>(), TestContext.Current.CancellationToken)).Answer.Noul);
        using Decider score = Client(_ => Response(ScoreAnswer));
        object[] levels = ["low", "mid", "high"];
        Assert.Equal(1.7, await score.ScoreAsync("?", levels, "text", TestContext.Current.CancellationToken));
        Evaluation<ScoreAnswer> result = await score.ScoreResultAsync("?", levels, "text", TestContext.Current.CancellationToken);
        Assert.Equal("high", result.Answer.Legend["2"].GetString());
        Assert.Equal(0.7, result.Answer.Probabilities["2"]);
        await Assert.ThrowsAsync<InvalidResponseException>(() => score.ScoreAsync("?", ["wrong", "mid", "high"], "", TestContext.Current.CancellationToken));
    }

    [Fact]
    public async Task FoundryUsesCredentialScopeAndNeverOwnsCredential()
    {
        FakeCredential credential = new();
        int requests = 0;
        TestHandler handler = new(request =>
        {
            requests++;
            Assert.Equal("https://example.test/gateway%2Ftenant/providers/microsoft/v1/systemone", request.RequestUri!.AbsoluteUri);
            Assert.Equal($"Bearer token-{requests}", request.Headers.Authorization!.ToString());
            return Task.FromResult(Response(Noul));
        });
        using (Decider client = new("https://example.test/gateway%2Ftenant/", "deployment", credential: credential.GetTokenAsync, transport: handler))
        {
            Assert.True(await client.DecideAsync("?", "", cancellationToken: TestContext.Current.CancellationToken));
            Assert.True(await client.DecideAsync("?", "", cancellationToken: TestContext.Current.CancellationToken));
        }
        Assert.Equal(2, requests);
        Assert.Equal(2, credential.Calls);
        Assert.Equal("https://cognitiveservices.azure.com/.default", credential.Scope);
    }

    [Theory]
    [InlineData("")]
    [InlineData("bad token")]
    [InlineData("bad\r\ntoken")]
    [InlineData("é")]
    public async Task RejectsInvalidTokens(string token)
    {
        FakeCredential credential = new() { Token = token };
        using Decider client = new("https://example.test", "model", credential: credential.GetTokenAsync, transport: new TestHandler(_ => Task.FromResult(Response(Noul))));
        await Assert.ThrowsAsync<AuthenticationException>(() => client.DecideAsync("?", "", cancellationToken: TestContext.Current.CancellationToken));
    }

    [Fact]
    public async Task CredentialFailureIsSanitized()
    {
        using Decider client = new("https://example.test", "model", credential: new FakeCredential { Fail = true }.GetTokenAsync);
        AuthenticationException error = await Assert.ThrowsAsync<AuthenticationException>(() => client.DecideAsync("?", "", cancellationToken: TestContext.Current.CancellationToken));
        Assert.DoesNotContain("private", error.ToString());
    }

    [Theory]
    [InlineData("http://example.test")]
    [InlineData("https://user:password@example.test")]
    [InlineData("https://example.test?secret=x")]
    [InlineData("https://example.test#fragment")]
    [InlineData("invalid")]
    public void InvalidUrlsAreRejected(string url) =>
        Assert.Throws<ArgumentException>(() => new Decider(url, "model", apiKey: "key"));

    [Fact]
    public void InvalidConfigurationIsRejected()
    {
        Assert.Throws<ArgumentException>(() => new Decider("https://example.test", "model"));
        Assert.Throws<ArgumentException>(() => new Decider("https://example.test", "model", "key", new FakeCredential().GetTokenAsync));
        Assert.Throws<ArgumentException>(() => new Decider("https://example.test", "model", apiKey: "bad key"));
        Assert.Throws<ArgumentException>(() => new Decider("https://example.test", "", apiKey: "key"));
        Assert.Throws<ArgumentOutOfRangeException>(() => new Decider("https://example.test", "model", apiKey: "key", timeout: TimeSpan.Zero));
    }

    [Fact]
    public async Task InvalidInputFailsBeforeSending()
    {
        int requests = 0;
        using Decider client = Client(_ => { requests++; return Response(Noul); });
        await Assert.ThrowsAsync<ArgumentOutOfRangeException>(() => client.DecideAsync("?", "", double.NaN, TestContext.Current.CancellationToken));
        await Assert.ThrowsAsync<ArgumentException>(() => client.DecideAsync("?", 1, cancellationToken: TestContext.Current.CancellationToken));
        await Assert.ThrowsAsync<ArgumentException>(() => client.DecideAsync("?", new { value = double.NaN }, cancellationToken: TestContext.Current.CancellationToken));
        using JsonDocument nonfinite = JsonDocument.Parse("""{"value":[1e1000]}""");
        await Assert.ThrowsAsync<ArgumentException>(() => client.DecideAsync("?", nonfinite.RootElement, cancellationToken: TestContext.Current.CancellationToken));
        await Assert.ThrowsAsync<ArgumentException>(() => client.ChooseAsync("?", Array.Empty<Choice>(), "", TestContext.Current.CancellationToken));
        await Assert.ThrowsAsync<ArgumentException>(() => client.ChooseAsync("?", new[] { new Choice("a", "x"), new Choice("a", "y") }, "", TestContext.Current.CancellationToken));
        await Assert.ThrowsAsync<ArgumentException>(() => client.ChooseAsync("?", new[] { new Choice(" ", "x") }, "", TestContext.Current.CancellationToken));
        await Assert.ThrowsAsync<ArgumentException>(() => client.ScoreAsync("?", [], "", TestContext.Current.CancellationToken));
        await Assert.ThrowsAsync<ArgumentException>(() => client.ScoreAsync("?", [42], "", TestContext.Current.CancellationToken));
        Assert.Equal(0, requests);
    }

    [Fact]
    public async Task AcceptsMaximumChoiceCountButDoesNotSendAnOversizedList()
    {
        int calls = 0;
        using Decider client = Client(_ =>
        {
            calls++;
            return Response(JsonSerializer.Serialize(new
            {
                type = "choice",
                choice = "0",
                confidence = 1,
                probabilities = Enumerable.Range(0, 255).ToDictionary(i => $"{i}", i => i == 0 ? 1 : 0)
            }));
        });
        Choice[] choices = Enumerable.Range(0, 255).Select(i => new Choice($"{i}", "Description")).ToArray();
        Assert.Same(choices[0], await client.ChooseAsync("?", choices, "", TestContext.Current.CancellationToken));
        await Assert.ThrowsAsync<ArgumentException>(() => client.ChooseAsync("?", [.. choices, new Choice("extra", "Extra")], "", TestContext.Current.CancellationToken));
        Assert.Equal(1, calls);
    }

    [Theory]
    [InlineData(true)]
    [InlineData(false)]
    public async Task RejectsChoiceMutationDuringRequest(bool changeKey)
    {
        MutableChoice choice = new() { Key = "a", Description = "before" };
        using Decider client = Client(_ =>
        {
            if (changeKey) choice.Key = "changed";
            else choice.Description = "after";
            return Response("""{"type":"choice","choice":"a","confidence":1,"probabilities":{"a":1}}""");
        });
        await Assert.ThrowsAsync<ArgumentException>(() => client.ChooseAsync("?", new[] { choice }, "", TestContext.Current.CancellationToken));
    }

    [Fact]
    public async Task ScoreValidatesSnapshotWhenRubricChangesDuringRequest()
    {
        Dictionary<string, object> level = new() { ["label"] = "original" };
        using Decider client = Client(_ =>
        {
            level["label"] = "changed";
            return Response("""{"type":"score","score":0,"confidence":1,"legend":{"0":{"label":"original"}},"probabilities":{"0":1}}""");
        });
        Assert.Equal(0, await client.ScoreAsync("?", [level], "", TestContext.Current.CancellationToken));
    }

    [Fact]
    public async Task InputSerializationErrorsDoNotExposeState()
    {
        using Decider client = Client(_ => Response(Noul));
        ArgumentException error = await Assert.ThrowsAsync<ArgumentException>(() =>
            client.DecideAsync("?", new UnsafeState(), cancellationToken: TestContext.Current.CancellationToken));
        Assert.DoesNotContain("private", error.ToString());
    }

    [Fact]
    public async Task CancellationIsNotReportedAsTransportFailure()
    {
        using CancellationTokenSource cancellation = new();
        await cancellation.CancelAsync();
        using Decider client = new("https://example.test", "model", apiKey: "key",
            transport: new TestHandler((_, token) => Task.FromCanceled<HttpResponseMessage>(token)));
        await Assert.ThrowsAnyAsync<OperationCanceledException>(() => client.DecideAsync("?", "", cancellationToken: cancellation.Token));
    }

    [Theory]
    [InlineData("""{"type":"noul","noul":"0.5"}""")]
    [InlineData("""{"type":"noul","noul":2}""")]
    [InlineData("""{"type":"choice","noul":0.5}""")]
    [InlineData("""{"type":"noul"}""")]
    public async Task RejectsMalformedNoul(string answer)
    {
        using Decider client = Client(_ => Response(answer));
        await Assert.ThrowsAsync<InvalidResponseException>(() => client.DecideAsync("?", "", cancellationToken: TestContext.Current.CancellationToken));
    }

    [Theory]
    [InlineData("""{"type":"choice","choice":"a","confidence":0.5,"probabilities":{"a":0.1,"b":0.9}}""")]
    [InlineData("""{"type":"choice","choice":"x","confidence":0.5,"probabilities":{"a":0.1,"b":0.9}}""")]
    [InlineData("""{"type":"choice","choice":"a","confidence":0.5,"probabilities":{"a":1}}""")]
    [InlineData("""{"type":"choice","choice":"a","confidence":1.1,"probabilities":{"a":0.5,"b":0.5}}""")]
    public async Task RejectsMalformedChoice(string answer)
    {
        using Decider client = Client(_ => Response(answer));
        await Assert.ThrowsAsync<InvalidResponseException>(() => client.ChooseAsync("?", new[] { new Choice("a", "A"), new Choice("b", "B") }, "", TestContext.Current.CancellationToken));
    }

    [Theory]
    [InlineData("""{"type":"score","score":3,"confidence":1,"legend":{"0":"low","1":"mid","2":"high"},"probabilities":{"0":0.1,"1":0.2,"2":0.7}}""")]
    [InlineData("""{"type":"score","score":1,"confidence":1,"legend":{"0":"low"},"probabilities":{"0":0.1,"1":0.2,"2":0.7}}""")]
    [InlineData("""{"type":"score","score":1,"confidence":1,"legend":{"0":"low","1":"mid","2":"high"},"probabilities":{"0":0.1}}""")]
    public async Task RejectsMalformedScore(string answer)
    {
        using Decider client = Client(_ => Response(answer));
        await Assert.ThrowsAsync<InvalidResponseException>(() => client.ScoreAsync("?", ["low", "mid", "high"], "", TestContext.Current.CancellationToken));
    }

    [Theory]
    [InlineData("{")]
    [InlineData("{}")]
    [InlineData("""{"model":"x","answers":{"decision":{"type":"noul","noul":1}},"usage":{"input_tokens":true,"output_tokens":0}}""")]
    [InlineData("""{"model":"x","answers":{"decision":{},"other":{}},"usage":{"input_tokens":1,"output_tokens":0}}""")]
    public async Task RejectsMalformedEnvelopes(string body)
    {
        using Decider client = Client(_ => new HttpResponseMessage(HttpStatusCode.OK) { Content = new StringContent(body) });
        await Assert.ThrowsAsync<InvalidResponseException>(() => client.DecideAsync("?", "", cancellationToken: TestContext.Current.CancellationToken));
    }

    [Theory]
    [InlineData(301)]
    [InlineData(401)]
    [InlineData(503)]
    public async Task HttpErrorsPreserveStatusWithoutBodyOrRetry(int status)
    {
        int count = 0;
        using Decider client = Client(_ =>
        {
            count++;
            return new HttpResponseMessage((HttpStatusCode)status) { Content = new StringContent("private body") };
        });
        ApiException error = await Assert.ThrowsAsync<ApiException>(() => client.DecideAsync("?", "private state", cancellationToken: TestContext.Current.CancellationToken));
        Assert.Equal(status, error.StatusCode);
        Assert.DoesNotContain("private", error.ToString());
        Assert.Equal(1, count);
    }

    [Fact]
    public async Task TransportTimeoutAndClosedClientAreExplicit()
    {
        using Decider broken = new("https://example.test", "model", apiKey: "key",
            transport: new TestHandler(_ => throw new HttpRequestException("private")));
        TransportException error = await Assert.ThrowsAsync<TransportException>(() => broken.DecideAsync("?", "", cancellationToken: TestContext.Current.CancellationToken));
        Assert.DoesNotContain("private", error.ToString());
        using Decider timeout = new("https://example.test", "model", apiKey: "key", timeout: TimeSpan.FromMilliseconds(20),
            transport: new TestHandler(async (_, token) => { await Task.Delay(Timeout.InfiniteTimeSpan, token); return Response(Noul); }));
        await Assert.ThrowsAsync<TransportException>(() => timeout.DecideAsync("?", "", cancellationToken: TestContext.Current.CancellationToken));
        timeout.Dispose();
        await Assert.ThrowsAsync<ObjectDisposedException>(() => timeout.DecideAsync("?", "", cancellationToken: TestContext.Current.CancellationToken));
    }

    private static Decider Client(Func<HttpRequestMessage, HttpResponseMessage> handler) =>
        new("https://example.test", "model", apiKey: "key", transport: new TestHandler(request => Task.FromResult(handler(request))));

    private static HttpResponseMessage Response(string answer) => new(HttpStatusCode.OK)
    {
        Content = new StringContent("""{"model":"actual","answers":{"decision":""" + answer +
            """},"usage":{"input_tokens":10,"output_tokens":1}}""", Encoding.UTF8, "application/json")
    };

    private sealed class TestHandler(Func<HttpRequestMessage, CancellationToken, Task<HttpResponseMessage>> send) : HttpMessageHandler
    {
        public TestHandler(Func<HttpRequestMessage, Task<HttpResponseMessage>> send) : this((request, _) => send(request)) { }
        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken cancellationToken) => send(request, cancellationToken);
    }

    private sealed class FakeCredential
    {
        public int Calls { get; private set; }
        public string? Scope { get; private set; }
        public string? Token { get; init; }
        public bool Fail { get; init; }
        public ValueTask<string> GetTokenAsync(string scope, CancellationToken cancellationToken)
        {
            Calls++;
            Scope = scope;
            if (Fail) throw new InvalidOperationException("private credential details");
            return ValueTask.FromResult(Token ?? $"token-{Calls}");
        }
    }

    private sealed class MutableChoice : IChoice
    {
        public required string Key { get; set; }
        public required string Description { get; set; }
    }

    private sealed class UnsafeState
    {
        public string Value => throw new InvalidOperationException("private state");
    }
}
