# Third-party software

Masterplan Twin is built with these open-source libraries (licences in each package under `web/node_modules` and the Python environment):

| Library | Use | Licence |
|---|---|---|
| That Open Engine (`@thatopen/components`, `@thatopen/fragments`), That Open Company | IFC loading, fragments, 3D viewer | MIT |
| three.js | 3D rendering | MIT |
| web-ifc | IFC parsing in the browser | MPL-2.0 |
| IfcOpenShell | IFC reading and geometry on the server | LGPL-3.0 |
| IfcTester (IfcOpenShell project), with Flask, bcf-client, odfpy, pystache, xsdata as its dependencies | IDS reference check on the IFC files (`engine=reference`) | LGPL-3.0-or-later (IfcTester); BSD / Apache / MIT (dependencies) |
| FastAPI, SQLAlchemy, Alembic, openpyxl, ReportLab, pyproj | Server, database, Excel, PDF, coordinates | MIT / BSD |

The That Open logo overlay in the 3D view is turned off (`renderer.showLogo = false`). Its MIT licence allows that; this page is the credit.
