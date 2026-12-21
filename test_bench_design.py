"""V8.1 bench design tests: known geometry, warnings, exports, volumes.

Hand derivations are in comments; expected values were computed
independently of bench_design.py (see ENGINEERING-CALCULATIONS.md).
"""
import math

import pytest

import bench_design as bd
import calc_reference as cr


def known_case():
    # Task reference case: 2 benches x 5 m, 60 deg faces, 3 m berm, 20 m floor.
    return bd.generate_bench_design(bd.BenchParams(
        bench_height_m=5, face_angle_deg=60, berm_width_m=3, benches=2,
        pit_bottom_width_m=20, surface_elev_m=100, strike_length_m=100))


def test_known_geometry_case():
    d = known_case()
    run = 5 / math.tan(math.radians(60))          # 2.886751 m
    wall = 2 * run + 3                            # face + berm + face = 8.773503
    assert d.depth_m == 10
    assert d.floor_elev_m == 90
    assert d.bench_run_m == pytest.approx(run)
    assert d.wall_run_m == pytest.approx(wall)
    # crest width = floor + 2 x wall = 20 + 17.547005 = 37.547005 m
    assert d.crest_width_m == pytest.approx(20 + 2 * wall)
    assert d.crest_width_m == pytest.approx(37.547005, abs=1e-6)
    # overall / inter-ramp = atan(10 / 8.773503) = 48.7379 deg
    assert d.overall_slope_deg == pytest.approx(48.7379, abs=1e-4)
    assert d.inter_ramp_deg == pytest.approx(d.overall_slope_deg)
    # crest/toe coordinates (right wall), B1 top first
    b1, b2 = d.crest_toe
    assert (b1["label"], b2["label"]) == ("B1", "B2")
    assert b1["crest"] == pytest.approx((18.774, 100), abs=1e-3)
    assert b1["toe"] == pytest.approx((15.887, 95), abs=1e-3)
    assert b2["crest"] == pytest.approx((12.887, 95), abs=1e-3)
    assert b2["toe"] == pytest.approx((10.0, 90), abs=1e-3)
    assert b1["crest_left"][0] == pytest.approx(-b1["crest"][0])
    # 48.7 deg overall in placer must warn (> 45 deg guidance)
    assert any("Overall slope" in w for w in d.warnings)


def test_section_area_shoelace_vs_trapezoids():
    d = known_case()
    # Hand trapezoids: bottom layer widths 20 -> 25.773503, h=5:
    #   (20+25.773503)/2*5 = 114.433757
    # top layer widths 31.773503 -> 37.547005, h=5:
    #   (31.773503+37.547005)/2*5 = 173.301270 ; total 287.735027 m2
    assert d.section_area_m2 == pytest.approx(287.735027, abs=1e-6)
    trap = cr.section_area_trapezoids(20, [5, 5], [60, 60], [3, 0])
    assert d.section_area_m2 == pytest.approx(trap, rel=1e-12)
    # prismatic volume = 287.735027 x 100 m strike
    assert d.volume_m3 == pytest.approx(28773.5027, abs=1e-3)
    assert bd.prismatic_volume(d, 50) == pytest.approx(d.section_area_m2 * 50)


def test_individual_bench_lists():
    # B1: 4 m @ 50 deg, berm 6; B2: 6 m @ 65 deg, berm 2; B3: 5 m @ 60 deg.
    p = bd.BenchParams(bench_heights_m=[4, 6, 5], face_angles_deg=[50, 65, 60],
                       berm_widths_m=[6, 2], pit_bottom_width_m=30,
                       surface_elev_m=200)
    d = bd.generate_bench_design(p)
    assert d.depth_m == 15 and d.floor_elev_m == 185
    runs = [4 / math.tan(math.radians(50)), 6 / math.tan(math.radians(65)),
            5 / math.tan(math.radians(60))]
    assert [r["face_run_m"] for r in d.crest_toe] == pytest.approx(runs)
    assert d.wall_run_m == pytest.approx(sum(runs) + 6 + 2)
    assert d.crest_width_m == pytest.approx(30 + 2 * d.wall_run_m)
    assert [r["crest_elev_m"] for r in d.crest_toe] == [200, 196, 190]
    assert [r["toe_elev_m"] for r in d.crest_toe] == [196, 190, 185]
    assert [r["berm_below_m"] for r in d.crest_toe] == [6, 2, 0]
    # area cross-check against independent trapezoid stacking
    assert d.section_area_m2 == pytest.approx(
        cr.section_area_trapezoids(30, [4, 6, 5], [50, 65, 60], [6, 2, 0]),
        rel=1e-12)
    # profile symmetric, starts/ends at surface crests
    xs = [pt[0] for pt in d.points]
    assert min(xs) == pytest.approx(-max(xs))
    assert d.points[0][1] == d.points[-1][1] == 200
    assert min(pt[1] for pt in d.points) == 185


def test_from_specs_and_from_elevations():
    specs = [bd.BenchSpec(5, 60, 3), bd.BenchSpec(5, 60, 0)]
    d = bd.generate_bench_design(bd.BenchParams.from_specs(
        specs, pit_bottom_width_m=20, surface_elev_m=100))
    assert d.crest_width_m == pytest.approx(known_case().crest_width_m)
    p = bd.BenchParams.from_elevations(100, 65, benches=7, face_angle_deg=65,
                                       berm_width_m=5, pit_bottom_width_m=40)
    assert p.bench_height_m == pytest.approx(5.0)
    d2 = bd.generate_bench_design(p)
    assert d2.floor_elev_m == pytest.approx(65)
    with pytest.raises(ValueError, match="below"):
        bd.BenchParams.from_elevations(65, 100, benches=7)


def test_average_end_area_and_prismoidal():
    a = known_case()                                    # A1 = 287.735 m2
    b = bd.generate_bench_design(bd.BenchParams(
        bench_height_m=5, face_angle_deg=60, berm_width_m=3, benches=2,
        pit_bottom_width_m=30, surface_elev_m=100))     # floor 10 m wider
    # Wider floor adds 10 m x 10 m depth = 100 m2 exactly.
    assert b.section_area_m2 == pytest.approx(a.section_area_m2 + 100)
    # V = (287.735 + 387.735)/2 x 80 = 337.735 x 80 = 27,018.8 m3
    v = bd.volume_between_sections(a, b, 80)
    assert v == pytest.approx((a.section_area_m2 + b.section_area_m2) / 2 * 80)
    assert v == pytest.approx(27018.8, abs=0.1)
    # Prismoidal with mid = mean area equals average-end-area.
    mid = (a.section_area_m2 + b.section_area_m2) / 2
    assert bd.prismoidal_volume(a.section_area_m2, mid, b.section_area_m2, 80) \
        == pytest.approx(v)
    with pytest.raises(ValueError):
        bd.average_end_area_volume(100, 100, 0)
    with pytest.raises(ValueError):
        bd.prismatic_volume(a, -5)


def test_dimensions_and_calculations_structure():
    d = known_case()
    labels = [dim["label"] for dim in d.dimensions]
    for expected in ("Crest width", "Pit floor width", "Pit depth",
                     "B1 height", "B1 face angle", "B1 catch berm",
                     "Overall slope", "Inter-ramp angle"):
        assert expected in labels
    crest = next(dim for dim in d.dimensions if dim["label"] == "Crest width")
    assert crest["value"] == pytest.approx(d.crest_width_m)
    assert crest["start"][0] == pytest.approx(-crest["end"][0])
    # every calculation step carries formula, substitution, result, unit
    for step in d.calculations:
        assert step.formula and step.substitution and step.unit
        assert isinstance(step.result, float)
    names = [s.name for s in d.calculations]
    assert "Crest width" in names and "Cross-section area" in names
    assert "Excavation volume (prismatic)" in names
    assert bd.DISCLAIMER.startswith("Geometric slope design only")


def test_warnings_are_not_errors():
    # Face 75 deg (>70), berm 1 m (< 5/3), still generates.
    d = bd.generate_bench_design(bd.BenchParams(
        bench_height_m=5, face_angle_deg=75, berm_width_m=1, benches=3,
        pit_bottom_width_m=20, surface_elev_m=100))
    assert any("face angle 75" in w for w in d.warnings)
    assert any("bench height/3" in w for w in d.warnings)
    assert any("Overall slope" in w for w in d.warnings)
    # Zero berm warns; adequate berm + flat overall slope does not.
    d0 = bd.generate_bench_design(bd.BenchParams(
        bench_height_m=5, face_angle_deg=45, berm_width_m=0, benches=2,
        pit_bottom_width_m=20, surface_elev_m=100))
    assert any("no catch berm" in w for w in d0.warnings)
    ok = bd.generate_bench_design(bd.BenchParams(
        bench_height_m=5, face_angle_deg=50, berm_width_m=6, benches=3,
        pit_bottom_width_m=30, surface_elev_m=100))
    assert ok.warnings == []


def test_validation_errors():
    bad = [
        bd.BenchParams(bench_height_m=0),
        bd.BenchParams(bench_height_m=-2),
        bd.BenchParams(face_angle_deg=90),
        bd.BenchParams(face_angle_deg=95),
        bd.BenchParams(face_angle_deg=0),
        bd.BenchParams(berm_width_m=-1),
        bd.BenchParams(benches=0),
        bd.BenchParams(pit_bottom_width_m=0),
        bd.BenchParams(bench_heights_m=[5, 0, 5]),
        bd.BenchParams(bench_heights_m=[5, 5], face_angles_deg=[60]),
        bd.BenchParams(bench_heights_m=[5, 5], berm_widths_m=[3, 3, 3]),
        bd.BenchParams(surface_elev_m=100, floor_elev_m=100),
        bd.BenchParams(surface_elev_m=100, floor_elev_m=110),
        # 7 x 5 m from 100 -> floor 65, not 60: inconsistent elevations
        bd.BenchParams(surface_elev_m=100, floor_elev_m=60),
        bd.BenchParams(strike_length_m=0),
    ]
    for params in bad:
        with pytest.raises(ValueError):
            bd.generate_bench_design(params)
    with pytest.raises(ValueError, match="inconsistent"):
        bd.generate_bench_design(bd.BenchParams(floor_elev_m=60))
    # consistent floor elevation is accepted
    d = bd.generate_bench_design(bd.BenchParams(floor_elev_m=65))
    assert d.floor_elev_m == 65


def test_single_bench_no_berm_legacy():
    d = bd.generate_bench_design(bd.BenchParams(benches=1, berm_width_m=9))
    assert d.wall_run_m == pytest.approx(d.bench_run_m)
    assert d.crest_toe[0]["berm_below_m"] == 0


def test_csv_export_content(tmp_path):
    d = known_case()
    path = tmp_path / "bench.csv"
    bd.export_csv(d, path)
    text = path.read_text()
    lines = text.splitlines()
    assert lines[0].startswith("bench,height_m,face_angle_deg")
    assert lines[1].startswith("B1,5.000,60.00,2.887,3.000,18.774,100.000")
    assert lines[2].startswith("B2,5.000,60.00,2.887,0.000,12.887,95.000")
    assert "Cross-section area" in text and "287.74" in text
    assert "NOT geotechnical" in text
    pts = tmp_path / "points.csv"
    bd.export_points_csv(d, pts)
    plines = pts.read_text().splitlines()
    assert plines[0] == "point,x_m,z_elev_m,label"
    assert len(plines) == 1 + len(d.points)
    assert "floor edge" in pts.read_text()


def test_dxf_export_content(tmp_path):
    d = known_case()
    path = tmp_path / "bench.dxf"
    bd.export_dxf(d, path)
    text = path.read_text()
    for layer in ("PROFILE", "BENCH-CREST", "BENCH-TOE", "DIMENSIONS", "LABELS"):
        assert layer in text
    assert "AC1009" in text                      # R12
    assert "B1 crest 100.0 m" in text
    assert "Crest width 37.55 m" in text
    assert "not geotechnical" in text
    assert text.rstrip().endswith("EOF")
    # crest coordinate of B1 appears as a vertex
    assert "18.774" in text


def test_draw_headless():
    import matplotlib
    matplotlib.use("Agg")
    from matplotlib.figure import Figure
    d = bd.generate_bench_design(bd.BenchParams())
    fig = Figure()
    ax = fig.subplots()
    bd.draw_bench_section(ax, d)
    assert "overall slope" in ax.get_title()
    assert "geometric" in ax.get_title()


def test_default_design_matches_v8_geometry():
    # V8 default: 7 x 5 m, 65 deg, 5 m berms, 40 m floor, surface 100.
    d = bd.generate_bench_design(bd.BenchParams())
    run = 5 / math.tan(math.radians(65))
    wall = 7 * run + 6 * 5
    assert d.depth_m == 35 and d.floor_elev_m == 65
    assert d.wall_run_m == pytest.approx(wall)
    assert d.crest_width_m == pytest.approx(40 + 2 * wall)
    assert d.overall_slope_deg == pytest.approx(
        math.degrees(math.atan2(35, wall)))
