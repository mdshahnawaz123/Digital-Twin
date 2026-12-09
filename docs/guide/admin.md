# Admin Role Guide

The **Admin** role provides full administrative control over Masterplan Twin. Administrators manage user accounts, assign role-based permissions, configure firm settings, monitor system health, and review compliance audit logs.

---

## 1. User Management and Role Assignment

Administrators control who can access the platform and what actions they can perform:

![User Management](img/admin_user_mgmt.png)

1. Click **⋯** (top right) and select **👥 Users**.
2. **Creating a New User**:
   - Click **Add User**.
   - Enter their username, full name, email address, and temporary password.
   - Assign their initial role:
     - `viewer`: Read-only 3D view and exploration.
     - `sales`: Stacking plans, unit inventory, and commercial tracking.
     - `editor`: BIM coordination, 4D/5D authoring, model checks, and GIS exports.
     - `admin`: Full administrative control.
3. **Modifying Roles and Status**:
   - Click any user in the directory table to update their role or toggle their account active/inactive.
   - Deactivating a user immediately invalidates their active login tokens.

---

## 2. Multi-Firm Organizations and Project Access

Masterplan Twin supports multi-tenant firm isolation:

- **Firms / Organizations**: Users and projects belong to a specific firm organization.
- **Project Confidentiality**:
  - In the project settings dialog, toggle **Confidential Project** for sensitive developments.
  - Confidential projects are visible only to explicit project team members and firm administrators.
- **AI Token Budgets**: Set monthly AI token limits per firm to manage computational and LLM query costs.

---

## 3. System Diagnostics and Database Safety

Administrators have access to real-time telemetry and database integrity diagnostics:

![System Diagnostics](img/admin_diagnostics.png)

1. Click **⋯** (top right) and select **⚙️ System**.
   - *Note*: Following security hardening in `T-008`, this endpoint requires Admin authentication. Unauthenticated or non-admin requests receive `401 Unauthorized` or `403 Forbidden`.
2. **Monitored Telemetry**:
   - **Database Connection & Integrity**: SQLite file status, active connections, and integrity check results.
   - **Database Safety Guard**: Confirms the write-protection guard is active to prevent test scripts from mutating production masterplans.
   - **Memory & Process State**: Server RAM working set, uptime, and Python garbage collection status.
   - **Background Job Queue**: Worker heartbeat status, active conversion tasks, and job queue health.

---

## 4. Immutable Audit Trail

Every state-changing action and data export is automatically logged to an append-only audit trail:

1. Open **Project ▾** → **🏢 Firm settings** and scroll to **Audit trail**.
2. **Recorded Events**:
   - User logins and role modifications.
   - Model uploads, deletions, and coordinate placement changes.
   - Commercial status imports and commits.
   - Schedule baselines and revision uploads.
   - Data exports: GeoPackage GIS packages, BCF fix packs, and weekly management reports.
3. **Audit Log Details**:
   - Timestamp (UTC).
   - User identity and firm ID.
   - HTTP method and route pattern.
   - Affected object IDs (e.g. `model_id=12`, `project_id=4`).
   - HTTP response status code.
4. **Compliance Export**: Click **Download Audit CSV** to export the filtered audit trail for internal security reviews or client compliance reporting.
