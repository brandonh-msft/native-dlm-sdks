import { describe, expect, it, vi } from "vitest";
import { createServer } from "node:http";
import { once } from "node:events";
import {
  APIError,
  AuthenticationError,
  Decider,
  InvalidResponseError,
  TransportError,
} from "./index.js";

const envelope = (answer: unknown) => ({
  model: "actual",
  answers: { decision: answer },
  usage: { input_tokens: 10, output_tokens: 1 },
});
const response = (answer: unknown) =>
  new Response(JSON.stringify(envelope(answer)));
const noul = { type: "noul", noul: 0.5 };
const supportsAzure = Number(process.versions.node.split(".")[0]) >= 22;

describe("Decider", () => {
  it("sends choice descriptions and returns the original option and metadata", async () => {
    const fetch = vi.fn(
      async (_url: string | URL | Request, init?: RequestInit) => {
        expect(init?.headers).toEqual({
          Authorization: "Bearer key",
          "Content-Type": "application/json",
        });
        expect(JSON.parse(String(init?.body))).toEqual({
          model: "model",
          state: { text: "help" },
          questions: {
            decision: {
              type: "choice",
              instructions: "Route?",
              criteria: { a: "First", b: "Second" },
            },
          },
        });
        expect(init?.redirect).toBe("manual");
        return response({
          type: "choice",
          choice: "b",
          confidence: 0.8,
          probabilities: { a: 0.2, b: 0.8 },
        });
      },
    );
    const client = new Decider("https://example.test/gateway/", "model", {
      apiKey: "key",
      fetch,
    });
    const options = [
      { key: "a", description: "First", id: 1 },
      { key: "b", description: "Second", id: 2 },
    ];
    const result = await client.chooseResult("Route?", options, {
      state: { text: "help" },
    });
    expect(fetch.mock.calls[0]?.[0]).toBe(
      "https://example.test/gateway/v1/systemone",
    );
    expect(result.choice).toBe(options[1]);
    expect(result.answer.choice).toBe("b");
    expect(result.usage.input_tokens).toBe(10);
  });

  it("uses an inclusive threshold and returns the raw probability", async () => {
    const client = new Decider("https://example.test", "model", {
      apiKey: "key",
      fetch: async () => response(noul),
    });

    expect(await client.decide("Yes?", { state: "" })).toBe(true);
    expect(await client.decide("Yes?", { state: "", threshold: 0.6 })).toBe(
      false,
    );
    expect((await client.decideResult("Yes?", { state: [] })).answer.noul).toBe(
      0.5,
    );
  });

  it("keeps the validated authentication settings when options change", async () => {
    const fetch = vi.fn(
      async (_url: string | URL | Request, init?: RequestInit) => {
        expect(init?.headers).toEqual({
          Authorization: "Bearer key",
          "Content-Type": "application/json",
        });
        return response(noul);
      },
    );
    const options = { apiKey: "key", fetch };
    const client = new Decider("https://example.test", "model", options);
    options.apiKey = "other key";
    await client.decide("?", { state: "" });
    expect(fetch).toHaveBeenCalledTimes(1);
  });

  it("retains fractional scores and validates the rubric", async () => {
    const answer = {
      type: "score",
      score: 1.7,
      confidence: 0.9,
      legend: { "0": "low", "1": "mid", "2": "high" },
      probabilities: { "0": 0.1, "1": 0.2, "2": 0.7 },
    };
    const client = new Decider("https://example.test", "model", {
      apiKey: "key",
      fetch: async () => response(answer),
    });

    expect(
      await client.score("Rate", ["low", "mid", "high"], { state: "text" }),
    ).toBe(1.7);
    await expect(
      client.score("Rate", ["other", "mid", "high"], { state: "text" }),
    ).rejects.toBeInstanceOf(InvalidResponseError);
  });

  it("validates the rubric sent even if the caller changes it during the request", async () => {
    const level = { label: "low" };
    const criteria = [level, "high"];
    const fetch = async () => {
      level.label = "changed";
      return response({
        type: "score",
        score: 0.3,
        confidence: 0.8,
        legend: { "0": { label: "low" }, "1": "high" },
        probabilities: { "0": 0.7, "1": 0.3 },
      });
    };
    const client = new Decider("https://example.test", "model", {
      apiKey: "key",
      fetch,
    });
    expect(await client.score("Rate", criteria, { state: "" })).toBe(0.3);
  });

  it.skipIf(!supportsAzure)(
    "uses Foundry credentials on each request without closing them",
    async () => {
      const credential = {
        getToken: vi.fn(async () => ({
          token: "azure-token",
          expiresOnTimestamp: Date.now() + 3_600_000,
        })),
        close: vi.fn(),
      };
      const fetch = vi.fn(
        async (_url: string | URL | Request, init?: RequestInit) => {
          expect(init?.headers).toEqual({
            Authorization: "Bearer azure-token",
            "Content-Type": "application/json",
          });
          return response(noul);
        },
      );

      const client = new Decider(
        "https://example.test/tenant%2Ffoo",
        "deployment",
        { credential, fetch },
      );
      await client.decide("?", { state: "" });
      await client.decide("?", { state: "" });
      expect(fetch.mock.calls[0]?.[0]).toBe(
        "https://example.test/tenant%2Ffoo/providers/microsoft/v1/systemone",
      );
      expect(credential.getToken).toHaveBeenCalledTimes(1);
      expect(credential.getToken.mock.calls[0]?.[0]).toEqual([
        "https://cognitiveservices.azure.com/.default",
      ]);
      client.close();
      expect(credential.close).not.toHaveBeenCalled();
      await expect(client.decide("?", { state: "" })).rejects.toThrow("closed");
    },
  );

  it.skipIf(!supportsAzure)(
    "refreshes expiring credentials and rejects malformed tokens",
    async () => {
      let calls = 0;
      const credential = {
        getToken: vi.fn(async () => ({
          token: `token-${++calls}`,
          expiresOnTimestamp: Date.now() + (calls === 1 ? 60_000 : 3_600_000),
        })),
      };
      const fetch = vi.fn(async () => response(noul));
      const client = new Decider("https://example.test", "model", {
        credential,
        fetch,
      });
      await client.decide("?", { state: "" });
      await client.decide("?", { state: "" });
      expect(credential.getToken).toHaveBeenCalledTimes(2);
      for (const token of ["bad token", "", "secret\r\nInjected", "é"]) {
        const invalid = new Decider("https://example.test", "model", {
          credential: {
            getToken: async () => ({
              token,
              expiresOnTimestamp: Date.now() + 3_600_000,
            }),
          },
          fetch,
        });
        await expect(invalid.decide("?", { state: "" })).rejects.toThrow(
          "invalid bearer token",
        );
      }
      expect(fetch).toHaveBeenCalledTimes(2);
    },
  );

  it("rejects malformed or inconsistent answers", async () => {
    const answers = [
      { type: "noul", noul: "0.5" },
      { type: "noul", noul: 2 },
      {
        type: "choice",
        choice: "a",
        confidence: 0.5,
        probabilities: { a: 0.1, b: 0.9 },
      },
      { type: "choice", choice: "a", confidence: 0.5, probabilities: { a: 1 } },
    ];
    for (const [index, answer] of answers.entries()) {
      const client = new Decider("https://example.test", "model", {
        apiKey: "key",
        fetch: async () => response(answer),
      });
      const operation =
        index < 2
          ? client.decide("?", { state: "" })
          : client.choose(
              "?",
              [
                { key: "a", description: "A" },
                { key: "b", description: "B" },
              ],
              { state: "" },
            );
      await expect(operation).rejects.toBeInstanceOf(InvalidResponseError);
    }
  });

  it("rejects invalid input without sending a request", async () => {
    const fetch = vi.fn(async () => response(noul));
    const client = new Decider("https://example.test", "model", {
      apiKey: "key",
      fetch,
    });
    await expect(
      client.decide("?", { state: { nested: [NaN] } }),
    ).rejects.toThrow("state");
    await expect(
      client.decide("?", { state: "", threshold: Infinity }),
    ).rejects.toThrow("threshold");
    await expect(
      client.choose(
        "?",
        [
          { key: "a", description: "A" },
          { key: "a", description: "B" },
        ],
        { state: "" },
      ),
    ).rejects.toThrow("choice");
    await expect(client.score("?", [], { state: "" })).rejects.toThrow(
      "criteria",
    );
    const getter = vi.fn(() => {
      throw new Error("sensitive input");
    });
    const unsafe = Object.defineProperty({}, "private", {
      enumerable: true,
      get: getter,
    });
    await expect(client.decide("?", { state: unsafe })).rejects.toThrow(
      "Invalid state",
    );
    expect(getter).not.toHaveBeenCalled();
    expect(fetch).not.toHaveBeenCalled();
  });

  it("does not leak provider, credential, or transport errors", async () => {
    const fetch = vi.fn(
      async () => new Response("sensitive body", { status: 401 }),
    );
    const client = new Decider("https://example.test", "model", {
      apiKey: "key",
      fetch,
    });
    await expect(client.decide("?", { state: "" })).rejects.toThrow(APIError);
    expect(fetch).toHaveBeenCalledTimes(1);
    if (supportsAzure) {
      const credential = {
        getToken: async () => {
          throw new Error("sensitive");
        },
      };
      const azure = new Decider("https://example.test", "model", {
        credential,
      });
      await expect(azure.decide("?", { state: "" })).rejects.toEqual(
        new AuthenticationError("Azure credential could not acquire a token"),
      );
    }
    const broken = new Decider("https://example.test", "model", {
      apiKey: "key",
      fetch: async () => {
        throw new Error("sensitive");
      },
    });
    await expect(broken.decide("?", { state: "" })).rejects.toBeInstanceOf(
      TransportError,
    );
  });

  it("uses the real HTTP transport without forwarding redirects", async () => {
    let calls = 0;
    const server = createServer((request, res) => {
      calls += 1;
      expect(request.url).toBe("/v1/systemone");
      expect(request.headers.authorization).toBe("Bearer key");
      res.writeHead(307, { Location: "http://127.0.0.1:1/" });
      res.end();
    });
    server.listen(0, "127.0.0.1");
    await once(server, "listening");
    try {
      const address = server.address();
      if (!address || typeof address === "string")
        throw new Error("Missing test address");
      const client = new Decider(`http://127.0.0.1:${address.port}`, "model", {
        apiKey: "key",
      });
      await expect(client.decide("?", { state: "" })).rejects.toMatchObject({
        statusCode: 307,
      });
      expect(calls).toBe(1);
    } finally {
      server.close();
      await once(server, "close");
    }
  });

  it.each([
    ["invalid JSON", "{"],
    [
      "missing usage",
      JSON.stringify({ model: "actual", answers: { decision: noul } }),
    ],
    [
      "extra answer",
      JSON.stringify({
        ...envelope(noul),
        answers: { decision: noul, other: noul },
      }),
    ],
    [
      "invalid usage",
      JSON.stringify({
        ...envelope(noul),
        usage: { input_tokens: true, output_tokens: 0 },
      }),
    ],
  ])("rejects %s", async (_name, body) => {
    const client = new Decider("https://example.test", "model", {
      apiKey: "key",
      fetch: async () => new Response(body),
    });
    await expect(client.decide("?", { state: "" })).rejects.toBeInstanceOf(
      InvalidResponseError,
    );
  });

  it("rejects invalid URLs, keys, timeouts, and Foundry HTTP", () => {
    for (const url of [
      "https://user:pass@example.test",
      "https://example.test?key=secret",
      "file:///test",
      "example.test",
    ]) {
      expect(() => new Decider(url, "model", { apiKey: "key" })).toThrow();
    }
    for (const apiKey of ["", "key with spaces", "secret\r\nInjected", "é"]) {
      expect(
        () => new Decider("https://example.test", "model", { apiKey }),
      ).toThrow();
    }
    for (const timeout of [0, -1, NaN, Infinity]) {
      expect(
        () =>
          new Decider("https://example.test", "model", {
            apiKey: "key",
            timeout,
          }),
      ).toThrow();
    }
    expect(
      () =>
        new Decider("http://example.test", "model", {
          credential: {
            getToken: async () => ({ token: "x", expiresOnTimestamp: 0 }),
          },
        }),
    ).toThrow();
  });

  it("rejects sparse or non-JSON rubric levels", async () => {
    const fetch = vi.fn(async () => response(noul));
    const client = new Decider("https://example.test", "model", {
      apiKey: "key",
      fetch,
    });
    await expect(client.score("?", Array(2), { state: "" })).rejects.toThrow(
      "criteria",
    );
    await expect(
      client.score("?", [{ value: Infinity }], { state: "" }),
    ).rejects.toThrow("criteria");
    expect(fetch).not.toHaveBeenCalled();
  });
});
