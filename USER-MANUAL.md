# MinePlan Engineering Suite V8.1 — User Manual
(Simple English + Roman Urdu. Screenshot: mineplan-v8-1-preview.png —
dashboard cards, bench cross-section, CAD 2D plan.)

## Install on Windows / Windows par install
1. Install Python 3.11+ from python.org, tick "Add python.exe to PATH".
2. Extract the zip, open `mineplan_v8_1`, double-click `run.bat`.
   First run installs PyQt6/matplotlib/openpyxl/numpy (internet on,
   do not close the black window). Errors go to `placer-error-log.txt`;
   `CHECK-ERROR.bat` makes a diagnostic log.
3. Optional .exe: double-click `build_exe.bat` -> `dist\MinePlanV8.exe`.
Roman Urdu: Zip extract karein, run.bat chalaye, pehli dafa install hoga,
kaali window band na karein.

## Daily workflow / Roz ka kaam
- **New/Open/Save/Save As** (top toolbar): projects save in MinePlan
  format with version history; old V7/V8 JSON and .db files open and
  migrate automatically. Autosave runs every 2 minutes after first save;
  a newer autosave is offered for recovery after a crash.
- **Project Dashboard**: calculated cards from the planning backend;
  "No data" means not calculated yet.
- **Bench and Berm Design**: enter bench height, face angle, berm width,
  benches, pit bottom width, surface elevation, strike length ->
  Generate Design. Table shows crest/toe coordinates, overall and
  inter-ramp angles, cross-section area, excavation volume and the
  calculation steps (formula = substitution = result). Warnings appear
  in the bottom panel (e.g. face angle too steep for placer ground).
  Export CSV or DXF from the right panel. Geometric design only — not
  geotechnical verification.
- **CAD workspace** (Cross-Sections and Profiles): Point/Line/Polygon
  tools, grid + object snapping, measure distance/area, layers,
  Undo/Redo, Import DXF / Export DXF (AutoCAD R12, standard layers),
  send polygon to 3D Design as pit crest.
- **Existing V7 modules** in the sidebar: 3D pit design, block model
  (IDW + kriging), pit optimisation (nested shells), scheduling,
  NPV graphs, Monte Carlo, closure design, Excel/PDF/DXF/CSV export.
- **Prototype modules** are labelled with their stage; clicking explains
  the plan. They are not finished features.

## Units and accuracy / Units aur durustagi
Metric throughout (m, m3, t, ha, g/m3). Formulas, assumptions and
hand-checked reference examples: ENGINEERING-CALCULATIONS.md.
Test results: TEST-REPORT.md. Honest limits: KNOWN-LIMITATIONS.md.
