# MinePlan Engineering Suite V8.1 — Test Report

Date: 2026-12-21. Environment: Linux VM, Python 3.12, pytest (temporary
install in /tmp, not an app dependency). **165 tests passed, 0 failed**
(full suite, 21.8 s). Passing tests do NOT prove 100% accuracy — they prove
the tested cases behave as independently derived. Windows GUI and real
AutoCAD opening were NOT tested here (no display/libEGL, no AutoCAD);
see KNOWN-LIMITATIONS.md.

## Coverage by area
- Engineering formula verification (test_calculation_verification.py):
  grade unit conversions, troy ounce, hectare, weighted recovery + clay
  penalty, strip ratio, truck cycle rate, NPV, IRR, payback, depreciation/
  tax loss carry-forward, AISC composition, water make-up, rehab area —
  all against hand-derived reference values with derivations in comments.
  Two genuine bugs were found by this audit and fixed (break-even grade
  basis; block direct value revenue basis) — see ENGINEERING-CALCULATIONS.md.
- Bench geometry (test_bench_design.py): known 2-bench case crest width
  37.547005 m, area 287.735027 m2 (shoelace = trapezoid cross-check),
  prismatic/average-end-area/prismoidal volumes, inter-ramp angle,
  per-bench lists, elevation control, invalid inputs, warnings,
  CSV/DXF content.
- CAD DXF (test_cad_dxf.py, 27 tests): R12 write->read exact round-trip
  (coordinates, layers, colours, off/frozen flags), hand-written foreign
  DXF import, LWPOLYLINE/MTEXT, snapping (grid/object), measurement
  (distance/area/azimuth), selection/editing, undo/redo, invalid DXF
  errors, export validation. Bonus independent check: ezdxf library
  (test-only, not shipped) read our export as AC1009 with audit 0 errors.
- Project management (test_project_file.py, 16 tests): save/load exact
  round-trip, V7 JSON + SQLite migration, corrupt-file errors, version
  history + restore, autosave recovery detection, atomic write
  (simulated os.replace failure leaves original byte-identical),
  validation warnings.
- V7 regression: planning_core, pit design, closure, NPV graphs, design
  view, block model/kriging, pit optimisation (Lerchs-Grossmann known
  cases), digitising — all previous tests still pass unchanged except
  where the two audited formula fixes intentionally changed values.
- GUI: app.py compiles (py_compile), headless renders verified visually
  (dashboard cards, bench section, CAD plan). Interactive Windows GUI
  test is PENDING on Farman's laptop.
