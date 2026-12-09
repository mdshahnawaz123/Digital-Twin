# Masterplan Twin

Masterplan Twin turns IFC building models of a real-estate masterplan into an interactive 3D web platform where stakeholders can inspect buildings, storeys, residential units, and architectural components with persistent semantic tracking (`GlobalId`), live sales data enrichment, smart filtering, formatted Excel exports, and an integrated AI query assistant.

---

## 1. System Requirements

- **Operating System**: Windows 10/11, macOS, or Linux
- **Python**: 3.11+ (tested on Python 3.11.9)
- **Node.js**: 20+ (tested on Node v20.x / npm v10.x)
- **Browser**: Modern Chromium, Firefox, or Safari with WebGL2 support

---

## 2. Installation & Setup

### 2.1 Backend Setup
From the repository root:
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
cd ..
```

### 2.2 Frontend Setup
From the repository root:
```powershell
cd web
npm install
cd ..
```

---

## 3. Quick Start & Service Management

Convenience PowerShell scripts in `/scripts` manage background processes:

### Start All Services
```powershell
.\scripts\start.ps1
```
This starts:
- **Backend API**: [http://127.0.0.1:8810](http://127.0.0.1:8810) (Health check: `/health`, Telemetry: `/api/health/details`)
- **Frontend App**: [http://127.0.0.1:5173](http://127.0.0.1:5173)

### Stop All Services
```powershell
.\scripts\stop.ps1
```

---

## 4. Running Test Suites & Code Quality

### 4.1 Run All Tests (Pytest, Vitest, Playwright E2E)
```powershell
.\scripts\run_tests.ps1
```

### 4.2 Individual Test Suites
- **Backend (Pytest)**:
  ```powershell
  .\backend\.venv\Scripts\python.exe -m pytest backend -v
  ```
- **Frontend (Vitest)**:
  ```powershell
  cd web
  npm run test
  ```
- **End-to-End (Playwright)**:
  ```powershell
  cd tests\e2e
  npx playwright test
  ```

### 4.3 Code Quality & Linting
- **Python Linter (Ruff)**:
  ```powershell
  .\backend\.venv\Scripts\ruff.exe check backend
  ```
- **TypeScript Type Check**:
  ```powershell
  cd web
  npm run typecheck
  ```
- **TypeScript Linter (ESLint)**:
  ```powershell
  cd web
  npm run lint
  ```

---

## 5. Operations & Database Administration

### 5.1 Online Database Backup
Uses SQLite's live online backup API (`sqlite3.Connection.backup()`), creating a timestamped `.zip` containing the SQLite database, uploaded IFCs, and generated 3D fragment bundles in `backups/`:
```powershell
.\backend\.venv\Scripts\python.exe -m app.cli backup
```

### 5.2 Database Restore
Safely restores database state and geometry files from a backup archive with confirmation prompt:
```powershell
.\backend\.venv\Scripts\python.exe -m app.cli restore backups/masterplan_backup_<timestamp>.zip
```

### 5.3 Database Safety Guard
Direct mutating access to data/db/masterplan.sqlite is blocked by default. Ad-hoc scripts must set MT_DATA_DIR to a temporary directory; only start.ps1 sets MT_ALLOW_REAL_DB_WRITE.

---

## 6. Authentication & Role-Based Access Control

### 6.1 Enable Authentication
Authentication is controlled by the `MT_AUTH_ENABLED` environment variable (default: `false` for local single-user mode):
```powershell
$env:MT_AUTH_ENABLED = "true"
```

### 6.2 Create Initial Administrator Account
Run the CLI user creation tool. The password is entered securely via masked prompt and never stored in command history:
```powershell
.\backend\.venv\Scripts\python.exe -m app.cli create-admin --username admin
```

### 6.3 Role Matrix
| Role | 3D Viewer & Properties | Filter & Query | Excel Export | Screenshot | Upload / Delete Models | Live Data Import | User Management & Diagnostics |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **admin** | Full | Full | Full (incl. Price) | Yes | Yes | Yes | Yes |
| **editor** | Full | Full | Full (incl. Price) | Yes | Yes | Yes | No |
| **viewer** | Full (Price Hidden) | Full (Price Hidden) | Full (Price Masked) | Yes | No | No | No |

---

## 7. AI Assistant Configuration

The AI assistant translates natural-language questions into structured schema queries. All LLM calls originate exclusively from the backend; the browser never communicates with external hosts. API keys are read solely from environment variables and are never logged, stored in the database, or returned in API responses.

### 7.1 Google AI Studio (Gemini / Gemma)
To configure without saving the API key in PowerShell command line history:
```powershell
# Enter key securely without echoing to terminal history
$secKey = Read-Host "Enter Google API key" -AsSecureString
$bstr = [System.Runtime.InteropServices.Marshal]::SecureStringToBSTR($secKey)
$env:MT_GOOGLE_API_KEY = [System.Runtime.InteropServices.Marshal]::PtrToStringAuto($bstr)

$env:MT_LLM_PROVIDER = "google"
$env:MT_LLM_MODEL = "gemini-2.5-flash"  # or gemma-4-31b-it
$env:MT_GOOGLE_JSON_MODE = "auto"       # auto | structured | plain
```

### 7.2 Anthropic Claude
```powershell
$secKey = Read-Host "Enter Anthropic API key" -AsSecureString
$bstr = [System.Runtime.InteropServices.Marshal]::SecureStringToBSTR($secKey)
$env:MT_ANTHROPIC_API_KEY = [System.Runtime.InteropServices.Marshal]::PtrToStringAuto($bstr)

$env:MT_LLM_PROVIDER = "anthropic"
$env:MT_LLM_MODEL = "claude-3-5-sonnet-20241022"
```

### 7.3 OpenAI
```powershell
$secKey = Read-Host "Enter OpenAI API key" -AsSecureString
$bstr = [System.Runtime.InteropServices.Marshal]::SecureStringToBSTR($secKey)
$env:MT_OPENAI_API_KEY = [System.Runtime.InteropServices.Marshal]::PtrToStringAuto($bstr)

$env:MT_LLM_PROVIDER = "openai"
$env:MT_LLM_MODEL = "gpt-4o-mini"
```

---

## 7A. Design Options Studio (optional REA Spacio link)

Masterplan Twin can link to the separate local `C:\3EH\rea_spacio` application for early-stage massing and feasibility options. The studio is never modified or proxied by this server; it opens in its own browser tab.

1. Start REA Spacio with its own `run.bat` (default `http://127.0.0.1:8777`).
2. In Masterplan Twin open **Project ? Design Options**.
3. Use **Open Design Options Studio**, create the plot/massing options, then export the chosen option as IFC and Excel.
4. Return to Masterplan Twin, use **Upload exported IFC** or the normal **Upload** button, and review the option in the existing masterplan viewer.

Configuration is environment-only:

```powershell
$env:MT_DESIGN_STUDIO_URL = "http://127.0.0.1:8777/"
$env:MT_DESIGN_STUDIO_TIMEOUT_SECONDS = "1.5"
```

The status test only probes the configured `api/health` endpoint from the backend. No project data is sent to the studio, and the link does not yet create a scoped `design_options` record in the Masterplan Twin database.

---
## 8. Supported IFC Schemas & Known Limitations

### 8.1 Supported Schemas & Coordinates
- **Schemas**: `IFC2X3` and `IFC4`.
- **Length Units**: Metres (standard) and Millimetres (automatically normalized to metres).
- **Georeferencing**:
  - `IfcMapConversion` / `EPset_MapConversion` (Eastings, Northings, Orthogonal Height, Rotation).
  - `IfcSite` latitude/longitude coordinates (flagged with placement advisory badge).
  - Unplaced models (`georef_source: none`) are automatically offset 30m east of the masterplan envelope and can be repositioned dynamically in real time via the placement controls.
- **Large Dataset Scalability**: Streaming batch processing processes models with 25,000+ elements in ~6s while staying under 300 MB RAM (< 2 GB memory budget).

### 8.2 Known Limitations
1. **Model Scope**: The AI translator translates questions into deterministic structured query filters against extracted building properties and live data. Open-domain general knowledge questions (e.g. school zones, off-site traffic) return clear "unsupported" feedback rather than hallucinated answers.
2. **Local Architecture**: Masterplan Twin binds exclusively to `127.0.0.1:8810`. It is designed for secure, self-hosted deployment on corporate intranets or local workstations.
3. **Vitest Dev-Dependency Vulnerability**: Upgrading `vitest` beyond `3.2.7` to eliminate upstream dev-dependency advisories requires breaking major migrations to `vitest@5.x`; `vitest@3.2.7` is pinned to preserve compatibility and test stability.
