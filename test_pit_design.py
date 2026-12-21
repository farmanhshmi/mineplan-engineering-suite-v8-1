import math

import pytest

import pit_design as pd
import planning_core as pc


def test_rectangle_rings_and_benches():
    d = pd.generate_design(pd.PitParams(shape="rectangle", length_m=200, width_m=100, depth_m=5, bench_height_m=2.5))
    assert [r.kind for r in d.rings] == ["crest", "toe", "crest", "floor"]
    assert d.benches == 2
    assert d.crest_area_m2 == pytest.approx(200 * 100)
    assert d.floor_area_m2 < d.crest_area_m2
    assert d.rings[-1].z == pytest.approx(95.0)


def test_vertical_wall_volume():
    p = pd.PitParams(shape="rectangle", length_m=100, width_m=50, depth_m=5, bench_height_m=5,
                     bench_face_angle_deg=89.999, berm_width_m=0)
    vol = pd.design_volumes(pd.generate_design(p))
    assert vol["total_excavation_m3"] == pytest.approx(100 * 50 * 5, rel=0.001)


def test_single_bench_frustum_volume():
    p = pd.PitParams(shape="rectangle", length_m=100, width_m=50, depth_m=5, bench_height_m=5,
                     bench_face_angle_deg=60, berm_width_m=0)
    vol = pd.design_volumes(pd.generate_design(p))
    inset = 5 / math.tan(math.radians(60))
    a1, a2 = 5000.0, (100 - 2 * inset) * (50 - 2 * inset)
    analytic = 5 / 3 * (a1 + a2 + math.sqrt(a1 * a2))
    assert vol["total_excavation_m3"] == pytest.approx(analytic, rel=0.01)


def test_ob_pay_split_and_strip_ratio():
    vol = pd.design_volumes(pd.generate_design(pd.PitParams()))
    assert vol["ob_m3"] > 0 and vol["pay_m3"] > 0
    assert vol["total_excavation_m3"] == pytest.approx(
        vol["ob_m3"] + vol["pay_m3"] + vol["below_pay_m3"], rel=1e-6)
    assert vol["strip_ratio"] == pytest.approx(vol["ob_m3"] / vol["pay_m3"])


def test_overall_slope_target_adjusts_berm():
    p = pd.PitParams(depth_m=10, bench_height_m=2.5, bench_face_angle_deg=65,
                     overall_slope_deg=40)
    d = pd.generate_design(p)
    assert d.berm_used_m > 0
    assert d.overall_slope_deg == pytest.approx(40, abs=0.5)


def test_polygon_outline():
    p = pd.PitParams(polygon="0,0; 300,0; 260,120; 40,120", depth_m=6,
                     bench_height_m=3)
    d = pd.generate_design(p)
    assert d.crest_area_m2 == pytest.approx(abs(pd.polygon_area(pd.parse_polygon(p.polygon))))
    assert pd.design_volumes(d)["total_excavation_m3"] > 0


def test_collapsed_floor_raises():
    p = pd.PitParams(length_m=20, width_m=10, depth_m=30, bench_height_m=5,
                     bench_face_angle_deg=45, berm_width_m=5)
    with pytest.raises(ValueError):
        pd.generate_design(p)


def test_cross_section_profile():
    d = pd.generate_design(pd.PitParams(shape="rectangle", length_m=200,
                                        width_m=100, depth_m=5, bench_height_m=2.5))
    prof = pd.cross_section(d)
    xs = [x for x, _ in prof]
    zs = [z for _, z in prof]
    assert xs[0] == pytest.approx(-100) and xs[-1] == pytest.approx(100)
    assert min(zs) == pytest.approx(95.0)
    assert zs[0] == zs[-1] == pytest.approx(100.0)


def test_ramp_descends_at_gradient():
    p = pd.PitParams(depth_m=10, ramp_gradient_pct=10)
    d = pd.generate_design(p)
    assert d.ramp[0][2] == pytest.approx(p.surface_elev_m)
    assert d.ramp[-1][2] == pytest.approx(p.surface_elev_m - 10)
    assert pd.ramp_summary(d)["ramp_length_m"] >= 10 / 0.10


def test_dxf_and_csv_export(tmp_path):
    d = pd.generate_design(pd.PitParams())
    dxf = tmp_path / "pit.dxf"
    pd.export_dxf(d, dxf, topo=pd.sample_topography(d.params, 3, 3))
    text = dxf.read_text()
    for token in ("POLYLINE", "CREST", "TOE", "FLOOR", "RAMP", "TOPO", "EOF"):
        assert token in text
    csv_path = tmp_path / "pts.csv"
    pd.export_csv_points(d, csv_path)
    lines = csv_path.read_text().strip().splitlines()
    assert lines[0] == "string,layer,point,x,y,z"
    assert len(lines) > 10


def test_topography_import_and_cut(tmp_path):
    path = tmp_path / "topo.csv"
    path.write_text("x,y,z\n-150,-80,101\n0,0,100\n150,80,102\n0,80,100\n")
    topo = pd.import_topography(path)
    assert len(topo) == 4
    d = pd.generate_design(pd.PitParams())
    cut = pd.cut_topography(d, topo)
    centre = [z for x, y, z in cut if x == 0 and y == 0][0]
    assert centre == pytest.approx(65.0)  # pit floor at centre (35 m deep default)
    outside = [z for x, y, z in cut if x == -150][0]
    assert outside == 101  # untouched outside crest


def test_compare_with_blocks():
    d = pd.generate_design(pd.PitParams())
    cmp_ = pd.compare_with_blocks(d, pc.sample_project())
    assert cmp_["block_ob_m3"] > 0 and cmp_["block_pay_m3"] > 0
    assert cmp_["design_strip_ratio"] is not None


def test_oval_default_and_rectangle_option():
    d = pd.generate_design(pd.PitParams())
    assert d.params.shape == "oval" and d.benches == 7
    assert len(d.rings[0].points) == 72  # smooth rounded crest
    import math
    assert d.crest_area_m2 == pytest.approx(math.pi * 130 * 85, rel=0.01)
    r = pd.generate_design(pd.PitParams(shape="rectangle"))
    assert len(r.rings[0].points) == 4


def test_ramp_spirals_along_wall():
    d = pd.generate_design(pd.PitParams())
    assert len(d.ramp) > 40
    assert d.ramp[0][2] == pytest.approx(100.0)
    assert d.ramp[-1][2] == pytest.approx(65.0)
    # ramp stays inside the crest outline
    for x, y, _z in d.ramp:
        assert (x / 130) ** 2 + (y / 85) ** 2 <= 1.02
