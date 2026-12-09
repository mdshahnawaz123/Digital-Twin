# Sales Role Guide

The **Sales** role is designed for sales executives, commercial directors, leasing agents, and marketing teams. It connects commercial apartment inventory directly to the 3D BIM model.

---

## 1. The Sales Workspace

![Sales Stacking Plan and Status](img/sales_coloured_status.png)

Open the sales view with the green **🏷️ Sales** button on the top toolbar (or **Project ▾** → **🏷️ Sales**). The sales workspace consists of:

1. **The Stacking Plan Modal**: A floor-by-floor matrix showing all units in each building.
2. **The Unit Details Card**: Architectural specs, calculated areas, and solar orientation.
3. **3D Sales Overlay**: Renders sales statuses directly onto the 3D masterplan buildings.

---

## 2. Interactive Stacking Plan

The stacking plan organizes units vertically by storey, matching the real building elevation:

- **Unit Cells**: Each cell represents one residence with its unit number (e.g. `101`, `202`, `301`).
- **Color Coding**:
  - 🟢 **Available (`#22c55e`)**: Open for booking and sales contracts.
  - 🟠 **Reserved (`#f59e0b`)**: Under holding deposit or active customer reservation.
  - 🔵 **Sold (`#3b82f6`)**: Contract signed and closed.
  - ⚪ **No Status / Unreleased**: Future phase or pending commercial release.
- **Filter by Tower**: Use the dropdown at the top of the stacking plan to switch between buildings or towers.

Clicking any cell opens the **Unit Card** and instantly highlights the unit in the 3D model.

---

## 3. The Unit Card

![Unit Details Card](img/viewer_property_panel.png)

When a unit is selected, its detailed card appears on the right side of the screen:

- **Identity**: Unit code, building name, and floor level.
- **Typology**: Unit category (e.g. `2-Bedroom Apartment`, `Executive Penthouse`, or `Townhouse`).
- **Area Breakdown**:
  - **Internal Area**: Net internal livable area from Revit room boundaries.
  - **Balcony Area**: Private outdoor terrace or balcony area.
  - **Total Area**: Combined gross unit footprint.
  - *Note*: If a Revit model was authored without room areas, the card accurately notes `Internal: not in the model` rather than displaying inaccurate placeholders.
- **Direct Sun Exposure**: Shows calculated direct sunlight hours for the unit on solstice days (e.g. `☀️ 4.0 h direct sun on 21 Jun`).
- **Action Buttons**:
  - **🚶 Walk In**: Transports your camera directly into the apartment living room in First-Person Walk Mode.
  - **✈️ Fly To**: Triggers a cinematic camera flight that frames the unit's exterior facade.

---

## 4. 3D Sales Coloring and Color-By Modes

You can visualize sales performance across the entire masterplan in 3D:

1. In the Sales panel, click **🏷️ Sales 3D** to switch it on.
2. All buildings instantly highlight unit rooms according to their real-time sales status (green, amber, or blue).
3. To view typology distribution, open **Data ▾** → **Colour by** and choose the unit type property:
   - 1-Bedroom, 2-Bedroom, and 3-Bedroom layouts receive distinct color themes across all floors.

![Color by Unit Type](img/sales_coloured_unittype.png)

---

## 5. Smart Filter Builder

Use the Smart Filter Builder to isolate specific inventory for client presentations:

![Filter Bedrooms](img/sales_filter_builder.png)

1. Open **Data ▾** → **🔍 Filter**.
2. Combine multiple search criteria:
   - **Bedrooms**: e.g. `2-Bedroom`
   - **Storey**: e.g. `Level 02` to `Level 06`
   - **Status**: e.g. `Available`
   - **Area Range**: e.g. Minimum `85 m²`
3. Click **Apply Filter**:
   - Non-matching units are faded out.
   - Matching units remain brightly highlighted in 3D.
   - The total number of matching units and total available area update automatically.

---

## 6. Commercial Data Import (Preview vs. Commit)

To update sales statuses from an external CRM or Excel spreadsheet:

1. In the Sales panel, click **📥 Import Status/Prices** (editors and sales users).
2. Select your CSV or Excel file containing `unit_key` and `status` columns.
3. Click **Preview Import**:
   - The system checks every unit key against the 3D model register in memory.
   - A preview banner displays the count of matched units, changes, and any unrecognized keys.
   - The 3D view temporarily reflects the new statuses for visual verification.
   - **Nothing is written to the database in Preview Mode.**
4. If you have **Editor** or **Admin** privileges and wish to finalize the update, click **Commit Changes**.

---

## 7. Data Privacy and Price Masking

Masterplan Twin enforces strict role-based data governance:

- **Public / Viewer Protection**: Users with the Viewer role cannot view pricing columns, contract notes, or financial metrics in the API, the UI, or export files.
- **Safe Customer Presentations**: When presenting the 3D model to clients, the interface displays unit dimensions, layout types, and sun hours while keeping internal financial models secure.
