import { describe, expect, it, vi } from "vitest";
import {
  APIError,
  AuthenticationError,
  Decider,
  DecisionError,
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
  it("gives exported errors their class names", () => {
    expect(new DecisionError("failure").name).toBe("DecisionError");
    expect(new AuthenticationError("failure").name).toBe("AuthenticationError");
    expect(new TransportError("failure").name).toBe("TransportError");
    expect(new InvalidResponseError("failure").name).toBe(
      "InvalidResponseError",
    );
    expect(new APIError(500).name).toBe("APIError");
  });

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
    expect(result).toMatchObject({
      model: "actual",
      usage: { input_tokens: 10, output_tokens: 1 },
    });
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
    expect(await client.decideResult("Yes?", { state: [] })).toMatchObject({
      model: "actual",
      usage: { input_tokens: 10, output_tokens: 1 },
      answer: { noul: 0.5 },
    });
  });

  it.each(["1", "1.0", "1e0"])(
    "accepts the whole token count %s regardless of JSON notation",
    async (count) => {
      const body = `{"model":"actual","answers":{"decision":{"type":"noul","noul":0.5}},"usage":{"input_tokens":${count},"output_tokens":${count}}}`;
      const client = new Decider("https://example.test", "model", {
        apiKey: "key",
        fetch: async () => new Response(body),
      });

      expect((await client.decideResult("?", { state: "" })).usage).toEqual({
        input_tokens: 1,
        output_tokens: 1,
      });
    },
  );

  it.each(["input_tokens", "output_tokens"])(
    "rejects a fractional %s count",
    async (field) => {
      const client = new Decider("https://example.test", "model", {
        apiKey: "key",
        fetch: async () =>
          new Response(
            JSON.stringify({
              ...envelope(noul),
              usage: { input_tokens: 1, output_tokens: 1, [field]: 1.5 },
            }),
          ),
      });

      await expect(
        client.decideResult("?", { state: "" }),
      ).rejects.toBeInstanceOf(InvalidResponseError);
    },
  );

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

  it("preserves inherited API-key and fetch options", async () => {
    const fetch = vi.fn(
      async (_url: string | URL | Request, init?: RequestInit) => {
        expect(init?.headers).toMatchObject({
          Authorization: ["Bearer", "inherited"].join(" "),
        });
        return response(noul);
      },
    );
    class Options {
      get apiKey() {
        return "inherited";
      }
      get fetch() {
        return fetch;
      }
    }
    const client = new Decider("https://example.test", "model", new Options());
    await client.decide("?", { state: "" });
    expect(fetch).toHaveBeenCalledOnce();
  });

  it.skipIf(!supportsAzure)(
    "preserves inherited credential and fetch options",
    async () => {
      const credential = {
        getToken: vi.fn(async () => ({
          token: "inherited-token",
          expiresOnTimestamp: Date.now() + 3_600_000,
        })),
      };
      const fetch = vi.fn(
        async (_url: string | URL | Request, init?: RequestInit) => {
          expect(init?.headers).toMatchObject({
            Authorization: ["Bearer", "inherited-token"].join(" "),
          });
          return response(noul);
        },
      );
      class Options {
        get credential() {
          return credential;
        }
        get fetch() {
          return fetch;
        }
      }
      const client = new Decider(
        "https://example.test",
        "model",
        new Options(),
      );
      await client.decide("?", { state: "" });
      expect(credential.getToken).toHaveBeenCalledOnce();
      expect(fetch).toHaveBeenCalledOnce();
    },
  );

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
    expect(
      await client.scoreResult("Rate", ["low", "mid", "high"], {
        state: "text",
      }),
    ).toMatchObject({
      model: "actual",
      usage: { input_tokens: 10, output_tokens: 1 },
      answer: { score: 1.7 },
    });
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

  it("does not follow redirects or forward credentials", async () => {
    const fetch = vi.fn(
      async (_url: string | URL | Request, init?: RequestInit) => {
        expect(init?.redirect).toBe("manual");
        return new Response(null, {
          status: 307,
          headers: { Location: "https://other.example.test" },
        });
      },
    );
    const client = new Decider("https://example.test", "model", {
      apiKey: "key",
      fetch,
    });
    await expect(client.decide("?", { state: "" })).rejects.toMatchObject({
      statusCode: 307,
    });
    expect(fetch).toHaveBeenCalledOnce();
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
      "http://example.test",
      "example.test",
    ]) {
      expect(() => new Decider(url, "model", { apiKey: "key" })).toThrow();
    }
    for (const apiKey of ["", "key with spaces", "secret\r\nInjected", "é"]) {
      expect(
        () => new Decider("https://example.test", "model", { apiKey }),
      ).toThrow();
    }
    for (const timeout of [0, -1, NaN, Infinity, 2_147_483_647.1]) {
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

  it.each([
    [0.1, 1],
    [1.5, 2],
    [2_147_483_646.5, 2_147_483_647],
  ])("rounds a %s ms timeout up to %s ms", async (timeout, expected) => {
    const timeoutSignal = vi.spyOn(AbortSignal, "timeout");
    try {
      const fetch = vi.fn(async () => response(noul));
      const client = new Decider("https://example.test", "model", {
        apiKey: "key",
        timeout,
        fetch,
      });
      await expect(client.decide("?", { state: "" })).resolves.toBe(true);
      expect(timeoutSignal).toHaveBeenCalledWith(expected);
      expect(fetch).toHaveBeenCalledOnce();
    } finally {
      timeoutSignal.mockRestore();
    }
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

  it("serializes the validated state snapshot without getters or inherited toJSON", async () => {
    class SpecialArray extends Array<string> {
      toJSON() {
        throw new Error("must not be called");
      }
    }
    const getter = vi.fn(() => "changed");
    const state = new Proxy({ nested: "original" }, { get: getter });
    const bodies: unknown[] = [];
    const fetch = vi.fn(
      async (_url: string | URL | Request, init?: RequestInit) => {
        bodies.push(JSON.parse(String(init?.body)));
        return response(noul);
      },
    );
    const client = new Decider("https://example.test", "model", {
      apiKey: "key",
      fetch,
    });
    await client.decide("?", { state: new SpecialArray("safe") });
    await client.decide("?", { state });
    expect(bodies).toMatchObject([
      { state: ["safe"] },
      { state: { nested: "original" } },
    ]);
    expect(getter).not.toHaveBeenCalled();
  });

  it("preserves non-callable toJSON data in state and score levels", async () => {
    const level = { toJSON: "level", nested: { toJSON: null } };
    const state = { toJSON: "label", nested: [{ toJSON: { value: 1 } }] };
    const fetch = vi.fn(
      async (_url: string | URL | Request, init?: RequestInit) => {
        const body = JSON.parse(String(init?.body));
        expect(body.state).toEqual(state);
        expect(body.questions.decision.criteria).toEqual([level]);
        return response({
          type: "score",
          score: 0,
          confidence: 1,
          legend: { "0": level },
          probabilities: { "0": 1 },
        });
      },
    );
    const client = new Decider("https://example.test", "model", {
      apiKey: "key",
      fetch,
    });
    expect(await client.score("?", [level], { state })).toBe(0);
    expect(fetch).toHaveBeenCalledOnce();
  });

  it("rejects callable and accessor toJSON hooks without invoking them", async () => {
    const hook = vi.fn(() => "unsafe");
    const fetch = vi.fn(async () => response(noul));
    const client = new Decider("https://example.test", "model", {
      apiKey: "key",
      fetch,
    });
    for (const state of [
      { toJSON: hook },
      Object.defineProperty({}, "toJSON", { get: hook }),
      { nested: { toJSON: hook } },
    ]) {
      await expect(client.decide("?", { state })).rejects.toThrow(
        "Invalid state",
      );
    }
    await expect(
      client.score("?", [{ toJSON: hook }], { state: "" }),
    ).rejects.toThrow("Invalid score criteria");
    expect(hook).not.toHaveBeenCalled();
    expect(fetch).not.toHaveBeenCalled();
  });

  it.each(["key", "description"] as const)(
    "rejects a selected choice whose %s changes during the request",
    async (field) => {
      const option = { key: "a", description: "original" };
      const client = new Decider("https://example.test", "model", {
        apiKey: "key",
        fetch: async () => {
          option[field] = "changed";
          return response({
            type: "choice",
            choice: "a",
            confidence: 1,
            probabilities: { a: 1 },
          });
        },
      });
      await expect(client.choose("?", [option], { state: "" })).rejects.toThrow(
        "Selected choice changed",
      );
    },
  );

  it("does not invoke Array.prototype.toJSON for state or score criteria", async () => {
    const original = Object.getOwnPropertyDescriptor(Array.prototype, "toJSON");
    const toJSON = vi.fn(() => "transformed");
    const bodies: unknown[] = [];
    const scoreResponse = new Response(
      JSON.stringify(
        envelope({
          type: "score",
          score: 0,
          confidence: 1,
          legend: { "0": ["only"] },
          probabilities: { "0": 1 },
        }),
      ),
    );
    const client = new Decider("https://example.test", "model", {
      apiKey: "key",
      fetch: async (_url, init) => {
        bodies.push(JSON.parse(String(init?.body)));
        return bodies.length === 2 ? scoreResponse : response(noul);
      },
    });
    try {
      Object.defineProperty(Array.prototype, "toJSON", {
        configurable: true,
        value: toJSON,
      });
      await client.decide("?", { state: { nested: [["safe"]] } });
      const result = await client.scoreResult("?", [["only"]], {
        state: ["safe"],
      });
      await client.decide("?", { state: result.answer.legend });
    } finally {
      if (original) Object.defineProperty(Array.prototype, "toJSON", original);
      else Reflect.deleteProperty(Array.prototype, "toJSON");
    }
    expect(toJSON).not.toHaveBeenCalled();
    expect(bodies).toMatchObject([
      { state: { nested: [["safe"]] } },
      {
        state: ["safe"],
        questions: { decision: { criteria: [["only"]] } },
      },
      { state: { "0": ["only"] } },
    ]);
  });

  it("aborts a pending request at the configured timeout", async () => {
    const fetch = vi.fn(
      (_url: string | URL | Request, init?: RequestInit) =>
        new Promise<Response>((_resolve, reject) => {
          init?.signal?.addEventListener("abort", () =>
            reject(new Error("abort")),
          );
        }),
    );
    const client = new Decider("https://example.test", "model", {
      apiKey: "key",
      timeout: 20,
      fetch,
    });
    await expect(client.decide("?", { state: "" })).rejects.toBeInstanceOf(
      TransportError,
    );
    expect(fetch).toHaveBeenCalledOnce();
  });

  it.skipIf(!supportsAzure).each([false, true])(
    "starts the HTTP timeout after credential acquisition (failure: %s)",
    async (failure) => {
      const timeoutSignal = vi.spyOn(AbortSignal, "timeout");
      try {
        const credential = {
          getToken: vi.fn(async () => {
            await new Promise((resolve) => setTimeout(resolve, 30));
            expect(timeoutSignal).not.toHaveBeenCalled();
            if (failure) throw new Error("private credential error");
            return {
              token: "azure-token",
              expiresOnTimestamp: Date.now() + 3_600_000,
            };
          }),
        };
        const fetch = vi.fn(
          async (_url: string | URL | Request, init?: RequestInit) => {
            expect(init?.signal?.aborted).toBe(false);
            return response(noul);
          },
        );
        const client = new Decider("https://example.test", "model", {
          credential,
          fetch,
          timeout: 10,
        });
        if (failure) {
          await expect(
            client.decide("?", { state: "" }),
          ).rejects.toBeInstanceOf(AuthenticationError);
          expect(fetch).not.toHaveBeenCalled();
          expect(timeoutSignal).not.toHaveBeenCalled();
        } else {
          await expect(client.decide("?", { state: "" })).resolves.toBe(true);
          expect(fetch).toHaveBeenCalledOnce();
          expect(timeoutSignal).toHaveBeenCalledExactlyOnceWith(10);
        }
        expect(credential.getToken).toHaveBeenCalledOnce();
      } finally {
        timeoutSignal.mockRestore();
      }
    },
  );

  it("cancels error bodies and never retries 5xx or transport failures", async () => {
    const cancel = vi.fn();
    const fetch = vi.fn(
      async () => new Response(new ReadableStream({ cancel }), { status: 503 }),
    );
    const client = new Decider("https://example.test", "model", {
      apiKey: "key",
      fetch,
    });
    await expect(client.decide("?", { state: "" })).rejects.toMatchObject({
      name: "APIError",
      statusCode: 503,
    });
    expect(cancel).toHaveBeenCalledOnce();
    expect(fetch).toHaveBeenCalledOnce();
    const brokenFetch = vi.fn(async () => {
      throw new Error("private");
    });
    const broken = new Decider("https://example.test", "model", {
      apiKey: "key",
      fetch: brokenFetch,
    });
    await expect(broken.decide("?", { state: "" })).rejects.toBeInstanceOf(
      TransportError,
    );
    expect(brokenFetch).toHaveBeenCalledOnce();
  });

  it("preserves HTTP status with a sanitized cause when body cancellation fails", async () => {
    const cancel = vi.fn(async () => {
      throw new Error("private provider body");
    });
    const client = new Decider("https://example.test", "model", {
      apiKey: "key",
      fetch: async () =>
        new Response(new ReadableStream({ cancel }), { status: 503 }),
    });
    const operation = client.decide("?", { state: "" });
    await expect(operation).rejects.toBeInstanceOf(APIError);
    await expect(operation).rejects.toMatchObject({
      statusCode: 503,
      cause: {
        name: "TransportError",
        message: "System One response body could not be canceled",
      },
    });
    await expect(operation).rejects.not.toHaveProperty("cause.cause");
    expect(cancel).toHaveBeenCalledOnce();
  });

  it.each(["pending", "late rejection", "already aborted"])(
    "bounds body cancellation by the HTTP deadline (%s)",
    async (mode) => {
      let rejectCancellation!: (error: Error) => void;
      const cancel = vi.fn(
        () =>
          new Promise<void>((_resolve, reject) => {
            rejectCancellation = reject;
          }),
      );
      const fetch = vi.fn(async () => {
        if (mode === "already aborted")
          await new Promise((resolve) => setTimeout(resolve, 30));
        return new Response(new ReadableStream({ cancel }), { status: 503 });
      });
      const client = new Decider("https://example.test", "model", {
        apiKey: "key",
        fetch,
        timeout: 20,
      });
      const operation = client.decide("?", { state: "" });
      await expect(operation).rejects.toBeInstanceOf(APIError);
      await expect(operation).rejects.toMatchObject({
        statusCode: 503,
        cause: {
          name: "TransportError",
          message: "System One response body could not be canceled",
        },
      });
      await expect(operation).rejects.not.toHaveProperty("cause.cause");
      expect(cancel).toHaveBeenCalledOnce();
      expect(fetch).toHaveBeenCalledOnce();
      if (mode === "late rejection") {
        rejectCancellation(new Error("private provider body"));
        await new Promise((resolve) => setTimeout(resolve, 0));
      }
    },
  );

  it("sends score levels in order and enforces the rubric size", async () => {
    const fetch = vi.fn(
      async (_url: string | URL | Request, init?: RequestInit) => {
        const body = JSON.parse(String(init?.body));
        const levels: string[] = body.questions.decision.criteria;
        return response({
          type: "score",
          score: 0,
          confidence: 1,
          legend: Object.fromEntries(
            levels.map((level, i) => [String(i), level]),
          ),
          probabilities: Object.fromEntries(
            levels.map((_, i) => [String(i), i === 0 ? 1 : 0]),
          ),
        });
      },
    );
    const client = new Decider("https://example.test", "model", {
      apiKey: "key",
      fetch,
    });
    const ten = Array.from({ length: 10 }, (_, i) => `level-${i}`);
    await client.score("?", ["only"], { state: "" });
    await client.score("?", ten, { state: "" });
    expect(
      JSON.parse(String(fetch.mock.calls[0]?.[1]?.body)).questions.decision
        .criteria,
    ).toEqual(["only"]);
    expect(
      JSON.parse(String(fetch.mock.calls[1]?.[1]?.body)).questions.decision
        .criteria,
    ).toEqual(ten);
    await expect(client.score("?", [], { state: "" })).rejects.toThrow(
      "criteria",
    );
    await expect(
      client.score("?", [...ten, "extra"], { state: "" }),
    ).rejects.toThrow("criteria");
    expect(fetch).toHaveBeenCalledTimes(2);
  });
});
