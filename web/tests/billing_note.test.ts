import { afterEach, describe, expect, it } from "vitest";
import { accountLink, billingWords } from "../src/billing_note";
import { setLang } from "../src/i18n";
import type { Billing } from "../src/api";

const of = (state: Billing["state"], more: Partial<Billing> = {}): Billing => ({ state, active: true, url: "https://account.example.com/billing/portal", ...more });

describe("what the Hub says about the person's own subscription", () => {
  afterEach(() => setLang("en", { persist: false }));

  it("says nothing while all is well", () => {
    expect(billingWords(null)).toBeNull();
    expect(billingWords(of("active"))).toBeNull();
  });

  it("names a failed payment, a pause and the last day", () => {
    expect(billingWords(of("past_due"))).toMatchObject({ link: "Update your card", urgent: true });
    expect(billingWords(of("past_due", { active: false }))!.text).toContain("credits count again");
    expect(billingWords(of("paused", { active: false }))!.urgent).toBe(true);
    expect(billingWords(of("ending", { ends_at: "2027-01-30T00:00:00+00:00" }))!.text).toContain("30 Jan 2027");
    expect(billingWords(of("ending"))!.text).toContain("ends soon");
    expect(billingWords(of("ended", { active: false }))!.link).toBe("Plans and prices");
  });

  it("leads to the account pages in the language of the screen", async () => {
    expect(accountLink("https://a.x/billing/portal?to=card")).toBe("https://a.x/billing/portal?to=card");
    await setLang("ar", { persist: false });
    expect(accountLink("https://a.x/billing/portal?to=card")).toBe("https://a.x/billing/portal?to=card&lang=ar");
    expect(accountLink("https://a.x/")).toBe("https://a.x/?lang=ar");
    expect(accountLink("https://a.x/pricing")).toBe("https://a.x/pricing");
  });

  it("speaks Arabic and names no price", async () => {
    await setLang("ar", { persist: false });
    for (const s of ["past_due", "paused", "ending", "ended"] as const) {
      const w = billingWords(of(s))!;
      expect(w.text).toMatch(/[\u0600-\u06ff]/);
      expect(w.text + w.link).not.toMatch(/USD|\$/);
    }
  });
});
