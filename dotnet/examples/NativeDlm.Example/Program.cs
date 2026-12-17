using NativeDlm;

string key = Environment.GetEnvironmentVariable("TYPESAFE_API_KEY")
    ?? throw new InvalidOperationException("Set TYPESAFE_API_KEY before running this example.");
using Decider decider = new("https://api.typesafe.ai", "jev-latest", apiKey: key);
Choice[] choices = [new("billing", "Payments and refunds"), new("support", "Product troubleshooting")];
object state = new { message = "I was charged twice" };
Choice selected = await decider.ChooseAsync("Route this request", choices, state);
bool urgent = await decider.DecideAsync("Is this urgent?", state);
double score = await decider.ScoreAsync("Rate urgency", ["Can wait", "Soon", "Now"], state);
Console.WriteLine($"{selected.Key}: urgent={urgent}, score={score}");
