"""Tests for planning_core v3 (regression + Monte Carlo, samples/IDW, layout, pit design, PDF)."""
import math

import pytest

import planning_core as pc


@pytest.fixture()
def project():
    return pc.sample_project()


# ---------- regression: v2 engine still works ----------
def test_version():
    assert pc.VERSION == "7.0"


def test_sample_project_valid_and_metrics(project):
    assert pc.validate(project) == []
    m = pc.metrics(project)
    assert m["oz"] == pytest.approx(648.3, abs=1)
    assert m["mine_life_days"] == 200
    assert m["npv"] == pytest.approx(75759, abs=100)


def test_convert_round_trip():
    for unit in pc.UNITS:
        assert pc.convert(pc.convert(0.35, "g/m3", unit, 1.8), unit, "g/m3", 1.8) == pytest.approx(0.35)


def test_save_load_round_trip(project, tmp_path):
    for name in ("p.json", "p.db"):
        path = tmp_path / name
        pc.save_project(project, path)
        loaded = pc.load_project(path)
        assert loaded.name == project.name
        assert len(loaded.blocks) == len(project.blocks)
        assert loaded.blocks[1].x_m == project.blocks[1].x_m
        assert loaded.settings.slope_angle_deg == project.settings.slope_angle_deg


def test_old_v2_dict_still_loads(project):
    d = pc.asdict(project)
    for b in d["blocks"]:
        for k in ("x_m", "y_m", "length_m", "width_m"):
            del b[k]
    for k in ("slope_angle_deg", "bench_height_m", "max_strip_ratio", "min_pit_width_m"):
        del d["settings"][k]
    loaded = pc.from_dict(d)
    assert loaded.settings.slope_angle_deg == 35.0
    assert pc.validate(loaded) == []


# ---------- Monte Carlo ----------
def test_monte_carlo_zero_sigma_equals_base(project):
    base = pc.metrics(project)["npv"]
    mc = pc.monte_carlo(project, trials=5, price_sigma=0, grade_sigma=0,
                        recovery_sigma=0, opex_sigma=0)
    assert mc["p50"] == pytest.approx(base)
    assert mc["stdev"] == pytest.approx(0, abs=1e-6)
    assert mc["prob_positive"] == (1.0 if base > 0 else 0.0)


def test_monte_carlo_distribution(project):
    mc = pc.monte_carlo(project, trials=60, seed=7)
    assert len(mc["npvs"]) == 60
    assert mc["p10"] <= mc["p50"] <= mc["p90"]
    assert mc["minimum"] <= mc["p10"] and mc["p90"] <= mc["maximum"]
    assert 0.0 <= mc["prob_positive"] <= 1.0
    assert mc["stdev"] > 0


def test_monte_carlo_reproducible(project):
    a = pc.monte_carlo(project, trials=10, seed=3)
    b = pc.monte_carlo(project, trials=10, seed=3)
    assert a["npvs"] == b["npvs"]


def test_monte_carlo_bad_input(project):
    with pytest.raises(ValueError):
        pc.monte_carlo(project, trials=0)
    with pytest.raises(ValueError):
        pc.monte_carlo(project, trials=1, grade_sigma=-0.1)


# ---------- drillhole samples + IDW ----------
SAMPLE_CSV = """hole_id,x,y,depth_from,depth_to,grade_g_m3
DH1,50,50,0,2,0.20
DH1,50,50,2,5,0.50
DH2,170,50,0,3,0.10
DH3,50,200,0,3,0.40
"""


def test_import_and_composite_samples(tmp_path):
    path = tmp_path / "samples.csv"
    path.write_text(SAMPLE_CSV)
    samples = pc.import_samples(path)
    assert len(samples) == 4
    comp = {c[0]: c for c in pc.composite_samples(samples)}
    # DH1: (0.20*2 + 0.50*3) / 5 = 0.38
    assert comp["DH1"][3] == pytest.approx(0.38)
    assert comp["DH1"][4] == pytest.approx(5.0)


def test_import_samples_aliases_and_errors(tmp_path):
    path = tmp_path / "s.csv"
    path.write_text("hole,easting,northing,from,to,grade\nA,0,0,0,1,0.3\n")
    assert pc.import_samples(path)[0].grade_g_m3 == pytest.approx(0.3)
    path.write_text("hole_id,x,y\nA,0,0\n")
    with pytest.raises(ValueError):
        pc.import_samples(path)
    path.write_text("hole_id,x,y,depth_from,depth_to,grade_g_m3\nA,0,0,3,1,0.3\n")
    with pytest.raises(ValueError):
        pc.import_samples(path)


def test_idw_exact_hit_and_weighting():
    points = [(0, 0, 1.0), (100, 0, 0.0)]
    assert pc.idw_grade(points, 0, 0) == 1.0
    assert pc.idw_grade(points, 50, 0) == pytest.approx(0.5)
    assert pc.idw_grade(points, 10, 0) > 0.9
    assert pc.idw_grade(points, 500, 0, max_distance=50) is None
    with pytest.raises(ValueError):
        pc.idw_grade(points, 0, 0, power=0)


def test_estimate_block_grades(project, tmp_path):
    path = tmp_path / "samples.csv"
    path.write_text(SAMPLE_CSV)
    rows = pc.estimate_block_grades(project, pc.import_samples(path))
    assert len(rows) == 4  # four PAY panels
    for pit, panel, cx, cy, old, new in rows:
        assert new is not None and 0 < new < 0.5
    pay = [b for b in project.blocks if b.stage == "PAY"]
    # P1:1 centre is exactly DH1 -> composited grade 0.38
    assert pay[0].g_m3 == pytest.approx(0.38)


# ---------- panel layout + pit design ----------
def test_panel_layout_sample(project):
    layout = pc.panel_layout(project)
    assert len(layout) == 4
    p11 = layout[0]
    assert (p11["pit"], p11["panel"]) == ("P1", 1)
    assert p11["length"] == 100 and p11["width"] == 100
    assert p11["grade_g_m3"] == pytest.approx(0.35)
    assert p11["strip_ratio"] == pytest.approx(2 / 3)


def test_panel_layout_auto_grid(project):
    for b in project.blocks:
        b.x_m = b.y_m = b.length_m = b.width_m = 0.0
    layout = pc.panel_layout(project)
    coords = {(d["x"], d["y"]) for d in layout}
    assert len(coords) == 4  # no overlaps
    assert all(d["length"] == pytest.approx(100) for d in layout)


def test_pit_design_checks(project):
    rows = pc.pit_design_checks(project)
    assert len(rows) == 4
    r = rows[0]
    assert r["depth_m"] == pytest.approx(5.0)          # 2 m OB + 3 m PAY
    assert r["benches"] == 2                            # ceil(5 / 3)
    assert r["slope_run_m"] == pytest.approx(5 / math.tan(math.radians(35)))
    assert r["floor_width_m"] == pytest.approx(100 - 2 * r["slope_run_m"])
    assert r["status"] == "OK"
    # P2:1 grade 0.08 is below the 0.1 cut-off
    low = next(x for x in rows if (x["pit"], x["panel"]) == ("P2", 1))
    assert low["status"] == "CHECK" and "cut-off" in low["warnings"]


def test_pit_design_warnings(project):
    project.settings.max_strip_ratio = 0.5
    project.settings.min_pit_width_m = 95.0
    rows = pc.pit_design_checks(project)
    assert all(r["status"] == "CHECK" for r in rows)
    assert "strip ratio" in rows[0]["warnings"]
    assert "floor width" in rows[0]["warnings"]


def test_validate_pit_settings(project):
    project.settings.slope_angle_deg = 95
    assert any("pit design" in e for e in pc.validate(project))


# ---------- PDF report ----------
def test_export_pdf_report(project, tmp_path):
    path = tmp_path / "report.pdf"
    mc = pc.monte_carlo(project, trials=10, seed=1)
    pc.export_pdf_report(path, project, mc)
    data = path.read_bytes()
    assert data.startswith(b"%PDF")
    assert len(data) > 10_000


def test_export_pdf_report_without_mc(project, tmp_path):
    path = tmp_path / "report.pdf"
    pc.export_pdf_report(path, project)
    assert path.read_bytes().startswith(b"%PDF")


# ---------- cut-off sensitivity / horizons / closure / production / 3D ----------
def test_cutoff_sensitivity(project):
    rows = pc.cutoff_sensitivity(project, cutoffs=[0.0, 0.1, 0.25])
    assert [r["cutoff_g_m3"] for r in rows] == [0.0, 0.1, 0.25]
    assert rows[0]["oz"] > rows[1]["oz"] > rows[2]["oz"]  # higher cut-off, less gold
    assert rows[1]["npv"] == pytest.approx(pc.metrics(project)["npv"], abs=1)
    assert rows[0]["breakeven"] > rows[0]["marginal"] > 0
    default = pc.cutoff_sensitivity(project)
    assert len(default) >= 5 and default[0]["cutoff_g_m3"] == 0.0


def test_plan_horizons(project):
    h = pc.plan_horizons(project)
    assert set(h) == {"Short-term (3 months, weekly)", "Mid-term (1 year, monthly)",
                      "Long-term (LOM, yearly)"}
    assert all("-W" in r["period"] for r in h["Short-term (3 months, weekly)"])
    assert len(h["Short-term (3 months, weekly)"]) <= 14
    assert len(h["Long-term (LOM, yearly)"]) == 1
    lom_gold = sum(r.get("gold_g", 0) for r in h["Long-term (LOM, yearly)"])
    assert lom_gold == pytest.approx(pc.metrics(project)["gold_g"], rel=1e-6)
    short_gold = sum(r.get("gold_g", 0) for r in h["Short-term (3 months, weekly)"])
    assert 0 < short_gold <= lom_gold


def test_production_summary(project):
    prod = pc.production_summary(project)
    assert prod["ob_m3"] == pytest.approx(80000)
    assert prod["pay_m3"] == pytest.approx(120000)
    assert prod["strip_ratio"] == pytest.approx(2 / 3)
    assert prod["head_grade_g_m3"] > 0
    assert 0 < prod["implied_recovery_pct"] < 100
    assert prod["rehab_ha"] == pytest.approx(4.0)


def test_closure_summary(project):
    clos = pc.closure_summary(project)
    assert clos["rehab_area_ha"] == pytest.approx(4.0)
    assert clos["rehab_cost"] == pytest.approx(4.0 * 3000)
    assert clos["closure_cost"] == 25000 and clos["closure_bond"] == 20000
    assert clos["total_closure_liability"] == pytest.approx(37000)
    assert clos["schedule"][-1]["rehab_cost"] == 25000  # closure in final period
    # closure cost is inside final-year cash flow: removing it raises NPV
    q = pc.from_dict(pc.asdict(project)); q.settings.closure_cost = 0
    assert pc.metrics(q)["npv"] > pc.metrics(project)["npv"]


def test_block_boxes_3d(project):
    boxes = pc.block_boxes_3d(project)
    assert len(boxes) == 12  # 4 panels x OB/PAY/REHAB
    pay = next(b for b in boxes if b["stage"] == "PAY" and b["pit"] == "P1" and b["panel"] == 1)
    assert pay["z_bottom"] == pytest.approx(-5.0) and pay["height"] == pytest.approx(3.0)
    assert pay["grade_g_m3"] == pytest.approx(0.35)
    ob = next(b for b in boxes if b["stage"] == "OB" and b["pit"] == "P1" and b["panel"] == 1)
    assert ob["z_bottom"] == pytest.approx(-2.0)  # OB sits on top of PAY
