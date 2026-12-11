/**
 * G1: "Export for GIS / ArcGIS" (Data menu). Builds the package on the local server and downloads it:
 * IFC files + .prj/.wld3 (ArcGIS Pro "Add Data" places the 3D building) and masterplan.gpkg (buildings, storeys, units,
 * rooms as 3D polygons in the chosen EPSG). Editors and admins only; prices only if the role may see them and the box is ticked.
 */
import { apiErrorMessage, getAuthHeaders } from "./api";

export function setupGisExport(getProjectId: () => number | null, getRole: () => string | null, authEnabled: () => boolean) {
  const btn = document.getElementById("export-gis-btn") as HTMLButtonElement | null;
  const modal = document.getElementById("gis-modal") as HTMLDivElement | null;
  if (!btn || !modal) return;
  const epsg = document.getElementById("gis-epsg-input") as HTMLInputElement;
  const ifc = document.getElementById("gis-include-ifc") as HTMLInputElement;
  const prices = document.getElementById("gis-include-prices") as HTMLInputElement;
  const pricesRow = document.getElementById("gis-prices-row") as HTMLElement;
  const go = document.getElementById("gis-download-btn") as HTMLButtonElement;
  const status = document.getElementById("gis-status") as HTMLElement;
  const close = () => (modal.style.display = "none");

  const refreshRole = () => {
    const viewer = authEnabled() && getRole() === "viewer";
    btn.style.display = viewer ? "none" : "";
    pricesRow.style.display = viewer ? "none" : "";
    if (viewer) prices.checked = false;
  };
  refreshRole();

  btn.addEventListener("click", () => {
    refreshRole();
    status.textContent = "";
    modal.style.display = "flex";
  });
  document.getElementById("close-gis-btn")?.addEventListener("click", close);
  modal.addEventListener("click", (e) => { if (e.target === modal) close(); });

  go.addEventListener("click", async () => {
    const pid = getProjectId();
    const code = parseInt(epsg.value, 10);
    if (!pid) { status.textContent = "Select a project first."; return; }
    if (!Number.isFinite(code) || code <= 0) { status.textContent = "Enter an EPSG code, e.g. 3997 (Dubai Local TM)."; return; }
    go.disabled = true;
    status.textContent = "Building the GIS package… (large projects can take a few minutes the first time)";
    try {
      const q = new URLSearchParams({ epsg: String(code), include_ifc: String(ifc.checked), include_prices: String(prices.checked) });
      const res = await fetch(`/api/projects/${pid}/export/gis?${q}`, { method: "POST", headers: getAuthHeaders() });
      if (!res.ok) { status.textContent = await apiErrorMessage(res, "GIS export failed"); return; }
      const cd = res.headers.get("content-disposition") || "";
      const m = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(cd);
      const name = m ? decodeURIComponent(m[1]) : `project_${pid}_GIS_EPSG${code}.zip`;
      const url = URL.createObjectURL(await res.blob());
      const a = document.createElement("a");
      a.href = url;
      a.download = name;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 10_000);
      status.textContent = `Downloaded ${name}. Open README.txt inside for the ArcGIS Pro steps.`;
    } catch (e) {
      status.textContent = `GIS export failed: ${(e as Error).message}`;
    } finally {
      go.disabled = false;
    }
  });
}
