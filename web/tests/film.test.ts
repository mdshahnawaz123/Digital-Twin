import { describe, expect, it } from "vitest";
import { formatFilmCaption, lastDayOfMonth, monthRange } from "../src/film";

describe("T-012 4D + 5D Construction Film unit tests", () => {
  describe("monthRange", () => {
    it("generates inclusive month list for same year", () => {
      const months = monthRange("2026-01", "2026-04");
      expect(months).toEqual(["2026-01", "2026-02", "2026-03", "2026-04"]);
    });

    it("handles year boundary transitions cleanly", () => {
      const months = monthRange("2026-11", "2027-02");
      expect(months).toEqual(["2026-11", "2026-12", "2027-01", "2027-02"]);
    });

    it("handles single month range", () => {
      const months = monthRange("2027-06", "2027-06");
      expect(months).toEqual(["2027-06"]);
    });

    it("returns empty array for invalid inputs", () => {
      expect(monthRange("", "")).toEqual([]);
      expect(monthRange("invalid", "2027-01")).toEqual([]);
    });
  });

  describe("lastDayOfMonth", () => {
    it("calculates last day for 31-day months", () => {
      expect(lastDayOfMonth("2026-01")).toBe("2026-01-31");
      expect(lastDayOfMonth("2026-03")).toBe("2026-03-31");
      expect(lastDayOfMonth("2026-12")).toBe("2026-12-31");
    });

    it("calculates last day for 30-day months", () => {
      expect(lastDayOfMonth("2026-04")).toBe("2026-04-30");
      expect(lastDayOfMonth("2026-06")).toBe("2026-06-30");
      expect(lastDayOfMonth("2026-09")).toBe("2026-09-30");
    });

    it("calculates leap and non-leap February", () => {
      expect(lastDayOfMonth("2025-02")).toBe("2025-02-28");
      expect(lastDayOfMonth("2024-02")).toBe("2024-02-29");
    });
  });

  describe("formatFilmCaption", () => {
    it("formats caption with planned and actual progress percentages", () => {
      const cap = formatFilmCaption(
        "2027-03",
        { planned_pct: 45.2, actual_pct: 38.0 },
        "planned",
        null,
        "Dubai Hills Masterplan"
      );
      expect(cap.main).toBe("2027-03 · Planned 45.2% · Actual 38.0%");
      expect(cap.sub).toBe("Dubai Hills Masterplan");
    });

    it("includes cumulative cost for editor/admin when cost is available", () => {
      const cap = formatFilmCaption(
        "2027-03",
        { planned_pct: 50.0, actual_pct: 48.5 },
        "actual",
        { amount: 15500000, currency: "AED" },
        "Dubai Hills Masterplan"
      );
      expect(cap.main).toBe("2027-03 · Planned 50.0% · Actual 48.5%");
      expect(cap.sub).toBe("Cumulative Cost: AED 15,500,000");
    });

    it("masks cost for viewers (no cost info, no prices in subtitle)", () => {
      const cap = formatFilmCaption(
        "2027-03",
        { planned_pct: 50.0, actual_pct: 48.5 },
        "actual",
        null, // viewer gets 403 on /cost/cashflow
        "Dubai Hills Masterplan"
      );
      expect(cap.main).toBe("2027-03 · Planned 50.0% · Actual 48.5%");
      expect(cap.sub).toBe("Dubai Hills Masterplan");
      expect(cap.sub.toLowerCase()).not.toContain("cost");
      expect(cap.sub).not.toContain("AED");
    });
  });
});
