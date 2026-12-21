# Known Limitations — MinePlan V8.1 (honest list)

## Not verified here (needs Farman's Windows laptop)
- Interactive Windows GUI: layout overlap/clipping, button behaviour and
  startup on Windows were not testable in this Linux VM (no display).
  Headless logic/render tests pass; first Windows run is the GUI test.
- Standalone .exe: cannot be built on Linux. `build_exe.bat` builds it on
  Windows (PyInstaller) -> dist\MinePlanV8.exe.
- DXF in real AutoCAD: verified by strict R12 structure, exact round-trip
  through our parser, and an independent ezdxf audit (0 errors). Opening
  in AutoCAD itself is pending Farman's check.

## Engineering limits
- Bench design is GEOMETRIC only — not geotechnical stability
  verification (no factor of safety, groundwater, rock-mass analysis).
- Bench section is symmetric 2D; ramp cut is not in the section, so
  inter-ramp angle equals overall slope angle in this module.
- Break-even/marginal cut-off and block values are planning estimates
  with documented assumptions (see ENGINEERING-CALCULATIONS.md), not a
  feasibility study. Fineness is applied to recovered grams (dore
  assumption); set fineness = 1.0 if recovery reports fine gold.
- Marginal cut-off includes allocated G&A (not pure incremental cost).
- Replacement capex timing convention flagged in calculations doc.

## CAD limits
- DXF: no blocks/INSERT expansion, HATCH/SPLINE/DIMENSION entities are
  skipped with a count, polyline bulges become straight segments with a
  warning, no paper space, binary DXF rejected with a clear error.
- Digitising is 2D plan + constant Z per string; no DTM draping or
  solid generation from strings.

## Prototype modules (labelled in UI, Stage 2/3)
- Haul Road Design, Terrain/TIN, Contours, Cut and Fill, Stockpile
  Volume (Stage 2); Equipment Productivity, Fleet Matching, Processing
  Plant flowsheet, Pump/Pipeline (Stage 3). Clicking them shows the
  plan — they are not presented as complete.

## Not in the software at all yet
- Wireframe solids, DTM boolean, underground design, blast design,
  geotechnical stability analysis, conditional simulation, sub-blocking.
