# Model bridge: Masterplan Twin → REA Spacio (contract 1)

16 November 2026. REA Spacio has no IFC engine and does not need one: Masterplan Twin already reads, checks
and versions the models. These read-only routes hand REA Spacio the small part early design needs.

## Routes
| Route | Gives |
|---|---|
| `GET /api/bridge/ping` | Which app, which contract, which key, which project it is tied to |
| `GET /api/bridge/models` | Models this caller may read (`?project_id=`, `?latest_only=`) |
| `GET /api/bridge/models/{id}/concept-outline` | Storeys, footprints, rooms, homes (`?spaces=`, `?units=`, `?simplify=`, `?max_spaces=`) |
| `POST/GET/DELETE /api/api-tokens` | Make, list and revoke read-only keys (admin only, CSRF) |

## Who may read
- **A read-only key**: `Authorization: Bearer <token>`. An admin makes it; it is shown once and stored only as
  a SHA-256 hash. It may be tied to one project and given an expiry. Use is counted and dated.
- **An ordinary session**, so this interface can call the same routes.

A key for all projects **cannot read a project marked confidential**; that needs a key made for that project.
The router runs under the firm guard, so a signed-in caller stays inside their own firm.

## What the outline contains
`contract`, `generated_at`, `model` (id, name, sha256, version, status), `project`, `units_of_length`,
`origin`, `georeference`, `site`, `building`, `storeys[]`, `units[]`, `report`.

Each storey: `global_id`, `name`, `elevation`, `height`, `outline`, `outline_source`, `area`, `spaces[]`.
A shape is `{"outer": [[x, y], …], "holes": [[…]]}`; a region is a list of those.

**Coordinates.** Outlines are in metres about `[0, 0]`. `origin.model_x/model_y` says which point of the
model that is, in the model's own coordinates. `georeference` (easting, northing, elevation, rotation, CRS,
latitude, longitude, source) is reported untouched, so the true position is georeference plus the local point.
The georeference is never folded into the coordinates.

## Where the geometry comes from
`concept_outline.py` reads `gis_export.model_geometry`, which is cached per IFC checksum, so the second call
costs nothing. Storey footprints are the union of that storey's slab hulls (slabs are matched to storeys by
the storey recorded on each element at import; a slab with no storey goes to the nearest level below and is
reported). Rooms are IfcSpace footprints; homes come from the unit register.

## Limits
- **No site boundary.** IfcSite geometry is not read, so `site.outline` is empty and says so. Only slabs and
  spaces are extracted today.
- **Storeys, not elements.** No walls, doors, mesh or properties: use the existing model routes for those.
- **Needs the geometry packages** (shapely, ifcopenshell, pyogrio, pyproj), the same ones the GIS export needs.
- **The model must have finished importing**; anything else answers 409 with the reason.
- **Rooms are capped** at `max_spaces` (2,000 by default) and the answer says when the list was cut.

## Changing it
`CONTRACT` in `app/concept_outline.py` is the agreed version. Raise it when a field changes meaning or
disappears, and raise the matching number in REA Spacio (`web/js/mt-bridge.js` and `BRIDGE_CONTRACT` in its
`server.py`). Each side refuses a contract it does not know rather than reading the wrong thing.

## Verification
`backend/tests/test_bridge_concept_outline.py` (11 tests) builds real sample IFC files, runs the normal
import, and checks the outline against that geometry: storey order, footprints inside their own bounding box,
the report's counts, local coordinates with the georeference reported beside them, rooms carrying their home,
the simplify tolerance and the room cap, a model that is not ready, and the key (shown once, hashed, revoke,
expiry, wrong scope, project scope, confidential projects, admin only, session reading).
Firm scoping is covered by `test_f2_firms.test_every_route_hides_another_firms_objects`.
