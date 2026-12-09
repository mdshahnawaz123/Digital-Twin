# Masterplan Twin User Guide

Welcome to Masterplan Twin.

Masterplan Twin is a high-performance web-based 3D digital twin for large-scale masterplans, buildings, and urban developments. It brings together architectural BIM models, commercial sales registers, construction timelines, and engineering data into one real-time 3D canvas.

---

## 1. Starting the Application

To start Masterplan Twin on your local computer:

1. Open a PowerShell terminal in the repository root.
2. Run the start script:
   ```powershell
   .\scripts\start.ps1
   ```
3. The script verifies dependencies, starts the FastAPI backend, and serves the web application.
4. Open your web browser and navigate to:
   ```
   http://127.0.0.1:8810
   ```

To stop the server, press `Ctrl + C` in the PowerShell window.

---

## 2. Signing In and Roles

Masterplan Twin provides four role levels. Each role gives access to specific features while protecting sensitive commercial data:

| Role | Intended Audience | Key Capabilities |
| :--- | :--- | :--- |
| **Viewer** | Clients, stakeholders, public | Interactive 3D view, search, walk mode, tours, flight, sun & sky. Prices and sensitive data are strictly hidden. |
| **Sales** | Sales agents, leasing team | Stacking plans, unit cards, commercial status tracking (available, reserved, sold), inventory search, walk-in. |
| **Editor** | BIM coordinators, planners, QS | Model placement, 4D construction schedule, 5D cost quantities, model checks, issue management, revision comparisons, and GIS export. |
| **Admin** | System administrators, BIM managers | User accounts, role permissions, project settings, system diagnostics, and audit logs. |

When user authentication is enabled, click **Sign In** in the top navigation bar and enter your credentials. When running in local development mode without authentication, the application defaults to open access with full exploration capabilities.

---

## 3. The User Interface and Menus

The interface consists of the 3D viewport and an intuitive top toolbar:

![Masterplan Twin Overview](img/viewer_overview.png)

### Top Navigation Bar
- **Project Selector**: Choose between active masterplan projects.
- **Role Badge**: Shows your current effective role (`viewer`, `sales`, `editor`, or `admin`).
- **User Profile**: Sign in, sign out, or view account details.

### Main Toolbar
Across the top: the project picker, **+ New** (new project), **Ask AI**, the green **🏷️ Sales** button, and four menus.

1. **View ▾**
   - **⬇ Top View** and **⤢ Fit to All** (keys `T` and `F`).
   - **✂️ Section**, **📏 Measure**, **👁️ Viewpoints**.
   - **🚶 Walk** (`W1`): walk through the buildings at eye level, with gravity and walls.
   - **🎞️ Tours** (`W2`): play recorded walks as cinematic tours, or save them as a video.
   - **☀️ Sun & sky** (`E1`): real Dubai sun, shadows, dawn to night view, sun hours per unit.
   - **📷 Screenshot**.
2. **Data ▾**
   - **Colour by** (any property) and **Clear**.
   - **🔍 Filter**, **📊 Live Data** (import a status or values sheet), **📥 Export Excel**.
   - **🌍 Export for GIS / ArcGIS** (`G1`): IFC files plus a GeoPackage in the project's coordinate system.
3. **Project ▾**
   - **🏢 Buildings**, **📐 Spaces dashboard**, **🏷️ Sales** (stacking plan and unit cards), **📊 Dashboard**.
   - **🚦 Data Health**, including the **🧰 Revit fix pack** (BCF + Excel for the design team).
   - **🏗️ Construction 4D** (`C2`), **💰 5D cost** (`C3`), **📑 Revision report** (`V2`), **📊 Weekly report** (`L3`).
   - **🛡️ Model Checks**, **📋 Issues** (with BCF), **🔄 Compare** (two versions of a model), **Design Options**.
   - **🏢 Firm settings** (admins): AI on/off and monthly budget, AI use per project, audit trail.
4. **⋯** (top right, admins)
   - **👥 Users** (accounts and roles), **⚙️ System** (server health and diagnostics), **Sign Out**.

The **cinematic flight** (`F1`) starts from a unit card: **🎬 Fly to unit** or **🎥 Record video**.

---

## 4. Role Guides

For detailed, step-by-step instructions for your specific role, see:

- [Viewer Guide](viewer.md): Exploring models, walking, flying, tours, and lighting.
- [Sales Guide](sales.md): Stacking plans, unit cards, commercial statuses, and customer presentation.
- [Editor Guide](editor.md): Model placement, 4D timelines, 5D costs, QA checks, revisions, and GIS exports.
- [Admin Guide](admin.md): Managing users, security roles, system health, and audit logs.
