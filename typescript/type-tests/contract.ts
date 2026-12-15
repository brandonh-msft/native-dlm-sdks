import type { DefaultAzureCredential } from "@azure/identity";
import { Decider } from "../src/index.js";

declare const credential: DefaultAzureCredential;
const client = new Decider("https://example.test", "model", { credential });
const choice = { key: "a", description: "First", extra: 42 };
const selected: Promise<typeof choice> = client.choose("Pick", [choice], {
  state: "",
});
void selected;

// @ts-expect-error Authentication methods are mutually exclusive.
new Decider("https://example.test", "model", { apiKey: "key", credential });
