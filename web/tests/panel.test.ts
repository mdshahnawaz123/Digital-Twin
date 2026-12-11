import { describe, it, expect } from "vitest";
import { groupPsets, generateElementPanelHtml, renderElementPanel, formatPropertyValue } from "../src/panel";
import type { ElementDetail } from "../src/types";

describe("panel: groupPsets and renderElementPanel", () => {
  it("groups and sorts property sets and properties", () => {
    const rawPsets = {
      Pset_SpaceCommon: {
        IsExternal: 0,
        GrossPlannedArea: 65.5,
      },
      MP_Unit: {
        UnitType: "2BR",
        SaleableArea: 78.4,
        Bedrooms: 2,
      },
    };

    const groups = groupPsets(rawPsets);
    expect(groups.length).toBe(2);

    // Alphabetical order of psets: MP_Unit first, then Pset_SpaceCommon
    expect(groups[0].name).toBe("MP_Unit");
    expect(groups[0].properties.map((p) => p.name)).toEqual(["Bedrooms", "SaleableArea", "UnitType"]);
    expect(groups[0].properties.find((p) => p.name === "Bedrooms")?.value).toBe(2);
    expect(groups[0].properties.find((p) => p.name === "UnitType")?.value).toBe("2BR");

    expect(groups[1].name).toBe("Pset_SpaceCommon");
    expect(groups[1].properties.map((p) => p.name)).toEqual(["GrossPlannedArea", "IsExternal"]);
  });

  it("handles null, undefined or empty psets gracefully", () => {
    expect(groupPsets(null)).toEqual([]);
    expect(groupPsets(undefined)).toEqual([]);
    expect(groupPsets({})).toEqual([]);
  });

  describe("generateElementPanelHtml", () => {
    it("renders clear 'not in database' message when element is null or error is provided", () => {
      const html = generateElementPanelHtml(null, { errorMessage: "404 Not Found" });

      expect(html).toContain("Element not in database");
      expect(html).toContain("404 Not Found");
      expect(html).toContain('class="not-in-database"');
    });

    it("renders loading state", () => {
      const html = generateElementPanelHtml(null, { isLoading: true });

      expect(html).toContain("Fetching element data from API...");
    });

    it("renders element details, class, name, GlobalId, storey, and pset groups", () => {
      const element: ElementDetail = {
        id: 42,
        model_id: 1,
        global_id: "2v9Yk$R0T68P_123456789",
        ifc_class: "IfcSpace",
        name: "Apartment 101",
        storey_global_id: "STOREY_LVL_1",
        psets: {
          MP_Unit: {
            UnitType: "2BR",
            Bedrooms: 2,
            SaleableArea: 84.5,
          },
        },
      };

      const html = generateElementPanelHtml(element);

      expect(html).toContain("IfcSpace");
      expect(html).toContain("Apartment 101");
      expect(html).toContain("2v9Yk$R0T68P_123456789");
      expect(html).toContain("STOREY_LVL_1");
      expect(html).toContain("MP_Unit");
      expect(html).toContain("2BR");
      expect(html).toContain("84.5");
      expect(html).toContain('class="guid-value"');

      // Also verify renderElementPanel populates innerHTML
      const mockContainer = { innerHTML: "" };
      renderElementPanel(mockContainer, element);
      expect(mockContainer.innerHTML).toBe(html);
    });

    it("renders separate Live Data section when live_data is present", () => {
      const element: ElementDetail = {
        id: 42,
        model_id: 1,
        global_id: "GUID_U101",
        ifc_class: "IfcSpace",
        name: "Unit 101",
        psets: {},
        live_data: {
          Status: "Available",
          Price_AED: 1200000,
          _source: "sales_A.csv",
          _updated_at: "2026-10-29T12:00:00",
        },
      };

      const html = generateElementPanelHtml(element);
      expect(html).toContain("Live Data");
      expect(html).toContain("sales_A.csv");
      expect(html).toContain("Status");
      expect(html).toContain("Available");
      expect(html).toContain("Price_AED");
      expect(html).toContain("1,200,000");
    });

    it("formats units consistently (Q2: unit labels, fixed decimals, thousands separators, IFC length unit)", () => {
      // areas and volumes: 2 decimals + unit, thousands separators
      expect(formatPropertyValue("Area", 65.5)).toBe("65.50 m²");
      expect(formatPropertyValue("Gross Floor Area", 1234.5)).toBe("1,234.50 m²");
      expect(formatPropertyValue("Volume", 180.25)).toBe("180.25 m³");
      // lengths use the model's IFC length unit (millimetres -> metres), never a guess from the value size
      expect(formatPropertyValue("Perimeter", 10056.63, { lengthToM: 0.001 })).toBe("10.06 m");
      expect(formatPropertyValue("Unconnected Height", 3350, { lengthToM: 0.001 })).toBe("3.35 m");
      expect(formatPropertyValue("Height", 60, { lengthToM: 1 })).toBe("60.00 m");
      expect(formatPropertyValue("Thickness", 30, { lengthToM: 0.001 })).toBe("0.03 m");
      expect(formatPropertyValue("Length", 4.5)).toBe("4.50 m");
      // volumes follow the cube of the length unit
      expect(formatPropertyValue("NetVolume", 2_000_000_000, { lengthToM: 0.001 })).toBe("2.00 m³");
      // counts: 0 decimals with separators; other numbers max 2 decimals
      expect(formatPropertyValue("Bedrooms", 2)).toBe("2");
      expect(formatPropertyValue("Price_AED", 1200000)).toBe("1,200,000");
      expect(formatPropertyValue("Ratio", 0.123456)).toBe("0.12");
      // identifiers and codes are shown unchanged
      expect(formatPropertyValue("Area Scheme Id", 31075)).toBe("31075");
      // rates are not areas: "per area" values are W/m² etc., so no m² is added (seen on a large project IfcSpace energy psets)
      expect(formatPropertyValue("Specified Lighting Load per area", 10.7639)).toBe("10.76");
      expect(formatPropertyValue("Actual Power Load per area", 0)).toBe("0");
      expect(formatPropertyValue("Lighting Power Density", 12.5)).toBe("12.5");
      expect(formatPropertyValue("Area per Person", 28.5714)).toBe("28.57 m²");
      expect(formatPropertyValue("Number", 5205)).toBe("5205");
      expect(formatPropertyValue("Phase Id", 12345)).toBe("12345");
      // text and booleans
      expect(formatPropertyValue("UnitType", "2BR")).toBe("2BR");
      expect(formatPropertyValue("IsExternal", true)).toBe("Yes");
    });

    it("uses the element's IFC units in the panel and a readable message for non-404 errors", () => {
      const html = generateElementPanelHtml({
        id: 1, model_id: 1, global_id: "G1", ifc_class: "IfcSpace", name: "5-205",
        psets: { Dimensions: { Perimeter: 30308.8, Area: 52.884 } },
        length_unit_to_m: 0.001, area_unit_to_m2: 1,
      });
      expect(html).toContain("30.31 m");
      expect(html).toContain("52.88 m²");
      const err = generateElementPanelHtml(null, { errorMessage: "Failed to fetch element: HTTP 500 Internal Server Error" });
      expect(err).toContain("Could not load this element");
      expect(err).not.toContain("Element not in database");
    });
  });
});
