import { describe, it, expect } from "vitest";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const viewerTsPath = path.resolve(__dirname, "../src/viewer.ts");

function extractMethodBody(source: string, methodName: string): string {
  let startIdx = source.indexOf(`async ${methodName}(`);
  if (startIdx === -1) startIdx = source.indexOf(`public ${methodName}(`);
  if (startIdx === -1) return "";
  const openBrace = source.indexOf("{", startIdx);
  if (openBrace === -1) return "";
  let depth = 1;
  let idx = openBrace + 1;
  while (depth > 0 && idx < source.length) {
    if (source[idx] === "{") depth++;
    else if (source[idx] === "}") depth--;
    idx++;
  }
  return source.slice(openBrace + 1, idx - 1);
}

describe("STEP 2B Viewer Audit: No test-hook branches in picking", () => {
  const viewerSource = fs.readFileSync(viewerTsPath, "utf-8");

  it("must NOT contain lastTargetedGlobalId anywhere in viewer.ts", () => {
    expect(viewerSource).not.toContain("lastTargetedGlobalId");
  });

  it("handleClick and handleHover must not reference test hook or overrides", () => {
    const handleClickBody = extractMethodBody(viewerSource, "handleClick");
    expect(handleClickBody).toBeTruthy();

    // Assert no hook references or test-only overrides in handleClick
    expect(handleClickBody).not.toContain("__mt");
    expect(handleClickBody).not.toContain("hook");
    expect(handleClickBody).not.toContain("targetPos");
    expect(handleClickBody).not.toContain("getElementScreenPosition");

    const handleHoverBody = extractMethodBody(viewerSource, "handleHover");
    expect(handleHoverBody).toBeTruthy();

    // Assert no hook references in handleHover
    expect(handleHoverBody).not.toContain("__mt");
    expect(handleHoverBody).not.toContain("hook");
    expect(handleHoverBody).not.toContain("targetPos");
  });

  it("selection must derive purely from raycast result", () => {
    const handleClickBody = extractMethodBody(viewerSource, "handleClick");
    expect(handleClickBody).toBeTruthy();

    expect(handleClickBody).toContain("this.fragments.raycast");
    expect(handleClickBody).toContain("getGuidsByLocalIds");
    expect(handleClickBody).toContain("this.selectedItem =");
  });

  it("flyToModel and flyToNode use getModelWorldBox without double-applying matrixWorld", () => {
    const flyToModelBody = extractMethodBody(viewerSource, "flyToModel");
    expect(flyToModelBody).toBeTruthy();
    expect(flyToModelBody).toContain("this.getModelWorldBox(info)");
    expect(flyToModelBody).not.toContain("applyMatrix4(info.model.object.matrixWorld)");
    expect(flyToModelBody).toContain("this.ensureCameraFarForBox(box)");

    const flyToNodeBody = extractMethodBody(viewerSource, "flyToNode");
    expect(flyToNodeBody).toBeTruthy();
    expect(flyToNodeBody).toContain("this.getModelWorldBox(info)");
    expect(flyToNodeBody).toContain("this.ensureCameraFarForBox(box)");
  });

  it("wires OrthoPerspectiveCamera, FastModelPickers, VertexPicker, and TechnicalDrawings DXF export", () => {
    expect(viewerSource).toContain("new OBC.OrthoPerspectiveCamera(this.components)");
    expect(viewerSource).toContain("this.components.get(OBC.FastModelPickers)");
    expect(viewerSource).toContain("this.components.get(OBC.VertexPicker)");

    const exportDxfBody = extractMethodBody(viewerSource, "exportSectionDxf");
    expect(exportDxfBody).toBeTruthy();
    expect(exportDxfBody).toContain("OBC.TechnicalDrawings");
    expect(exportDxfBody).toContain("OBC.DxfManager");
  });

  it("implements standOnUnitBalcony, setStudioLookEnabled, and setActivePersona", () => {
    const balconyBody = extractMethodBody(viewerSource, "standOnUnitBalcony");
    expect(balconyBody).toBeTruthy();
    expect(balconyBody).toContain("sunPosition");
    expect(balconyBody).toContain("this.solarArcGroup");

    const studioBody = extractMethodBody(viewerSource, "setStudioLookEnabled");
    expect(studioBody).toBeTruthy();
    expect(studioBody).toContain("ACESFilmicToneMapping");

    const personaBody = extractMethodBody(viewerSource, "setActivePersona");
    expect(personaBody).toBeTruthy();
    expect(personaBody).toContain("mt-persona-change");

    const clashBody = extractMethodBody(viewerSource, "detectSceneClashes");
    expect(clashBody).toBeTruthy();
    expect(clashBody).toContain("intersectsBox");

    const curtainBody = extractMethodBody(viewerSource, "setCurtainSlider");
    expect(curtainBody).toBeTruthy();
    expect(curtainBody).toContain("mt-curtain-change");

    const boardSlideBody = extractMethodBody(viewerSource, "setBoardSlide");
    expect(boardSlideBody).toBeTruthy();
    expect(boardSlideBody).toContain("mt-board-slide");

    // Reviewed 2026-11-17: fabricated tools removed (egress lines from bounding-box corners, a walk to fixed
    // coordinates, a 4D "simulation" with fixed progress). They must not come back without real data behind them.
    for (const gone of ["drawFireEgressPaths", "walkPedestrianPath", "apply4DPhasingSimulation"]) {
      expect(extractMethodBody(viewerSource, gone)).toBeFalsy();
    }

    const privacyBody = extractMethodBody(viewerSource, "analyzeUnitPrivacyAndViews");
    expect(privacyBody).toBeTruthy();
    expect(privacyBody).toContain("this.privacyConeGroup");

    const opsBody = extractMethodBody(viewerSource, "applyOperationsHeatmap");
    expect(opsBody).toBeTruthy();
    expect(opsBody).not.toContain("Optimal EUI");   // no BMS data: nothing is coloured or labelled
    expect(opsBody).toContain("No operational (BMS) data source");

    const landBody = extractMethodBody(viewerSource, "applyLandscapeMicroclimate");
    expect(landBody).toBeTruthy();
    expect(landBody).toContain("thermalMap");

  });
});
