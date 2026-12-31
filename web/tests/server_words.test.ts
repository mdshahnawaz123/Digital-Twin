import { readFileSync, readdirSync } from "node:fs";
import { afterEach, describe, expect, it } from "vitest";
import { setLang } from "../src/i18n";
import { SERVER_WORDS, serverWords } from "../src/server_words";

const files = (d: string): string[] => readdirSync(d, { withFileTypes: true }).flatMap((e) => (e.isDirectory() ? files(`${d}/${e.name}`) : e.name.endsWith(".py") ? [`${d}/${e.name}`] : []));

describe("what the server says, in Arabic", () => {
  afterEach(() => setLang("en", { persist: false }));

  it("knows messages that the server really gives", () => {
    const code = files("../backend/app").map((f) => readFileSync(f, "utf8")).join("\n");
    for (const [key, english] of SERVER_WORDS) for (const part of english.split("{n}").filter((p) => p.length > 5)) expect(code, key).toContain(part);
  });

  it("leaves English alone and translates the known ones", async () => {
    const used = "Your 500 free credits are used up. Subscribe to keep using ArchiTwin Concept and ArchiTwin Hub.";
    expect(serverWords(used)).toBe(used);
    await setLang("ar", { persist: false });
    expect(serverWords(used)).toContain("500");
    for (const [, english] of SERVER_WORDS) expect(serverWords(english)).toMatch(/[\u0600-\u06ff]/);
    expect(serverWords("something else")).toBe("something else");
  });
});
