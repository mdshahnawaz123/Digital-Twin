# Editor Role Guide

The **Editor** role is designed for BIM managers, project coordinators, construction planners, and cost engineers. It provides authoring tools for model coordination, 4D construction scheduling, 5D cost takeoffs, model validation, and revision tracking.

---

## 1. Model Placement and Georeferencing

Masterplan Twin allows coordinating multiple separate IFC models into a unified masterplan coordinate system:

![Model Placement](img/editor_placement.png)

1. In the models list on the left, open a model and use its **Placement (E, N, Rot°)** fields, then **Set**.
2. Unplaced or newly uploaded models appear in the placement drawer.
3. Coordinates and Transformation:
   - **Easting & Northing**: Set model origin in UAE DLTM (EPSG:3997) or local site coordinates.
   - **Elevation (Z)**: Align finished floor levels.
   - **Rotation**: Rotate the building to match site true north.
4. Click **Apply Transform** to update the 3D position in real time.

---

## 2. 4D Construction Scheduling (C2)

The 4D Construction tool visualizes project schedules by linking construction tasks directly to 3D elements:

1. Open **Project ▾** and select **🏗️ Construction 4D**.
2. **Timeline Scrubber**: Drag the date scrubber at the bottom of the screen to simulate progress from groundbreaking to handover.
3. **4D Status Colors**:
   - 🟢 **Complete**: Finished building components.
   - 🔵 **In Progress**: Active construction activities for the selected date.
   - 🔴 **Delayed**: Tasks falling behind the baseline schedule.
   - ⚪ **Ghosted / Not Started**: Transparent wireframe of future construction phases.
4. **Schedule Templates**: Editors can import Primavera P6 XML or CSV schedules, verify linkages in preview mode, and inspect activity sequencing.

---

## 3. Quantity Takeoff (BOQ) and 5D Cost

**Quantities (BOQ): every role.** Open **Project ▾ → 📐 Quantities (BOQ)**.
- The screen shows every element of the latest models grouped into sections (substructure, columns, slabs, walls, facade, windows, doors, railings, finishes, MEP, …). Each section has its main quantity (walls m², columns m³, pipes m, doors nr), plus count, area, volume and length.
- You can filter by building.
- **⬇ Download BOQ (Excel)** gives these sheets:
  - **Summary**;
  - **BOQ by type**: one row per Revit "Family: Type", with item numbers and section subtotals;
  - **By building & level**;
  - **Elements**: every element with its GlobalId and where its quantity came from;
  - **How measured**.
- **🧱 Materials:** the first time, press **Read materials from the models**. Materials are read from the IFC files (a few seconds each) and kept.
  - The table shows each material's elements, area and volume. Layer volume = element area × layer thickness; a single material gets the element's volume.
  - "(no share given)" means the model names several materials without their shares; that volume is not split by guess.
  - Click a material to select it in 3D, or use **Only**.
  - **Build-ups layer by layer** lists each wall or floor type, e.g. "Plaster 15 | Block 200 | Plaster 15 = 230 mm". **⬇ Materials Excel** exports both tables.
- **Δ Compare versions:** choose a *Before* and an *After* model, usually two versions of one model. It shows, per type, whether it was added, removed or changed, with count and main quantity before → after and the difference, plus elements added or removed.
- **See them in 3D:**
  - **Only** on a row shows just that section or type in 3D.
  - **Colour** on a row colours it and turns everything else into a faint ghost.
  - To combine several, tick sections or types and press **🎨 Colour ticked** or **👁 Show only ticked**.
  - Each section and type has a colour picker (the colour override).
  - **Find types** narrows the list (e.g. "column", "landing").
  - The legend in 3D lists what is shown; click a row to show it alone, or press **↺ Reset 3D**.
- Quantities come from the model's own values (Revit "Dimensions", IFC base and gross quantities). Elements with none are measured from their geometry. An element that has some quantities but not its section's main one (e.g. a slab with only a volume) gets just that measure from its geometry. Only what still cannot be measured is "missing".
- There are no prices in it. It is a model takeoff, not a BOQ measured to a standard method such as NRM2 or POMI, so have a QS review it.

**Schedules (like Revit): every role.** Open **Project ▾ → 📋 Schedules**.
- **Fields:** choose the category (the Revit Category, e.g. Doors, Walls, Floors, Rooms, or the IFC class for elements without one). Search the parameter names and move fields from *Available* to *Scheduled* (➜, double-click, or ⬆ ⬇ to order them). Fields include Count, Family and Type, Family, Type, Level, Building, Area, Volume, Length, and every parameter the elements carry.
- **Filter:** up to 4 conditions (equals, contains, greater than, has a value, …).
- **Sorting/Grouping:** up to 3 sort fields. **Itemize every instance** off gives one row per group with Count, summed numbers and "<varies>". You can add group headers and grand totals.
- **Quick start** offers door, window, wall, floor and room schedules.
- **▶ Preview** builds the schedule. Click a row to highlight its elements in 3D, or use **👁 Show only the row**. **⬇ Excel** exports it; editors can **💾 Save** it for the project.
- Viewers never see price or cost parameters.

**Boards (charts on the model data): every role.** Open **Project ▾ → 📊 Boards**. It docks over the bottom of the 3D view; use ⤢ to make it bigger, ▁ to minimise.
- **Add a chart in three picks:** 1 · Category, 2 · Parameter, 3 · Chart (Bar, Donut, Total, or Ratio = part of the total with a condition). For the measure, choose Count or the sum of any numeric field (Area, Volume, Length, or a parameter).
- **Click a bar or slice** to select those elements in 3D. **🎨** on a card colours the whole model by that chart (the rest becomes a faint ghost), with the chart's colours as the legend. Click a colour swatch to change a value's colour. **↺ Reset 3D** returns to normal.
- **Board filters** (e.g. Level = L05, Fire Rating has no value) apply to every chart. Typing shows value suggestions with counts. Untick a filter to switch it off without removing it.
- **💾 Save** keeps the board in the project (editors). **Save as template** makes it available to every project of the firm; **Templates…** starts a board from one.
- **Rule check (pass/fail):** for example "Doors: Fire Rating has a value" or "Width > 900". It shows the pass %, how many fail, and failures by type. **◎ Select failing** or **👁 Show only them** puts the elements to fix in 3D; click a type to select only its failures.
- **Missing values:** which elements lack a parameter, by type, with the same buttons.
- **🩺 Model check** adds missing-value checks for the usual parameters the project has (Doors: Fire Rating, Mark; Walls: Fire Rating; Rooms: Department, Name; Windows: Mark; Floors: Assembly Code).
- **⬇ Excel** puts every chart on its own sheet; checks also list each element to fix (GlobalId, class, name, level).
- The numbers come from the same engine as Schedules and the BOQ. Viewers never see price or cost fields.

**Select and hide by type (Information panel):** select an element, then use **◎ Select same type**, **◎ Same class**, **🙈 Hide**, **🙈 Hide type**, **👁 Show only type** or **↺ Show all**. "Type" is the Revit Family and Type.

**5D cost: editors and admins.** Open **Project ▾ → 💰 5D cost**.
1. Download the rate sheet template, add rows (by category, type, level or building; measured in nr, m², m³ or m), and fill in the rates.
2. Preview, then Import. Each element is priced by its most specific row.
3. Use the Excel export for lines, cost by building and level, and the cash flow with the 4D programme.

When sign-in is on, cost rates and estimates are for editors and admins only.
---

## 4. Automated Model Quality Checks (M1)

Verify model compliance and geometric health before publishing models to the wider team:

1. Open **Project ▾** and select **🛡️ Model Checks**.
2. The dashboard computes an overall **Model Health Score** (0 to 100):
   - **Unbounded Rooms**: Rooms missing bounding walls or floor slabs.
   - **Duplicate Elements**: Overlapping structural or architectural components.
   - **Property Completeness**: Check for missing fire ratings, level names, or materials.
3. Drill down by building or tower to view specific element IDs and error descriptions.

---

## 5. Issue Tracking and BCF Fix Packs (R1)

Collaborate directly with design teams using open BIM standards:

1. In the Model Checks dashboard, click **Generate Fix Pack**.
2. The system packages detected model issues into a standard **BCF (BIM Collaboration Format)** archive.
3. Open the BCF file in Autodesk Revit, Solibri, or Navisworks:
   - Camera positions and viewpoint snapshots automatically reproduce the exact view in Revit.
   - Architects can resolve the flagged elements directly within their native BIM software.

---

## 6. Design Revision Comparison (V2)

Track changes between design milestones and protect commercial sales commitments:

1. Open **Project ▾** and select **📑 Revision report** (to compare two versions of one model, use **🔄 Compare**).
2. **Set Baseline**: Click **Set Baseline** to freeze the current approved design.
3. **Upload Revision**: When a new revision arrives from the design team, upload the revised IFC file.
4. **Delta Analysis**:
   - Highlights added elements (green), modified elements (yellow), and removed elements (red).
   - **Sales Risk Detection**: Instantly flags if an architectural change alters the layout, room count, or area of an already **Sold** or **Reserved** apartment.
5. Export the comparison summary as an Excel or PDF change report.

---

## 7. GIS and Masterplan Package Export (G1)

Export the entire digital twin into GIS formats for urban planners and municipal authorities:

1. Open **Data ▾** and select **🌍 Export for GIS / ArcGIS**.
2. Choose your target format:
   - **GeoPackage (`.gpkg`)**: Multi-layer spatial database.
   - **ESRI Shapefile**: Industry-standard vector format.
3. Coordinate System: Automatically projected into Dubai Local Transverse Mercator (**EPSG:3997 DLTM**).
4. Layers included:
   - `buildings`: Exterior site footprints and heights.
   - `storeys`: Floor outlines and elevations.
   - `units`: Apartment spatial polygons.
   - `rooms`: Architectural space boundaries.
5. All financial and confidential pricing fields are stripped automatically.

---

## 8. Consolidated Weekly Management Report (L3)

Generate an executive management report summarizing engineering, construction, and sales metrics:

1. Open **Project ▾** and select **📊 Weekly report**.
2. Choose **PDF Report** or **Excel Report**.
3. The report generates in less than one second, bundling:
   - Model health and open BIM issue counts.
   - Construction timeline milestones and delayed tasks.
   - Sales status inventory (available, reserved, sold counts and areas).
   - 5D cost summaries (included for editors; masked for viewers).
