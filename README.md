# MinePlan Engineering Suite V8.1

Professional interactive shell around the existing placer/alluvial gold mine
planning backend (V7). Stage 1 delivers the dashboard, navigation sidebar,
CAD-style drawing workspace and bench design interface. **All existing V7
calculations and workspaces are preserved and embedded** — nothing was removed.

## Run on Windows

1. Install Python 3.11+ from python.org (tick "Add python.exe to PATH").
2. Extract the zip, open the `mineplan_v8_1` folder.
3. Double-click `run.bat` — it finds Python, installs PyQt6 / matplotlib /
   openpyxl / numpy on first run (internet on, do not close the black window),
   then starts the app. Errors are saved to `placer-error-log.txt`;
   `CHECK-ERROR.bat` produces a diagnostic log.
4. Optional single .exe: double-click `build_exe.bat` → `dist\MinePlanV8.exe`.

## Stage 1 interface

- **Left sidebar** — Mine Planning / Survey and Geology / Equipment and
  Processing / Economics and Reporting, with the full module list.
- **Top toolbar** — New, Open, Save, Undo, Redo (drawing), Export menu
  (Excel / PDF / DXF / CSV), dark/light mode, full-screen workspace, Help
  (English + Roman Urdu).
- **Centre workspace** — dashboard, bench design, CAD drawing, or the embedded
  V7 workspace for existing modules.
- **Right panel** — editable engineering parameters for the current module.
- **Bottom panel** — results/warnings log and live coordinates.
- Resizable panels (drag the splitters), metric units throughout.

## What is connected (real backend, no hard-coded demo values)

- **Project Dashboard** — cards (mine area, ore/waste tonnage, stripping
  ratio, mine life, daily production, plant capacity, gold recovery, water
  requirement, operating cost, NPV, gold recovered) calculated by
  `planning_core.metrics()` / `production_summary()` via `dashboard_data.py`.
  "No data" is shown until a project is calculated. Project name, design
  version and last-saved are displayed.
- **Bench and Berm Design** — bench height, face angle, berm width, number of
  benches, pit bottom width, surface elevation → stepped cross-section with
  crest/toe points, dimensions, elevations and overall slope angle
  (`bench_design.py`, pure geometry). **Geometric design only — not
  geotechnical stability verification** (disclaimer shown in the UI).
- **CAD workspace** (Cross-Sections and Profiles) — coordinate grid and axis
  labels, zoom/pan/fit, layer visibility, point/line/polygon tools reusing
  `digitising.py`, snap grid, string elevation, distance/area measurement,
  coordinate readout, 2D plan / cross-section / 3D views (`design_view.py`),
  send polygon to Open-Pit Design as pit crest, save/load JSON/CSV, DXF export.
- **Existing V7 modules embedded unchanged**: Open-Pit Mine Design (3D pit
  shell, ramp, topography, DXF), Pit Optimisation (exact Lerchs-Grossmann,
  nested shells), Production Scheduling (short/mid/long plans), Survey Data
  Import / digitising, Geological Block Model (IDW + ordinary kriging),
  Resource Estimation (grade-volume), Water and Mass Balance + Gold Recovery
  (Inputs), CAPEX/OPEX (Inputs), NPV and IRR (NPV Graphs), Risk Analysis
  (Monte Carlo), Mine Closure (closure design), Reports and CAD Export.
- **Exports** — Excel workbook, PDF report (inputs/results/units/assumptions/
  warnings), DXF with separate layers (CREST/TOE/FLOOR/RAMP/TOPO and drawing
  layers), CSV (drawing points, bench crest/toe).

## Prototype modules (labelled in the sidebar, no dead buttons)

Clicking a prototype module opens a page explaining the plan:

- **Stage 2** — Haul Road Design (alignment/drainage), Terrain and TIN
  Surface, Contour Generation, Cut and Fill, Stockpile Volume.
- **Stage 3** — Equipment Productivity, Fleet Matching, Placer Gold
  Processing Plant flowsheet, Pump and Pipeline Sizing.

## Reused existing modules

`planning_core.py` (scheduling, economics, NPV/IRR, Monte Carlo, IDW, PDF/Excel),
`pit_design.py` (parametric pit shell, volumes, DXF), `design_view.py` (shaded
3D), `closure.py`, `npv_graphs.py`, `digitising.py`, `block_model.py`
(IDW/kriging), `pit_optimisation.py` (Lerchs-Grossmann), and the complete V7
GUI as `legacy_app.py`, embedded in the V8 shell.
New in V8: `app.py` (shell), `dashboard_data.py`, `bench_design.py`.

## Tests

93 tests pass (`python -m pytest -q`): 83 existing V7 tests + 10 new Stage 1
tests (dashboard values vs backend, "No data", bench geometry known cases,
validation, headless drawing). The PyQt6 GUI itself could not be run headless
in the build environment (no display/libEGL); syntax is checked and the
preview image is rendered from the same drawing code. First run on Windows is
the GUI confirmation — send a screenshot.

## Honest limits

This is a planning/estimation suite, not Surpac/Deswik parity: no wireframe
solids, DTM boolean, underground design, blast design or geotechnical
stability analysis. Bench design is geometric only. Prototype modules above
are not connected yet and are labelled as such.
