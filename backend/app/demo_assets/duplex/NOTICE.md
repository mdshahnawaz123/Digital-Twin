# Duplex Apartment sample models

The two IFC files in this folder are the **Duplex Apartment** test models:

- `Duplex_A_20110907.ifc`: architecture (exported from Autodesk Revit Architecture 2011, IFC 2x3 Coordination View)
- `Duplex_MEP_20110907.ifc`: mechanical, electrical and plumbing (IFC 2x3 Coordination View)

Source: BSI (2020) "Duplex Apartment Test Files," buildingSMART International,
https://github.com/buildingsmart-community/Community-Sample-Test-Files
(folder `IFC 2.3.0.1 (IFC 2x3)/Duplex Apartment`).

Licence: Creative Commons Attribution 4.0 International (CC BY 4.0),
https://creativecommons.org/licenses/by/4.0/

Changes: none to the files. In the web version's demo project the architecture model is shown under the file
name `Duplex_A_20110907_Architecture.ifc` so its discipline is recognised. `demo_manifest.json` is derived data
(element bounding boxes, room centres and overlap checks between the two models) made by
`tools/build_duplex_demo.py`; the issues, programme dates, rates and asset details added in the demo project are
sample data, labelled "Sample project, sample figures".
