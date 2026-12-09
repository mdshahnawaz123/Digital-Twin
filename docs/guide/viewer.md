# Viewer Role Guide

The **Viewer** role is designed for clients, investors, project directors, and external stakeholders. It provides full access to explore the 3D masterplan while ensuring financial and confidential pricing details remain strictly hidden.

---

## 1. Navigating the 3D Scene

![3D Masterplan Viewer](img/viewer_overview.png)

Masterplan Twin provides smooth, high-frame-rate navigation:

- **Orbit**: Click and hold the **Left Mouse Button**, then drag to rotate the camera around the target point.
- **Pan**: Click and hold the **Right Mouse Button** (or Middle Mouse Button), then drag to move sideways or up and down.
- **Zoom**: Scroll the **Mouse Wheel** forward to zoom in and backward to zoom out.
- **Fit All**: Open **View ▾** → **⤢ Fit to All** (or press `F`) to frame all visible buildings on screen.
- **Select Element**: Left-click any building component, room, or facade panel to highlight it and view its non-commercial properties in the side panel.

---

## 2. Searching Elements and Rooms

Use the search bar on the top toolbar to find any room, space, or building component instantly:

1. Click into the search field or press `/`.
2. Type an element name, room number, or level (for example: `Living Room`, `301`, or `Level 2`).
3. Matching results appear in a live dropdown.
4. Click a result:
   - The camera automatically frames the selected space.
   - The selected element is highlighted in bright magenta.
   - The properties panel displays dimensions, storey, and category.

---

## 3. Isolating Storeys and Levels

To inspect internal layouts floor by floor:

![Isolated Storey](img/viewer_isolated_storey.png)

1. Click **View ▾** in the top toolbar.
2. Select **Levels / Storeys**.
3. Choose a specific floor level (for example: `Level 01` or `Level 02`).
4. The viewer hides upper levels, giving an unobstructed top-down or perspective view of the interior floor plan.
5. Select **Show All Storeys** to restore the full building volume.

---

## 4. First-Person Walk Mode (W1)

Walk mode lets you explore building interiors from human eye level (1.7 meters):

![Walk Mode](img/viewer_walk_mode.png)

### Entering Walk Mode
1. Click **View ▾** and select **🚶 Walk**, then click where to stand (or click **🚶 Walk in** on a unit card).
2. Click any floor surface or room from above to place your avatar directly on that floor.

### Walking Controls
- **Move**: Use `W`, `A`, `S`, `D` or the **Arrow Keys** to walk forward, backward, left, and right.
- **Look Around**: Click and drag with the mouse to turn your head.
- **Gravity & Floor Finding**: The viewer continuously tracks the floor slab beneath your feet, automatically climbing stairs and keeping you grounded.
- **Collision Detection**: Solid walls and columns stop your movement naturally. Doors and room boundaries remain walkable.
- **Edge Protection**: An automatic edge guard prevents you from walking off open balconies or slab edges.
- **Tablet Controls**: On touch screens or tablets, translucent on-screen direction arrows appear in the bottom-left corner.
- **Exit Walk Mode**: Press `Escape` or click **Leave walk** in the walk bar at the bottom.

---

## 5. Guided Walk Tours (W2)

Guided tours offer pre-recorded, curated walkthroughs of common amenity areas, lobbies, and sample apartments:

![Guided Tours](img/viewer_tours.png)

1. Click **View ▾** and select **🎞️ Tours**.
2. Select a tour from the library (for example: `Ground Floor Walk Tour`).
3. Click **▶ Play Tour**:
   - The camera glides smoothly along the recorded path.
   - On-screen waypoints highlight key architectural features.
4. Press `Escape` at any time to pause or jump to the tour's end position in Walk Mode.
5. Click **🎥 Export Video** to download an MP4 recording of the tour directly to your computer.

---

## 6. Flight Mode (F1)

Flight mode provides smooth, cinematic camera transitions across the masterplan:

![Flight Mode](img/viewer_flight_mode.png)

1. Open **🏷️ Sales**, click a unit, and on its card click **🎬 Fly to unit** (or **🎥 Record video**).
2. Click any target building or select a unit from the directory.
3. The camera lifts off, glides smoothly over the masterplan terrain, and descends into the target space, auto-orienting towards the primary facade window.

---

## 7. Real Dubai Sun, Sky, and Night View (E1)

Masterplan Twin includes a physically accurate solar engine calibrated to Dubai coordinates (24.96° N, 55.15° E):

1. Click **View ▾** and select **☀️ Sun & sky**.
2. **Time Slider**: Drag the slider from `05:00` to `20:00` (Dubai Standard Time, UTC+4) to see real solar azimuth and elevation.
3. **Date Picker**: Choose any day of the year (such as Summer Solstice June 21 or Winter Solstice December 21).
4. **Quick Presets**:
   - **Sunrise**: Low morning sun with warm atmospheric scattering.
   - **Noon**: High overhead sun with crisp, vertical shadows.
   - **Golden Hour**: Rich amber light and extended building shadows across the site.
   - **Night View**: Deep blue dusk sky with stars; buildings illuminate with warm ambient window lighting.
5. **Real-Time Shadows**: Toggle shadows on or off. The system monitors frame rate and automatically adjusts shadow quality for smooth rendering.
