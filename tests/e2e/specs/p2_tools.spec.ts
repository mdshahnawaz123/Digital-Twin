import { test, expect } from "@playwright/test";
import { BASE, FIXTURE_PROJECT_ID, FIXTURE_MODEL_COUNT } from "../helpers/env";
import { clickToolbar, openMenuFor } from "../helpers/ui";

test.describe("Phase 2 Navigation and Measurement Tools", () => {
  test.setTimeout(120000);

  test.beforeEach(async ({ page }) => {
    await page.goto(`${BASE}/?test=1&project=${FIXTURE_PROJECT_ID}`, { waitUntil: "domcontentloaded" });
    // Wait until all models are loaded, fitted and ready
    await page.waitForFunction((n) => {
      const mt = (window as any).__mt;
      const pill = document.getElementById("status-pill");
      return (mt && typeof mt.loadedModelCount === "number" && mt.loadedModelCount >= n && mt.lastLoadProfile) ||
             (pill && pill.textContent?.includes("All masterplan models ready"));
    }, FIXTURE_MODEL_COUNT, { timeout: 45000 });
  });

  test("1. Buildings Overview list displays metadata and Fly To animates camera", async ({ page }) => {
    const buildingsBtn = page.locator("#toggle-buildings-btn");
    await openMenuFor(page, "#toggle-buildings-btn");
    await expect(buildingsBtn).toBeVisible();
    await openMenuFor(page, "#toggle-buildings-btn");
    await buildingsBtn.click();

    const buildingsModal = page.locator("#buildings-modal");
    await expect(buildingsModal).toBeVisible();

    const tableBody = page.locator("#buildings-table-body");
    await expect(tableBody).toBeVisible();

    // Verify row content contains building metadata
    const firstRow = tableBody.locator("tr").first();
    await expect(firstRow).toBeVisible();
    await expect(firstRow).toContainText("Building");
    await expect(firstRow).toContainText("levels");
    await expect(firstRow).toContainText("m²");

    // Click Fly To
    const flyBtn = firstRow.locator("button", { hasText: "Fly To" });
    await expect(flyBtn).toBeVisible();
    await flyBtn.click();

    // Modal should close and camera should focus
    await expect(buildingsModal).toBeHidden();
  });

  test("2. Section clipping plane and plan view at level cut geometry", async ({ page }) => {
    // 1. Get initial pixel color at center of viewport
    const beforeColor = await page.evaluate(() => {
      const mt = (window as any).__mt;
      const w = window.innerWidth;
      const h = window.innerHeight;
      return mt.getCanvasPixelColor(Math.floor(w / 2), Math.floor(h / 2));
    });

    // 2. Open section tool and enable horizontal section plane at 1.0 m
    const sectionBtn = page.locator("#toggle-section-btn");
    await openMenuFor(page, "#toggle-section-btn");
    await expect(sectionBtn).toBeVisible();
    await openMenuFor(page, "#toggle-section-btn");
    await sectionBtn.click();

    const sectionModal = page.locator("#section-modal");
    await expect(sectionModal).toBeVisible();

    // Select horizontal radio
    const horizRadio = page.locator('input[name="section-plane-mode"][value="horizontal"]');
    await horizRadio.check();

    // Verify section plane is active in viewer hook
    const planeState = await page.evaluate(() => {
      const mt = (window as any).__mt;
      return mt.getSectionPlane();
    });
    expect(planeState).not.toBeNull();
    expect(planeState.enabled).toBe(true);
    expect(planeState.normal.y).toBe(-1);

    // 3. Test Plan View at Level
    await page.evaluate(async () => {
      const mt = (window as any).__mt;
      await mt.planViewAtLevel(1, 0.0);
    });

    const planPlane = await page.evaluate(() => {
      const mt = (window as any).__mt;
      return mt.getSectionPlane();
    });
    expect(planPlane.enabled).toBe(true);
    // Cut elevation: storey (0.0) + placeY (0.0) + 1.2 = 1.2m
    expect(planPlane.point.y).toBeCloseTo(1.2, 1);

    // 4. Reset clipping
    await page.evaluate(() => {
      const mt = (window as any).__mt;
      mt.setSectionPlane("off");
    });
    const offState = await page.evaluate(() => {
      const mt = (window as any).__mt;
      return mt.getSectionPlane();
    });
    expect(offState).toBeNull();
  });

  test("3. Measurement math and UI tool readout", async ({ page }) => {
    // 1. Verify 3D distance and height diff math via viewer hook
    const distResult = await page.evaluate(() => {
      const mt = (window as any).__mt;
      return mt.measureDistance({ x: 0, y: 0, z: 0 }, { x: 3, y: 4, z: 0 });
    });
    expect(distResult.distanceM).toBe(5.0);
    expect(distResult.heightDiffM).toBe(4.0);

    // 2. Verify 3D polygon area math via viewer hook (10m x 20m rectangle = 200m²)
    const areaResult = await page.evaluate(() => {
      const mt = (window as any).__mt;
      return mt.measureArea([
        { x: 0, y: 0, z: 0 },
        { x: 10, y: 0, z: 0 },
        { x: 10, y: 0, z: 20 },
        { x: 0, y: 0, z: 20 },
      ]);
    });
    expect(areaResult).toBe(200.0);

    // 3. Test UI Measure panel
    const measureBtn = page.locator("#toggle-measure-btn");
    await openMenuFor(page, "#toggle-measure-btn");
    await expect(measureBtn).toBeVisible();
    await openMenuFor(page, "#toggle-measure-btn");
    await measureBtn.click();

    const measureModal = page.locator("#measure-modal");
    await expect(measureModal).toBeVisible();

    const distBtn = page.locator("#measure-mode-dist");
    await distBtn.click();
    await expect(distBtn).toHaveClass(/app-btn-primary/);

    const areaBtn = page.locator("#measure-mode-area");
    await areaBtn.click();
    await expect(areaBtn).toHaveClass(/app-btn-primary/);

    const clearBtn = page.locator("#measure-clear-btn");
    await clearBtn.click();

    const closeBtn = page.locator("#close-measure-btn");
    await closeBtn.click();
    await expect(measureModal).toBeHidden();
  });

  test("4. Viewpoint save, restore (camera within tolerance), and URL shareable link", async ({ page }) => {
    // 1. Move camera to a known distinct position
    await page.evaluate(async () => {
      const v = (window as any).__viewerInstance;
      await v.world.camera.controls.setLookAt(55.0, 18.0, -35.0, 0.0, 2.0, 0.0, false);
      v.setSectionPlane("horizontal", 4.5);
    });

    const originalPos = await page.evaluate(() => {
      const mt = (window as any).__mt;
      return mt.getCameraPosition();
    });

    // 2. Open viewpoints modal and save view
    const vpBtn = page.locator("#toggle-viewpoints-btn");
    await openMenuFor(page, "#toggle-viewpoints-btn");
    await expect(vpBtn).toBeVisible();
    await openMenuFor(page, "#toggle-viewpoints-btn");
    await vpBtn.click();

    const vpModal = page.locator("#viewpoints-modal");
    await expect(vpModal).toBeVisible();

    const vpNameInput = page.locator("#new-viewpoint-name");
    const testVpName = `Test View ${Date.now()}`;
    await vpNameInput.fill(testVpName);

    const saveBtn = page.locator("#save-current-view-btn");
    await saveBtn.click();

    // 3. Verify item appears in table
    const tableBody = page.locator("#viewpoints-table-body");
    const vpRow = tableBody.locator("tr", { hasText: testVpName });
    await expect(vpRow).toBeVisible({ timeout: 10000 });

    // 4. Change camera position to top view (away from saved view)
    await page.evaluate(async () => {
      const mt = (window as any).__mt;
      await mt.setTopView();
      mt.setSectionPlane("off");
    });

    const changedPos = await page.evaluate(() => {
      const mt = (window as any).__mt;
      return mt.getCameraPosition();
    });
    // Verify camera moved away
    const dMove = Math.hypot(
      changedPos.x - originalPos.x,
      changedPos.y - originalPos.y,
      changedPos.z - originalPos.z
    );
    expect(dMove).toBeGreaterThan(5.0);

    // 5. Click "Apply" in table row
    const applyBtn = vpRow.locator("button", { hasText: "Apply" });
    await applyBtn.click();
    await expect(vpModal).toBeHidden();

    // 6. Assert restored camera position is within 0.5m tolerance
    const restoredPos = await page.evaluate(() => {
      const mt = (window as any).__mt;
      return mt.getCameraPosition();
    });
    const dRestore = Math.hypot(
      restoredPos.x - originalPos.x,
      restoredPos.y - originalPos.y,
      restoredPos.z - originalPos.z
    );
    expect(dRestore).toBeLessThan(0.5);

    // Assert section plane is restored
    const restoredPlane = await page.evaluate(() => {
      const mt = (window as any).__mt;
      return mt.getSectionPlane();
    });
    expect(restoredPlane).not.toBeNull();
    expect(restoredPlane.enabled).toBe(true);
    expect(restoredPlane.point.y).toBeCloseTo(4.5, 1);

    // 7. Clean up: reopen modal and delete test viewpoint
    await openMenuFor(page, "#toggle-viewpoints-btn");
    await vpBtn.click();
    await expect(vpModal).toBeVisible();
    const delBtn = vpRow.locator('button[data-vp-del]');
    page.once("dialog", (dialog) => dialog.accept());
    await delBtn.click();
    await expect(tableBody.locator("tr", { hasText: testVpName })).toBeHidden({ timeout: 5000 });
  });

  test("5. 2D Ortho projection toggle, Vertex Snap in Measure, and Section 2D CAD (.dxf) export work", async ({ page }) => {
    // 1. Check initial camera projection is Perspective and toggle to Orthographic via View menu button
    const initialProj = await page.evaluate(() => (window as any).__mt.getCameraProjection());
    expect(initialProj).toBe("Perspective");

    await openMenuFor(page, "#toggle-ortho-btn");
    const toggleOrthoBtn = page.locator("#toggle-ortho-btn");
    await expect(toggleOrthoBtn).toBeVisible();
    await toggleOrthoBtn.click();

    const orthoProj = await page.evaluate(() => (window as any).__mt.getCameraProjection());
    expect(orthoProj).toBe("Orthographic");

    // Toggle back to Perspective via hook
    const restoredProj = await page.evaluate(() => (window as any).__mt.toggleCameraProjection());
    expect(restoredProj).toBe("Perspective");

    // 2. Open Measure tool and verify Vertex Snap toggle button
    await openMenuFor(page, "#toggle-measure-btn");
    await page.locator("#toggle-measure-btn").click();
    const measureSnapBtn = page.locator("#measure-snap-btn");
    await expect(measureSnapBtn).toBeVisible();
    await expect(measureSnapBtn).toContainText("Vertex Snap: ON");
    expect(await page.evaluate(() => (window as any).__mt.isVertexSnapEnabled())).toBe(true);

    await measureSnapBtn.click();
    await expect(measureSnapBtn).toContainText("Vertex Snap: OFF");
    expect(await page.evaluate(() => (window as any).__mt.isVertexSnapEnabled())).toBe(false);

    await measureSnapBtn.click();
    expect(await page.evaluate(() => (window as any).__mt.isVertexSnapEnabled())).toBe(true);
    await page.locator("#close-measure-btn").click();

    // 3. Open Section tool, verify 2D Ortho & Export 2D CAD (.dxf) buttons, and export DXF string
    await openMenuFor(page, "#toggle-section-btn");
    await page.locator("#toggle-section-btn").click();
    await expect(page.locator("#section-ortho-btn")).toBeVisible();
    await expect(page.locator("#export-section-dxf-btn")).toBeVisible();

    const dxfContent = await page.evaluate(async () => {
      return await (window as any).__mt.exportSectionDxf();
    });
    expect(typeof dxfContent).toBe("string");
    expect(dxfContent.length).toBeGreaterThan(20);
    expect(dxfContent).toContain("SECTION");
    expect(dxfContent).toContain("ENTITIES");
    expect(dxfContent).toContain("EOF");
    await page.locator("#close-section-btn").click();

    // 4. Verify Architectural Studio Look toggle
    await openMenuFor(page, "#toggle-studio-look-btn");
    const studioBtn = page.locator("#toggle-studio-look-btn");
    await expect(studioBtn).toBeVisible();
    await studioBtn.click();
    expect(await page.evaluate(() => (window as any).__mt.isStudioLookEnabled())).toBe(true);
    expect(await page.evaluate(() => (window as any).__mt.toggleStudioLook())).toBe(false);

    // 5. Verify Persona Switcher Bar and Stand on Balcony + 3D Solar Path Arc
    await expect(page.locator("#persona-switcher-bar")).toBeVisible();
    await page.locator("#persona-btn-board").click();
    expect(await page.evaluate(() => (window as any).__mt.getActivePersona())).toBe("board");
    await expect(page.locator("#persona-quick-actions")).toBeVisible();
    await page.locator("#persona-btn-all").click();
    expect(await page.evaluate(() => (window as any).__mt.getActivePersona())).toBe("all");

    const balconyRes = await page.evaluate(async () => {
      return await (window as any).__mt.standOnUnitBalcony({
        unit_key: "Unit 101",
        building: "Building A",
        storey: "Level 1",
        unit_type: "2 Bed",
        internal_area: 80,
        balcony_area: 10,
        total_area: 90,
        status: "available",
        key_source: "model-explicit",
        member_element_guids: [],
      });
    });
    expect(balconyRes.solarArcPoints).toBeGreaterThan(5);
    expect(typeof balconyRes.eye.y).toBe("number");

    // 6. Verify 3D Curtain Wipe Slider, Scene Clash Detector, and 4-Slide Board Presentation Deck
    const clashScan = await page.evaluate(() => (window as any).__mt.detectSceneClashes());
    expect(clashScan.modelsChecked).toBeGreaterThanOrEqual(4);

    await page.evaluate(() => (window as any).__mt.setCurtainSlider(true, 0.4));
    await expect(page.locator("#curtain-slider-overlay")).toBeVisible();
    expect((await page.evaluate(() => (window as any).__mt.getCurtainSlider())).splitRatio).toBeCloseTo(0.4, 2);
    await page.evaluate(() => (window as any).__mt.setCurtainSlider(false, 0.5));
    await expect(page.locator("#curtain-slider-overlay")).toBeHidden();

    await page.evaluate(() => (window as any).__mt.setBoardSlide(2));
    await expect(page.locator("#board-deck-overlay")).toBeVisible();
    await expect(page.locator("#board-deck-body")).toContainText("Embodied Carbon", { timeout: 10000 });

    await page.evaluate(() => (window as any).__mt.setBoardSlide(4));
    await expect(page.locator("#board-deck-body")).toContainText("Value-Engineering", { timeout: 10000 });

    await page.evaluate(() => (window as any).__mt.setBoardSlide(5));
    await expect(page.locator("#board-deck-body")).toContainText("Operations data: not connected", { timeout: 10000 });   // reviewed 2026-11-17: no invented BMS figures

    await page.evaluate(() => (window as any).__mt.setBoardSlide(null));
    await expect(page.locator("#board-deck-overlay")).toBeHidden();

    const privacyRes = await page.evaluate(async () => {
      return await (window as any).__mt.analyzeUnitPrivacyAndViews({
        unit_key: "Unit 101",
        building: "Building A",
        storey: "Level 1",
        unit_type: "2 Bed",
        internal_area: 80,
        balcony_area: 10,
        total_area: 90,
        status: "available",
        key_source: "model-explicit",
        member_element_guids: [],
      });
    });
    expect(privacyRes.raysCast).toBe(9);
    expect(typeof privacyRes.openSkyPct).toBe("number");

    const opsRes = await page.evaluate(async () => {
      const on = await (window as any).__mt.applyOperationsHeatmap(true);
      await (window as any).__mt.applyOperationsHeatmap(false);
      return on;
    });
    // no BMS data source: nothing is coloured and the reason is given (reviewed 2026-11-17)
    expect(opsRes.enabled).toBe(false);
    expect(opsRes.modelsColoured).toBe(0);
    expect(opsRes.reason).toContain("BMS");
  });
});
