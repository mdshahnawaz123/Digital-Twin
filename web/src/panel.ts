import type { ElementDetail } from "./types";

export interface PsetPropertyItem {
  name: string;
  value: string | number;
}

export interface PsetGroup {
  name: string;
  properties: PsetPropertyItem[];
}

export interface UnitFactors {
  /** Multiply IFC length values by this to get metres (0.001 for a millimetre model). */
  lengthToM?: number;
  /** Multiply IFC area values by this to get m². */
  areaToM2?: number;
}

const NUM_FMT_2 = new Intl.NumberFormat("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const NUM_FMT_INT = new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 });
const NUM_FMT_MAX2 = new Intl.NumberFormat("en-US", { maximumFractionDigits: 2 });

/** Identifiers / codes: shown exactly as stored (no unit, no thousands separators). */
const IDENTIFIER_NAME = /(^|[^a-z])(id|guid|number|no|code|mark|reference|year|phase)([^a-z]|$)|id$/i;
const AREA_NAME = /area/i;
const NOT_AREA = /(scheme|type|id$|\bid\b|count|category|load|density|power|lighting|gain|flow)/i;
/** Rates such as "Lighting Load per area" (W/m²): the unit is not known from the name, so no unit is added. */
const PER_QUANTITY = /\bper\s+(unit\s+)?(area|length|volume)\b/i;
const VOLUME_NAME = /volume/i;
const LENGTH_NAME = /(perimeter|height|length|width|thickness|depth|offset|elevation|span|radius|diameter|distance)/i;

/**
 * Formats a property value with its unit and consistent precision:
 * areas m² (2 decimals), volumes m³ (2 decimals), lengths m (2 decimals, converted with the IFC file's length unit,
 * e.g. millimetres -> metres), counts with 0 decimals; numbers use thousands separators. Identifiers are unchanged.
 */
export function formatPropertyValue(name: string, value: string | number | boolean | null | undefined, units: UnitFactors = {}): string {
  if (value === null || value === undefined || value === "") return "";
  if (typeof value === "boolean") return value ? "Yes" : "No";
  const num = typeof value === "number" ? value : typeof value === "string" && value.trim() !== "" ? Number(value) : NaN;
  if (!Number.isFinite(num)) return String(value);

  const lengthToM = units.lengthToM && units.lengthToM > 0 ? units.lengthToM : 1;
  const areaToM2 = units.areaToM2 && units.areaToM2 > 0 ? units.areaToM2 : 1;

  if (PER_QUANTITY.test(name)) return Number.isInteger(num) ? NUM_FMT_INT.format(num) : NUM_FMT_MAX2.format(num);
  const isArea = AREA_NAME.test(name) && !NOT_AREA.test(name);
  if (IDENTIFIER_NAME.test(name) && !isArea && !LENGTH_NAME.test(name)) return String(value);
  if (isArea) return `${NUM_FMT_2.format(num * areaToM2)} m²`;
  if (VOLUME_NAME.test(name)) return `${NUM_FMT_2.format(num * lengthToM ** 3)} m³`;
  if (LENGTH_NAME.test(name)) return `${NUM_FMT_2.format(num * lengthToM)} m`;
  if (Number.isInteger(num)) return NUM_FMT_INT.format(num);
  return NUM_FMT_MAX2.format(num);
}

/**
 * Groups and sorts property sets from the API element payload.
 */
export function groupPsets(psets: Record<string, Record<string, string | number>> | undefined | null): PsetGroup[] {
  if (!psets || typeof psets !== "object") return [];

  const groups: PsetGroup[] = [];
  const psetNames = Object.keys(psets).sort();

  for (const psetName of psetNames) {
    const propsObj = psets[psetName] || {};
    const propKeys = Object.keys(propsObj).sort();
    const properties: PsetPropertyItem[] = [];

    for (const key of propKeys) {
      properties.push({
        name: key,
        value: propsObj[key],
      });
    }

    groups.push({
      name: psetName,
      properties,
    });
  }

  return groups;
}

/**
 * Generates the element information panel HTML.
 */
export function generateElementPanelHtml(
  element: ElementDetail | null,
  options?: {
    isLoading?: boolean;
    errorMessage?: string | null;
  }
): string {
  if (options?.isLoading) {
    return `
      <div class="panel-section">
        <div class="panel-loading" style="padding: 16px; color: #94a3b8;">Fetching element data from API...</div>
      </div>
    `;
  }

  if (options?.errorMessage && !/404|not found/i.test(options.errorMessage)) {
    return `
      <div class="panel-section">
        <div class="panel-title" style="font-size: 16px; font-weight: 600; margin-bottom: 12px; color: #fff;">Element Information</div>
        <div class="panel-error" style="color: #fca5a5; padding: 12px; background: rgba(239, 68, 68, 0.1); border-radius: 6px; border: 1px solid rgba(239, 68, 68, 0.3);">
          ⚠️ Could not load this element's data. ${escapeHtml(options.errorMessage)}
        </div>
      </div>
    `;
  }

  if (options?.errorMessage) {
    const detail = options?.errorMessage ? ` (${options.errorMessage})` : "";
    return `
      <div class="panel-section">
        <div class="panel-title" style="font-size: 16px; font-weight: 600; margin-bottom: 12px; color: #fff;">Element Information</div>
        <div class="not-in-database" style="color: #ef4444; padding: 12px; background: rgba(239, 68, 68, 0.1); border-radius: 6px; border: 1px solid rgba(239, 68, 68, 0.3);">
          ⚠️ Element not in database${escapeHtml(detail)}
        </div>
      </div>
    `;
  }

  if (!element) {
    return `
      <div class="panel-section">
        <div class="panel-title" style="font-size: 16px; font-weight: 600; margin-bottom: 12px; color: #fff;">Element Information</div>
        <div class="empty-panel-prompt" style="color: #94a3b8; font-size: 13px; line-height: 1.5; padding: 8px 0;">
          Click any building, storey, or unit in the 3D view to inspect its properties.
        </div>
      </div>
    `;
  }

  const psetGroups = groupPsets(element.psets);
  const units: UnitFactors = { lengthToM: element.length_unit_to_m ?? 1, areaToM2: element.area_unit_to_m2 ?? 1 };

  let psetsHtml = "";
  if (psetGroups.length === 0) {
    psetsHtml = `<div class="empty-psets" style="color: #888; font-size: 12px; padding: 8px 0;">No property sets attached.</div>`;
  } else {
    psetsHtml = psetGroups
      .map((group) => {
        const rows = group.properties
          .map(
            (p) => `
            <div class="prop-row" style="display: flex; justify-content: space-between; padding: 4px 0; border-bottom: 1px solid #2a2a2a; font-size: 13px;">
              <span class="prop-name" style="color: #a3a3a3;">${escapeHtml(p.name)}</span>
              <span class="prop-value" style="color: #fafafa; font-weight: 500; text-align: right;">${escapeHtml(formatPropertyValue(p.name, p.value, units))}</span>
            </div>`
          )
          .join("");

        return `
          <details class="pset-group" open style="margin-bottom: 10px; background: #222; border-radius: 6px; padding: 8px 10px; border: 1px solid #333;">
            <summary class="pset-title" style="cursor: pointer; font-weight: 600; color: #60a5fa; outline: none; user-select: none;">
              ${escapeHtml(group.name)} <span style="font-size: 11px; color: #888;">(${group.properties.length})</span>
            </summary>
            <div class="pset-content" style="margin-top: 8px;">
              ${rows}
            </div>
          </details>
        `;
      })
      .join("");
  }

  let liveDataHtml = "";
  if (element.live_data && Object.keys(element.live_data).length > 0) {
    const liveSource = element.live_data["_source"] || "Imported";
    const liveUpdatedAt = element.live_data["_updated_at"] || "";
    const liveFields = Object.keys(element.live_data)
      .filter((k) => !k.startsWith("_"))
      .sort();

    if (liveFields.length > 0) {
      const rows = liveFields
        .map(
          (field) => `
          <div class="prop-row live-prop-row" style="display: flex; justify-content: space-between; padding: 4px 0; border-bottom: 1px solid #1e3a5f; font-size: 13px;">
            <span class="prop-name" style="color: #93c5fd;">${escapeHtml(field)}</span>
            <span class="prop-value" style="color: #67e8f9; font-weight: 600; text-align: right;">${escapeHtml(formatPropertyValue(field, element.live_data![field]))}</span>
          </div>`
        )
        .join("");

      liveDataHtml = `
        <div class="live-data-section" style="margin-top: 16px;">
          <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px;">
            <div style="font-size: 13px; font-weight: 600; color: #38bdf8; text-transform: uppercase; letter-spacing: 0.5px;">
              Live Data
            </div>
            <div style="font-size: 10px; background: rgba(56, 189, 248, 0.15); color: #38bdf8; border: 1px solid rgba(56, 189, 248, 0.3); border-radius: 4px; padding: 2px 6px;">
              ${escapeHtml(liveSource)}
            </div>
          </div>
          <div style="background: #0f172a; border-radius: 6px; padding: 8px 10px; border: 1px solid #1e293b;">
            ${rows}
            ${
              liveUpdatedAt
                ? `<div style="font-size: 10px; color: #64748b; margin-top: 6px; text-align: right;">Updated: ${escapeHtml(liveUpdatedAt)}</div>`
                : ""
            }
          </div>
        </div>
      `;
    }
  }

  return `
    <div class="panel-section">
      <div class="panel-title" style="font-size: 16px; font-weight: 600; margin-bottom: 12px; color: #fff;">
        Element Details
      </div>

      <div class="element-header" style="background: #1e293b; padding: 12px; border-radius: 6px; margin-bottom: 16px; border: 1px solid #334155;">
        <div class="element-class class-badge" style="font-size: 15px; font-weight: 700; color: #38bdf8;">
          ${escapeHtml(element.ifc_class || element.ifc_type || "")}
        </div>
        <div class="element-name" style="font-size: 13px; color: #e2e8f0; margin-top: 2px;">
          ${escapeHtml(element.name || "(Unnamed)")}
        </div>
        <div class="element-guid" style="font-size: 11px; color: #94a3b8; margin-top: 6px; font-family: monospace; word-break: break-all;">
          GlobalId: <span class="guid-value">${escapeHtml(element.global_id)}</span>
        </div>
        ${
          element.storey_global_id
            ? `<div class="element-storey" style="font-size: 11px; color: #cbd5e1; margin-top: 4px;">
                 Storey: <span title="${escapeHtml(element.storey_global_id)}">${escapeHtml(element.storey || element.storey_global_id)}</span>
               </div>`
            : ""
        }
      </div>

      <div class="psets-section">
        <div style="font-size: 13px; font-weight: 600; color: #94a3b8; text-transform: uppercase; letter-spacing: 0.5px; margin-bottom: 8px;">
          Property Sets
        </div>
        ${psetsHtml}
      </div>

      ${liveDataHtml}
    </div>
  `;
}

/**
 * Updates the given container with rendered element panel.
 */
export function renderElementPanel(
  container: { innerHTML: string },
  element: ElementDetail | null,
  options?: {
    isLoading?: boolean;
    errorMessage?: string | null;
  }
): void {
  container.innerHTML = generateElementPanelHtml(element, options);
}

function escapeHtml(str: string | number | undefined | null): string {
  if (str === null || str === undefined) return "";
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#039;");
}
