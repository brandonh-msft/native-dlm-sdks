export type JsonValue =
  null | boolean | number | string | JsonValue[] | { [key: string]: JsonValue };
export type State = string | JsonValue[] | { [key: string]: JsonValue };

export interface Choice {
  readonly key: string;
  readonly description: string;
}

export interface Usage {
  readonly input_tokens: number;
  readonly output_tokens: number;
}

export interface NoulAnswer {
  readonly type: "noul";
  readonly noul: number;
}

export interface ChoiceAnswer {
  readonly type: "choice";
  readonly choice: string;
  readonly confidence: number;
  readonly probabilities: Record<string, number>;
}

export interface ScoreAnswer {
  readonly type: "score";
  readonly score: number;
  readonly confidence: number;
  readonly legend: Record<string, State>;
  readonly probabilities: Record<string, number>;
}

export interface Evaluation<T> {
  readonly answer: T;
  readonly model: string;
  readonly usage: Usage;
}

export interface ChoiceResult<
  T extends Choice,
> extends Evaluation<ChoiceAnswer> {
  readonly choice: T;
}

export interface TokenCredential {
  getToken(
    scope: string | string[],
  ): Promise<{ token: string; expiresOnTimestamp: number } | null>;
}

export type DeciderOptions = (
  | { apiKey: string; credential?: never }
  | { credential: TokenCredential; apiKey?: never }
) & {
  timeout?: number;
  fetch?: typeof globalThis.fetch;
};

export class DecisionError extends Error {}
export class AuthenticationError extends DecisionError {}
export class TransportError extends DecisionError {}
export class InvalidResponseError extends DecisionError {}
export class APIError extends DecisionError {
  constructor(readonly statusCode: number) {
    super(`System One returned HTTP ${statusCode}`);
  }
}

const scope = "https://cognitiveservices.azure.com/.default";
const bearer = (value: unknown): value is string =>
  typeof value === "string" && /^[\x21-\x7e]+$/.test(value);
const record = (value: unknown): value is Record<string, unknown> =>
  typeof value === "object" && value !== null && !Array.isArray(value);
const probability = (value: unknown): value is number =>
  typeof value === "number" &&
  Number.isFinite(value) &&
  value >= 0 &&
  value <= 1;
function state(value: unknown): value is State {
  if (typeof value !== "string" && !Array.isArray(value) && !record(value))
    return false;
  try {
    return json(value, new Set());
  } catch {
    return false;
  }
}

function json(value: unknown, seen: Set<object>): boolean {
  if (value === null || typeof value === "boolean" || typeof value === "string")
    return true;
  if (typeof value === "number") return Number.isFinite(value);
  if (typeof value !== "object" || seen.has(value)) return false;
  if (
    !Array.isArray(value) &&
    Object.getPrototypeOf(value) !== Object.prototype &&
    Object.getPrototypeOf(value) !== null
  )
    return false;
  if (Object.hasOwn(value, "toJSON")) return false;
  seen.add(value);
  const descriptors = Object.getOwnPropertyDescriptors(value);
  const valid = Array.isArray(value)
    ? Array.from({ length: value.length }, (_, i) => {
        const item = descriptors[String(i)];
        return !!item && "value" in item && json(item.value, seen);
      }).every(Boolean)
    : Object.values(descriptors).every(
        (item) =>
          !item.enumerable || ("value" in item && json(item.value, seen)),
      );
  seen.delete(value);
  return valid;
}

function sameJson(left: unknown, right: unknown): boolean {
  if (Array.isArray(left) && Array.isArray(right)) {
    return (
      left.length === right.length &&
      left.every((item, index) => sameJson(item, right[index]))
    );
  }
  if (record(left) && record(right)) {
    const keys = Object.keys(left);
    return (
      keys.length === Object.keys(right).length &&
      keys.every(
        (key) => Object.hasOwn(right, key) && sameJson(left[key], right[key]),
      )
    );
  }
  return left === right;
}

function probabilities(
  value: unknown,
  keys: string[],
): value is Record<string, number> {
  return (
    record(value) &&
    Object.keys(value).length === keys.length &&
    keys.every((key) => Object.hasOwn(value, key) && probability(value[key]))
  );
}

function invalid(): never {
  throw new InvalidResponseError("System One returned an invalid response");
}

export class Decider {
  private readonly endpoint: string;
  private readonly model: string;
  private readonly options: DeciderOptions;
  private readonly timeout: number;
  private tokenProvider: Promise<() => Promise<string>> | undefined;
  private closed = false;

  constructor(url: string, model: string, options: DeciderOptions) {
    let endpoint: URL;
    try {
      endpoint = new URL(url);
    } catch {
      throw new TypeError("url must be a valid HTTP(S) base URL");
    }
    if (
      !["http:", "https:"].includes(endpoint.protocol) ||
      !endpoint.hostname ||
      endpoint.username ||
      endpoint.password ||
      endpoint.search ||
      endpoint.hash
    ) {
      throw new TypeError(
        "url must be an HTTP(S) base URL without credentials, query, or fragment",
      );
    }
    if (
      !options ||
      (options.apiKey === undefined) === (options.credential === undefined)
    ) {
      throw new TypeError("provide exactly one of apiKey or credential");
    }
    if (options.apiKey !== undefined && !bearer(options.apiKey))
      throw new TypeError("invalid apiKey");
    if (
      options.credential !== undefined &&
      (endpoint.protocol !== "https:" ||
        typeof options.credential.getToken !== "function")
    ) {
      throw new TypeError(
        "Azure credentials require HTTPS and a token credential",
      );
    }
    if (typeof model !== "string" || !model.trim())
      throw new TypeError("model must be non-empty");
    const timeout = options.timeout === undefined ? 30_000 : options.timeout;
    if (
      typeof timeout !== "number" ||
      !Number.isFinite(timeout) ||
      timeout <= 0 ||
      timeout > 2_147_483_647
    ) {
      throw new TypeError("timeout must be positive and finite");
    }
    endpoint.pathname =
      endpoint.pathname.replace(/\/+$/, "") +
      (options.credential
        ? "/providers/microsoft/v1/systemone"
        : "/v1/systemone");
    this.endpoint = endpoint.toString();
    this.model = model;
    this.options = { ...options };
    this.timeout = timeout;
  }

  close(): void {
    this.closed = true;
  }

  async choose<T extends Choice>(
    prompt: string,
    choices: readonly T[],
    input: { state: State },
  ): Promise<T> {
    return (await this.chooseResult(prompt, choices, input)).choice;
  }

  async chooseResult<T extends Choice>(
    prompt: string,
    choices: readonly T[],
    input: { state: State },
  ): Promise<ChoiceResult<T>> {
    if (!Array.isArray(choices) || choices.length < 1 || choices.length > 255)
      throw new TypeError("Invalid choice criteria");
    const options = new Map<string, T>();
    const criteria: Record<string, string> = Object.create(null) as Record<
      string,
      string
    >;
    for (const choice of choices) {
      if (
        !choice ||
        typeof choice.key !== "string" ||
        !choice.key.trim() ||
        typeof choice.description !== "string" ||
        !choice.description.trim() ||
        options.has(choice.key)
      ) {
        throw new TypeError("Invalid choice key or description");
      }
      options.set(choice.key, choice);
      criteria[choice.key] = choice.description;
    }
    const result = await this.evaluate(prompt, input?.state, {
      type: "choice",
      criteria,
    });
    const answer = result.answer;
    const keys = [...options.keys()];
    if (
      !record(answer) ||
      answer.type !== "choice" ||
      typeof answer.choice !== "string" ||
      !options.has(answer.choice) ||
      !probability(answer.confidence) ||
      !probabilities(answer.probabilities, keys) ||
      answer.probabilities[answer.choice]! <
        Math.max(...Object.values(answer.probabilities))
    )
      invalid();
    return {
      ...result,
      answer: {
        type: "choice",
        choice: answer.choice,
        confidence: answer.confidence,
        probabilities: answer.probabilities,
      },
      choice: options.get(answer.choice)!,
    };
  }

  async decide(
    prompt: string,
    input: { state: State; threshold?: number },
  ): Promise<boolean> {
    const threshold = input?.threshold === undefined ? 0.5 : input.threshold;
    if (!probability(threshold)) throw new TypeError("Invalid threshold");
    return (await this.decideResult(prompt, input)).answer.noul >= threshold;
  }

  async decideResult(
    prompt: string,
    input: { state: State },
  ): Promise<Evaluation<NoulAnswer>> {
    const result = await this.evaluate(prompt, input?.state, { type: "noul" });
    const answer = result.answer;
    if (!record(answer) || answer.type !== "noul" || !probability(answer.noul))
      invalid();
    return { ...result, answer: { type: "noul", noul: answer.noul } };
  }

  async score(
    prompt: string,
    criteria: readonly State[],
    input: { state: State },
  ): Promise<number> {
    return (await this.scoreResult(prompt, criteria, input)).answer.score;
  }

  async scoreResult(
    prompt: string,
    criteria: readonly State[],
    input: { state: State },
  ): Promise<Evaluation<ScoreAnswer>> {
    if (
      !Array.isArray(criteria) ||
      criteria.length < 1 ||
      criteria.length > 10 ||
      !Array.from(
        { length: criteria.length },
        (_, i) => Object.hasOwn(criteria, i) && state(criteria[i]),
      ).every(Boolean)
    ) {
      throw new TypeError("Invalid score criteria");
    }
    const levels = structuredClone(criteria);
    const keys = levels.map((_, index) => String(index));
    const legend = Object.fromEntries(
      levels.map((level, index) => [String(index), level]),
    );
    const result = await this.evaluate(prompt, input?.state, {
      type: "score",
      criteria: levels,
    });
    const answer = result.answer;
    if (
      !record(answer) ||
      answer.type !== "score" ||
      typeof answer.score !== "number" ||
      !Number.isFinite(answer.score) ||
      answer.score < 0 ||
      answer.score > levels.length - 1 ||
      !probability(answer.confidence) ||
      !probabilities(answer.probabilities, keys) ||
      !sameJson(answer.legend, legend)
    )
      invalid();
    return {
      ...result,
      answer: {
        type: "score",
        score: answer.score,
        confidence: answer.confidence,
        legend,
        probabilities: answer.probabilities,
      },
    };
  }

  private async evaluate(
    prompt: string,
    context: unknown,
    question: object,
  ): Promise<Evaluation<unknown>> {
    if (typeof prompt !== "string") throw new TypeError("Invalid instructions");
    if (!state(context)) throw new TypeError("Invalid state");
    const body = JSON.stringify({
      model: this.model,
      state: context,
      questions: { decision: { ...question, instructions: prompt } },
    });
    if (this.closed) throw new Error("Decider is closed");
    let token: unknown = this.options.apiKey;
    if (this.options.credential) {
      let provider: () => Promise<string>;
      try {
        const credential = this.options.credential;
        this.tokenProvider ??= import("@azure/identity").then(
          ({ getBearerTokenProvider }) =>
            getBearerTokenProvider(
              {
                async getToken(scopes) {
                  const accessToken = await credential.getToken(scopes);
                  if (!accessToken || !bearer(accessToken.token)) {
                    throw new AuthenticationError(
                      "Credential returned an invalid bearer token",
                    );
                  }
                  return accessToken;
                },
              },
              scope,
            ),
        );
        provider = await this.tokenProvider;
      } catch {
        throw new AuthenticationError(
          "Azure integration could not load; install @azure/identity",
        );
      }
      try {
        token = await provider();
      } catch (error) {
        if (error instanceof AuthenticationError) throw error;
        throw new AuthenticationError(
          "Azure credential could not acquire a token",
        );
      }
      if (!bearer(token))
        throw new AuthenticationError(
          "Credential returned an invalid bearer token",
        );
    }
    let response: Response;
    let responseBody: string;
    try {
      response = await (this.options.fetch ?? globalThis.fetch)(this.endpoint, {
        method: "POST",
        headers: {
          Authorization: `Bearer ${token as string}`,
          "Content-Type": "application/json",
        },
        body,
        redirect: "manual",
        signal: AbortSignal.timeout(this.timeout),
      });
    } catch {
      throw new TransportError("System One request could not complete");
    }
    if (!response.ok) throw new APIError(response.status);
    try {
      responseBody = await response.text();
    } catch {
      throw new TransportError("System One request could not complete");
    }
    let payload: unknown;
    try {
      payload = JSON.parse(responseBody);
    } catch {
      invalid();
    }
    if (
      !record(payload) ||
      typeof payload.model !== "string" ||
      !record(payload.answers) ||
      Object.keys(payload.answers).length !== 1 ||
      !Object.hasOwn(payload.answers, "decision") ||
      !record(payload.usage) ||
      !Number.isSafeInteger(payload.usage.input_tokens) ||
      !Number.isSafeInteger(payload.usage.output_tokens) ||
      (payload.usage.input_tokens as number) < 0 ||
      (payload.usage.output_tokens as number) < 0
    )
      invalid();
    return {
      model: payload.model,
      usage: {
        input_tokens: payload.usage.input_tokens as number,
        output_tokens: payload.usage.output_tokens as number,
      },
      answer: payload.answers.decision,
    };
  }
}
