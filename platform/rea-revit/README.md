# REA for Revit

A separate Revit add-in (not part of B-Lab) that links REA Spacio to Revit live. The user chooses **Live link to Revit**
in REA Spacio, presses **Allow** in Revit, and the design is built as native Revit elements; every later change in REA
Spacio is applied in Revit (only what changed, one undo step each, edits made in Revit are kept).

| Folder | What it is |
|---|---|
| `REA.Revit/` | The add-in: REA ribbon tab (Live Link, About), live link listener, "Allow?" prompt, model builder and sync, automatic updates. Builds for Revit 2022–2024 (net48), 2025–2026 (net8), 2027 (net10). |
| `REA.Revit.Setup/` | `REA-for-Revit-Setup.exe`: per-user installer (no admin), versioned folders, uninstall in Windows Settings › Apps. `/quiet`, `/uninstall`. |
| `REA.Revit.Tests/` | 78 tests that need no Revit: handoff reader, roofs, plan geometry, sync keys, live link (pairing by approval, typed code, sessions, origins), updater safety checks, installer. |
| `tools/package.sh` | Builds everything and writes the installer and `latest.json` to `platform/account/app/static/downloads/rea-revit/`. |

## How it fits together
- **Install:** `https://account.reaspacio.duckdns.org/revit` (download + three steps). Files go to
  `%LOCALAPPDATA%\REA\RevitAddin\<version>\<target>\` and `%APPDATA%\Autodesk\Revit\Addins\<year>\REA.addin`.
- **Live link:** when Revit starts, the add-in listens on `127.0.0.1:47110–47113` (loopback only). REA Spacio:
  `GET /rea/ping` (finds Revit, shows version and open project) → `POST /rea/pair` with a 6-digit code it also shows →
  Revit asks **Allow?** with the same code → session key → `POST /rea/handoff` with `X-REA-Session` for each change,
  `GET /rea/status` for what Revit applied. Allowed origins: `https://spacio.reaspacio.duckdns.org`,
  `http://127.0.0.1:8777`, `http://localhost:8777`. Full protocol: `REA.Revit/Rea/ReaLinkServer.cs`.
- **Sync rule** (`REA.Revit/Rea/ReaModelBuilder.cs`): each element stores its REA id, a hash of what REA asked for and a
  fingerprint of what the add-in wrote (Extensible Storage `REA_ForRevit_v1`). Same hash → left alone; changed and not
  touched in Revit → updated in place (walls moved so hosted windows stay) or replaced (floors, grids); edited in Revit →
  kept and reported; removed in REA → deleted unless edited in Revit.
- **Revit → REA Spacio** (1.1.0): after every change in the linked project the add-in compares the REA levels and
  facade walls with what REA asked for (`Rea/ReaChangeScanner.cs`, pure logic in `Rea/ReaChanges.cs`). A level moved,
  or a facade wall moved or turned (sliding along its own line is a wall join and is ignored), becomes a change:
  `GET /rea/changes` lists them, `/rea/status` carries the count. REA Spacio's **Changes from Revit** panel then
  **uses it in the design** (the next update adopts the Revit element instead of overwriting it) or **keeps REA's
  version** (`POST /rea/changes/restore` → the next update puts those elements back). A level moved in Revit is kept
  and used for the walls on it (before 1.1.0 a duplicate level was made).
- **Updates:** shortly after Revit starts (at most every 12 h) the add-in reads `latest.json`; a newer version is
  downloaded from the same site over https, its SHA-256 checked, and installed quietly into a new folder. It loads at the
  next Revit start. About › Check for updates now forces a check.

## Shaped roofs (not yet released, not yet seen in Revit)
The handoff may carry `roof` and `facade_system` per building (optional; 1.1.1 and older ignore them and make a flat slab).
Hip, gable and one-slope roofs become Revit roofs by footprint; a cut hip, or a roof Revit refuses or builds at the wrong
height, becomes a DirectShape in the Roofs category. Gable end walls and roof windows are DirectShapes. The facade system
name is written to the exterior walls' comments. To check in Revit before release: slope and height of each roof kind,
eaves and verge, a courtyard outline, a second update (nothing duplicated), and the flat-slab fallback.

## Release a new version
1. Raise `<Version>` in both `REA.Revit/REA.Revit.csproj` and `REA.Revit.Setup/REA.Revit.Setup.csproj` (same number).
2. `bash tools/package.sh "What changed"` (needs the .NET 10 SDK).
3. `dotnet test REA.Revit.Tests`.
4. Commit and update the server (`update-server.sh account`). Installed add-ins update within 12 hours.

## Not yet done
- First run inside Revit on a real project (all tests run without Revit).
- Code signing: the installer is unsigned, so Windows SmartScreen warns on download until a certificate is used
  (see the owner's choice of certificate) and the download has built reputation.
