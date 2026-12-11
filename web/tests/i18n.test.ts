import { describe, it, expect, beforeEach } from "vitest";
import enLocale from "../src/locales/en.json";
import arLocale from "../src/locales/ar.json";
import arReview from "../src/locales/ar.review.json";
import {
  flattenKeys,
  t,
  setLang,
  setArabicIndicDigits,
  formatNumber,
  formatArea,
  formatCurrency,
  formatDate,
} from "../src/i18n";

describe("T-023 i18n locale parity and formatting", () => {
  beforeEach(async () => {
    await setLang("en", { persist: false, arabicIndicDigits: false });
  });

  it("has identical keys in en.json and ar.json with no empty values", () => {
    const enFlat = flattenKeys(enLocale);
    const arFlat = flattenKeys(arLocale);
    const enKeys = Object.keys(enFlat).sort();
    const arKeys = Object.keys(arFlat).sort();

    expect(arKeys).toEqual(enKeys);
    expect(enKeys.length).toBeGreaterThan(100);

    for (const k of enKeys) {
      expect(enFlat[k].trim().length, `empty en key: ${k}`).toBeGreaterThan(0);
      expect(arFlat[k].trim().length, `empty ar key: ${k}`).toBeGreaterThan(0);
    }
  });

  it("marks every Arabic string reviewed: false in ar.review.json", () => {
    const arFlat = flattenKeys(arLocale);
    const reviewStrings = (arReview as any).strings as Record<string, { en: string; ar: string; reviewed: boolean }>;
    expect(Object.keys(reviewStrings).sort()).toEqual(Object.keys(arFlat).sort());
    for (const [k, entry] of Object.entries(reviewStrings)) {
      expect(entry.ar, `review ar mismatch for ${k}`).toBe(arFlat[k]);
      expect(entry.reviewed, `expected reviewed=false for ${k}`).toBe(false);
    }
  });

  it("interpolates parameters in both en and ar", async () => {
    expect(t("onboarding.stepCounter", { current: 2, total: 7 })).toBe("Step 2 of 7");
    expect(t("filters.matchedCount", { count: 12 })).toBe("12 matching elements");

    await setLang("ar", { persist: false });
    expect(t("onboarding.stepCounter", { current: 2, total: 7 })).toBe("الخطوة 2 من 7");
    expect(t("filters.matchedCount", { count: 12 })).toBe("12 عنصر مطابق");
  });

  it("formats numbers, areas (m²), currency (AED), and dates in en and ar (Western default + Arabic-Indic option)", async () => {
    // English
    expect(formatNumber(12345.67, { maximumFractionDigits: 2 }, "en", false)).toBe("12,345.67");
    expect(formatArea(125.5, 2, "en", false)).toBe("125.50 m²");
    expect(formatCurrency(1500000, "AED", "en", false)).toBe("AED 1,500,000");
    const enDate = formatDate("2026-04-15T12:00:00Z", { year: "numeric", month: "short", day: "numeric" }, "en", false);
    expect(enDate).toContain("2026");

    // Arabic with default Western digits
    await setLang("ar", { persist: false, arabicIndicDigits: false });
    const arWesternNum = formatNumber(12345, {}, "ar", false);
    expect(arWesternNum).toMatch(/[0-9]/);
    expect(arWesternNum).not.toMatch(/[٠-٩]/);
    expect(formatArea(125.5, 2, "ar", false)).toContain("m²");
    expect(formatCurrency(1500000, "AED", "ar", false)).toContain("AED");

    const arWesternDate = formatDate("2026-04-15T12:00:00Z", { year: "numeric", month: "short", day: "numeric" }, "ar", false);
    expect(arWesternDate).toContain("2026");

    // Arabic with Arabic-Indic digits option enabled
    await setArabicIndicDigits(true, false);
    const arIndicNum = formatNumber(12345, {}, "ar", true);
    expect(arIndicNum).toMatch(/[٠-٩]/);
    expect(formatArea(125.5, 2, "ar", true)).toContain("m²");
    expect(formatCurrency(1500000, "AED", "ar", true)).toContain("AED");
    const arIndicDate = formatDate("2026-04-15T12:00:00Z", { year: "numeric", month: "short", day: "numeric" }, "ar", true);
    expect(arIndicDate).toMatch(/[٠-٩]/);
  });
});
