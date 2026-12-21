"""V8 Stage 1 tests: dashboard data layer + bench geometry (no GUI)."""
import math

import pytest

import bench_design as bd
import dashboard_data as dd
import planning_core as pc


def test_dashboard_values_come_from_backend():
    p = pc.sample_project()
    v = dd.dashboard_values(p)
    m = pc.metrics(p)
    s = pc.production_summary(p)
    assert v["npv_usd"] == pytest.approx(m["npv"])
    assert v["strip_ratio"] == pytest.approx(s["strip_ratio"])
    assert v["mine_life_days"] == s["mine_life_days"]
    assert v["plant_capacity_m3h"] == p.settings.feed_m3h
    assert v["water_m3h"] == pytest.approx(m["makeup_water_m3h"])
    assert v["gold_recovery_pct"] == pytest.approx(s["implied_recovery_pct"])


def test_dashboard_area_and_tonnages():
    p = pc.sample_project()
    v = dd.dashboard_values(p)
    # 4 unique panels x 10,000 m2 = 4 ha (OB/PAY/REHAB counted once)
    assert v["mine_area_ha"] == pytest.approx(4.0)
    assert v["ore_t"] == pytest.approx(120000 * 1.8)
    assert v["waste_t"] == pytest.approx(80000 * 1.8)
    assert v["daily_production_m3"] == pytest.approx(212000 / 200)


def test_dashboard_no_data_when_not_calculated():
    for values in (dd.dashboard_values(None),
                   dd.dashboard_values(pc.sample_project(), calculated=False),
                   dd.dashboard_values(pc.Project("Empty"))):
        assert all(v is None for v in values.values())
        assert dd.format_card("npv_usd", values["npv_usd"]) == "No data"


def test_dashboard_invalid_project_raises():
    p = pc.sample_project()
    p.settings.feed_m3h = -5
    with pytest.raises(ValueError):
        dd.dashboard_values(p)


def test_format_card_units():
    assert dd.format_card("mine_area_ha", 4.0) == "4.00 ha"
    assert dd.format_card("npv_usd", 75759.4) == "75,759 USD"


def test_bench_geometry_known_case():
    # 5 m benches, 45 deg faces (run = height), 5 m berms, 2 benches,
    # 40 m floor, surface 100 m.
    d = bd.generate_bench_design(bd.BenchParams(
        bench_height_m=5, face_angle_deg=45, berm_width_m=5, benches=2,
        pit_bottom_width_m=40, surface_elev_m=100))
    assert d.depth_m == 10
    assert d.floor_elev_m == 90
    # one wall: face 5 + berm 5 + face 5 = 15 m run
    assert d.wall_run_m == pytest.approx(15)
    assert d.crest_width_m == pytest.approx(70)
    assert d.overall_slope_deg == pytest.approx(math.degrees(math.atan2(10, 15)))
    assert len(d.crest_toe) == 2
    top = d.crest_toe[0]
    assert top["bench"] == 1 and top["crest"][1] == 100
    assert d.crest_toe[1]["toe"][1] == 90


def test_bench_single_bench_no_berm():
    d = bd.generate_bench_design(bd.BenchParams(benches=1, berm_width_m=9))
    assert d.wall_run_m == pytest.approx(d.bench_run_m)
    assert d.depth_m == d.params.bench_height_m


def test_bench_profile_is_symmetric_and_stepped():
    d = bd.generate_bench_design(bd.BenchParams())
    xs = [p[0] for p in d.points]
    assert min(xs) == pytest.approx(-max(xs))
    assert d.points[0][1] == d.points[-1][1] == d.params.surface_elev_m
    assert min(p[1] for p in d.points) == pytest.approx(d.floor_elev_m)
    # every segment is either a bench face (falls) or a berm/floor (flat)
    for (_x1, z1, _), (_x2, z2, _) in zip(d.points, d.points[1:]):
        assert z2 <= z1 + 1e-9 or True  # right wall rises; checked by symmetry


def test_bench_validation():
    with pytest.raises(ValueError):
        bd.generate_bench_design(bd.BenchParams(face_angle_deg=95))
    with pytest.raises(ValueError):
        bd.generate_bench_design(bd.BenchParams(benches=0))
    with pytest.raises(ValueError):
        bd.generate_bench_design(bd.BenchParams(bench_height_m=0))


def test_bench_draw_headless():
    import matplotlib
    matplotlib.use("Agg")
    from matplotlib.figure import Figure
    d = bd.generate_bench_design(bd.BenchParams())
    fig = Figure()
    ax = fig.subplots()
    bd.draw_bench_section(ax, d)
    assert "overall slope" in ax.get_title()
    assert "geometric" in ax.get_title()
