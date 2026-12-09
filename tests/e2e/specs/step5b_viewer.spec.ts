import { test, expect } from "@playwright/test";
import path from "node:path";
import fs from "node:fs";

test.describe("Step 5B Viewer Trial & Visual Verification", () => {
  test.setTimeout(480000);

  test("Load 17 models, verify pixels > 5% non-bg, isolate 6115, top view, space selection", async ({ page }) => {
    const screensDir = path.resolve(__dirname, "../../../docs/reports/screenshots");
    if (!fs.existsSync(screensDir)) {
      fs.mkdirSync(screensDir, { recursive: true });
    }

    // Helper to calculate non-background pixel percentage
    const measureNonBgPixels = async () => {
      return await page.evaluate(() => {
        const canvas = document.querySelector("#viewer-container canvas") as HTMLCanvasElement;
        if (!canvas) return 0;
        const gl = (canvas.getContext("webgl2") ||
          canvas.getContext("webgl")) as WebGLRenderingContext | null;
        if (!gl) return 0;
        const w = canvas.width;
        const h = canvas.height;
        const pixels = new Uint8Array(w * h * 4);
        gl.readPixels(0, 0, w, h, gl.RGBA, gl.UNSIGNED_BYTE, pixels);

        let nonBgCount = 0;
        const total = w * h;
        // Background color is #13171f -> r: 19, g: 23, b: 31
        for (let i = 0; i < pixels.length; i += 4) {
          const r = pixels[i];
          const g = pixels[i + 1];
          const b = pixels[i + 2];
          if (Math.abs(r - 19) > 15 || Math.abs(g - 23) > 15 || Math.abs(b - 31) > 15) {
            nonBgCount++;
          }
        }
        return +((nonBgCount / total) * 100).toFixed(2);
      });
    };

    // 1. Navigate to Masterplan Twin UI with ?test=1
    console.log("[STEP 5B] Navigating to http://127.0.0.1:8810/?test=1...");
    await page.goto("http://127.0.0.1:8810/?test=1", { waitUntil: "domcontentloaded" });

    // 2. Select Project 1 (Trial Project)
    const projectSelect = page.locator("#project-select");
    await expect(projectSelect).toBeVisible();
    await projectSelect.selectOption("1");

    // 3. Wait until every model reports loaded:
    //    - viewer.loadedModels.size == 17
    //    - No "Loading" message in UI status pill
    console.log("[STEP 5B] Waiting until all 17 models are loaded...");
    await page.waitForFunction(
      () => {
        const mt = (window as any).__mt;
        const pill = document.querySelector("#status-pill");
        const pillNotLoading = !pill || pill.style.display === "none" || !pill.textContent?.includes("Loading");
        const modelsCount = mt && mt.models ? mt.models.length : 0;
        return modelsCount >= 17 && pillNotLoading;
      },
      undefined,
      { timeout: 180000 }
    );

    // Fit all and let settle
    await page.evaluate(async () => {
      const mt = (window as any).__mt;
      if (mt && mt.fitAll) await mt.fitAll();
    });
    await page.waitForTimeout(3000);

    // Assert that at least 5% of viewport pixels differ from #13171f
    const pctFitAll = await measureNonBgPixels();
    console.log(`[STEP 5B] FitAll non-bg pixel percentage: ${pctFitAll}%`);
    expect(pctFitAll).toBeGreaterThanOrEqual(5.0);

    const masterplanTopPath = path.join(screensDir, "step5b_masterplan_top.png");
    await page.screenshot({ path: masterplanTopPath });
    console.log(`[STEP 5B] Saved masterplan overview: ${masterplanTopPath}`);

    // 4. Isolate 6115 only (Model 4)
    console.log("[STEP 5B] Isolating model 6115 (id 4)...");
    await page.evaluate(async () => {
      const mt = (window as any).__mt;
      if (mt && mt.isolateModel) await mt.isolateModel(4);
    });
    await page.waitForTimeout(3000);

    const pct6115 = await measureNonBgPixels();
    console.log(`[STEP 5B] 6115 isolated non-bg pixel percentage: ${pct6115}%`);
    expect(pct6115).toBeGreaterThanOrEqual(5.0);

    const isolated6115Path = path.join(screensDir, "step5b_6115_isolated.png");
    await page.screenshot({ path: isolated6115Path });
    console.log(`[STEP 5B] Saved 6115 isolated screenshot: ${isolated6115Path}`);

    // 5. Top view
    console.log("[STEP 5B] Setting top view...");
    await page.evaluate(async () => {
      const mt = (window as any).__mt;
      if (mt && mt.setTopView) await mt.setTopView();
    });
    await page.waitForTimeout(3000);

    const pctTop = await measureNonBgPixels();
    console.log(`[STEP 5B] Top view non-bg pixel percentage: ${pctTop}%`);
    expect(pctTop).toBeGreaterThanOrEqual(5.0);

    const topViewPath = path.join(screensDir, "step5b_top_view.png");
    await page.screenshot({ path: topViewPath });
    console.log(`[STEP 5B] Saved top view screenshot: ${topViewPath}`);

    // 6. Space selection:
    //    Isolate 6115 storey in top view, click (real raycast) on screen position of an IfcSpace,
    //    assert panel shows that GlobalId and 3D pixels at that point have highlight colour.
    console.log("[STEP 5B] Testing space selection on 6115...");

    // Enable units visibility
    await page.evaluate(() => {
      const cb = document.querySelector("#show-units-checkbox") as HTMLInputElement;
      if (cb && !cb.checked) cb.click();
    });
    await page.waitForTimeout(1000);

    // Isolate storey on 6115 and set top view
    const storeyGlobalId = "1100Hd2KTBiQgV4W6311HV";
    await page.evaluate(
      async (sId) => {
        const mt = (window as any).__mt;
        await mt.isolateModel(4);
        await mt.isolateStorey(4, sId);
        await mt.setTopView();
      },
      storeyGlobalId
    );
    await page.waitForTimeout(3000);

    // Get candidate space screen positions
    const candidateGuids = [
      "3FU1CfPbPA9B_GFJGoJWcT",
      "0JtUKBJPL4ug4FUOnrJzsx",
      "0JtUKBJPL4ug4FUOnrJzsd",
      "0JtUKBJPL4ug4FUOnrJzsZ",
      "0JtUKBJPL4ug4FUOnrJzse",
    ];

    let selectedGuid: string | null = null;
    let clickedPoint = { x: 0, y: 0 };

    for (const guid of candidateGuids) {
      const pos = await page.evaluate(async (g) => {
        const mt = (window as any).__mt;
        return await mt.getScreenPosition(g);
      }, guid);

      if (pos && pos.inView && pos.x > 50 && pos.x < 1200 && pos.y > 50 && pos.y < 650) {
        console.log(`[STEP 5B] Real mouse click at screen coordinates (${pos.x}, ${pos.y}) for space ${guid}...`);
        await page.mouse.click(pos.x, pos.y);

        let sel: any = null;
        try {
          await page.waitForFunction(
            () => {
              const mt = (window as any).__mt;
              return mt && mt.getSelection && mt.getSelection() !== null;
            },
            undefined,
            { timeout: 5000 }
          );
          sel = await page.evaluate(() => (window as any).__mt.getSelection());
        } catch (_) {}

        if (sel && sel.modelId === 4) {
          selectedGuid = sel.globalId;
          clickedPoint = { x: pos.x, y: pos.y };
          break;
        }
      }
    }

    expect(selectedGuid).not.toBeNull();
    console.log(`[STEP 5B] Selected space GlobalId: ${selectedGuid}`);

    // Assert property panel shows the selected GlobalId and IfcSpace
    const panelLocator = page.locator("#element-panel-container");
    await expect(panelLocator).toContainText(selectedGuid!, { timeout: 15000 });
    await expect(panelLocator).toContainText("IfcSpace");
    await page.waitForTimeout(500);

    // Assert 3D pixels at clicked point have highlight colour (0xff3d71 -> high red)
    const pixelColor = await page.evaluate(
      ({ x, y }) => {
        const mt = (window as any).__mt;
        return mt.getCanvasPixelColor(x, y);
      },
      { x: clickedPoint.x, y: clickedPoint.y }
    );
    console.log("[STEP 5B] Pixel color at clicked space:", pixelColor);

    // Highlight is 0xff3d71: red is strong (> 180), green is low (< 140)
    expect(pixelColor.r).toBeGreaterThan(180);
    expect(pixelColor.g).toBeLessThan(140);

    const spaceSelectedPath = path.join(screensDir, "step5b_6115_space_selected.png");
    await page.screenshot({ path: spaceSelectedPath });
    console.log(`[STEP 5B] Saved space selected screenshot: ${spaceSelectedPath}`);

    // Write numbers to metrics file
    const metricsPath = path.resolve(__dirname, "../../../docs/reports/logs/step5b_pixel_checks.json");
    fs.writeFileSync(
      metricsPath,
      JSON.stringify(
        {
          pctFitAll,
          pct6115,
          pctTop,
          selectedSpaceGlobalId: selectedGuid,
          selectedSpacePixelColor: pixelColor,
        },
        null,
        2
      )
    );
  });
});
