"""v7 tests: digitising, block modelling (IDW + ordinary kriging),
Lerchs-Grossmann pit optimisation on known small cases."""
import math

import numpy as np
import pytest

import digitising as dg
import block_model as bm
import pit_optimisation as po
import planning_core as pc


# ---------------- digitising ----------------
def test_snap():
    assert dg.snap(13.2, 5) == 15.0
    assert dg.snap(12.4, 5) == 10.0
    assert dg.snap(13.2, 0) == 13.2
    assert dg.snap_point(-7.6, 3.1, 5) == (-10.0, 5.0)


def test_string_area_length_polygon_text():
    s = dg.DigitisedString("CREST", z=100, closed=True,
                           points=[(0, 0), (100, 0), (100, 50), (0, 50)])
    assert s.area == 5000.0
    assert s.length == 300.0
    assert dg.polygon_text(s) == "0.00,0.00; 100.00,0.00; 100.00,50.00; 0.00,50.00"
    with pytest.raises(ValueError):
        dg.polygon_text(dg.DigitisedString(points=[(0, 0), (1, 1)]))


def test_string_save_load_roundtrip(tmp_path):
    strings = [dg.DigitisedString("CREST1", 100.0, True,
                                  [(0, 0), (100, 0), (100, 50)]),
               dg.DigitisedString("ROAD", 95.0, False, [(0, 0, 96), (50, 20, 94)])]
    for name in ("strings.json", "strings.csv"):
        path = tmp_path / name
        dg.save_strings(strings, path)
        back = dg.load_strings(path)
        assert [s.name for s in back] == ["CREST1", "ROAD"]
        assert back[0].closed and not back[1].closed
        assert back[0].xy() == [(0.0, 0.0), (100.0, 0.0), (100.0, 50.0)]
        assert back[1].xyz()[1] == (50.0, 20.0, 94.0)


def test_string_dxf_export(tmp_path):
    path = tmp_path / "strings.dxf"
    dg.export_dxf([dg.DigitisedString("CREST 1", 100, True,
                                      [(0, 0), (10, 0), (10, 10)])], path)
    text = path.read_text()
    assert "POLYLINE" in text and "CREST_1" in text and "EOF" in text


# ---------------- block modelling ----------------
def test_variogram_models():
    for model in bm.MODELS:
        vg = bm.Variogram(model=model, nugget=0.01, sill=0.09, range_m=50)
        assert vg.gamma(0) == 0.0
        assert vg.gamma(25) > vg.gamma(5) > 0
        assert vg.covariance(0) == pytest.approx(0.10)
    vg = bm.Variogram(model="spherical", nugget=0.0, sill=1.0, range_m=50)
    assert vg.gamma(50) == pytest.approx(1.0)
    assert vg.gamma(500) == pytest.approx(1.0)


def test_kriging_exact_at_sample_with_zero_nugget():
    xyz = np.array([[0, 0, 0], [50, 0, 0], [0, 50, 0], [50, 50, 0]], float)
    grades = np.array([0.1, 0.4, 0.2, 0.9])
    vg = bm.Variogram(nugget=0.0, sill=0.1, range_m=80)
    est, var = bm.krige_point(xyz, grades, np.array([50.0, 50.0, 0.0]), vg)
    assert est == pytest.approx(0.9, abs=1e-6)
    assert var == pytest.approx(0.0, abs=1e-6)


def test_kriging_constant_field():
    rng = np.random.default_rng(1)
    xyz = rng.uniform(-100, 100, size=(30, 3))
    grades = np.full(30, 0.35)
    est, _var = bm.kriging_estimate(xyz, grades, np.array([[0.0, 0.0, 0.0]]),
                                    bm.Variogram())
    assert est[0] == pytest.approx(0.35, abs=1e-8)  # unbiased: weights sum to 1


def test_idw_exact_and_distance():
    xyz = np.array([[0, 0, 0], [100, 0, 0]], float)
    grades = np.array([0.2, 0.6])
    est = bm.idw_estimate(xyz, grades, np.array([[0.0, 0, 0], [50.0, 0, 0]]))
    assert est[0] == 0.2
    assert est[1] == pytest.approx(0.4)
    far = bm.idw_estimate(xyz, grades, np.array([[500.0, 0, 0]]), max_distance=50)
    assert math.isnan(far[0])


def test_sample_deposit_and_model():
    samples = bm.sample_deposit_samples()
    assert len(samples) == 800
    assert len(pc.composite_samples(samples)) == 40
    grid = bm.GridParams()
    for method in ("kriging", "idw"):
        model = bm.estimate_model(samples, grid, method, bm.Variogram())
        s = model.summary(cutoff=0.10)
        assert s["estimated"] == s["blocks"] == 16 * 11 * 8
        assert 0 < s["ore_blocks"] < s["blocks"]
        assert 0.10 <= s["ore_grade"] <= s["max_grade"]
        rows = model.grade_tonnage()
        assert rows[0][1] >= rows[-1][1]          # volume falls as cut-off rises
        assert rows[0][3] <= rows[-1][3] + 1e-9   # grade rises


def test_block_model_csv_export(tmp_path):
    model = bm.estimate_model(bm.sample_deposit_samples(),
                              bm.GridParams(nx=4, ny=3, nz=2), "idw")
    path = tmp_path / "bm.csv"
    model.export_csv(path, cutoff=0.10)
    lines = path.read_text().strip().splitlines()
    assert len(lines) == 4 * 3 * 2 + 1
    assert "grade_g_m3" in lines[0] and "class" in lines[0]


# ---------------- pit optimisation ----------------
def test_max_closure_known_case():
    # node0 (+10) needs node1 (-3) and node2 (-9); node3 (+5) alone.
    # optimum: {0,1} = 7 plus {3} = 5 -> {0,1,3}; node2 excluded.
    values = np.array([10.0, -3.0, -9.0, 5.0])
    mask = po.max_closure(values, [(0, 1)])
    assert mask.tolist() == [True, True, False, True]
    # if 0 also needs 2, then 10-3-9 = -2 < 0, so only {3}
    mask = po.max_closure(values, [(0, 1), (0, 2)])
    assert mask.tolist() == [False, False, False, True]


def _tiny_model(grades):
    """grades: list per layer (top first) for a 1x1 column model."""
    grid = bm.GridParams(origin_x=0, origin_y=0, top_z=100, dx=20, dy=20,
                         dz=5, nx=1, ny=1, nz=len(grades))
    grade = np.array(grades, float).reshape(1, 1, len(grades))
    return bm.BlockModel(grid=grid, grade=grade, method="test")


def test_lg_column_known_case():
    # waste, rich ore, waste: pit must take waste above ore, stop below.
    model = _tiny_model([0.0, 1.0, 0.0])
    params = po.OptParams()
    mask = po.ultimate_pit(model, params, 1.0)
    assert mask.reshape(-1).tolist() == [True, True, False]
    stats = po.shell_stats(model, params, mask)
    assert stats["ore_m3"] == 2000.0 and stats["waste_m3"] == 2000.0
    assert stats["strip_ratio"] == 1.0 and stats["depth_m"] == 10.0
    # poor ore under thick waste: nothing mined
    model = _tiny_model([0.0, 0.0, 0.0, 0.05])
    mask = po.ultimate_pit(model, params, 1.0)
    assert not mask.any()


def test_precedence_offsets_slope():
    grid = bm.GridParams()  # 20x20x5 blocks
    steep = po.precedence_offsets(grid, 80)
    flat = po.precedence_offsets(grid, 25)
    assert (0, 0) in steep
    assert len(flat) >= len(steep)


def test_nested_shells_sample_deposit():
    model = bm.estimate_model(bm.sample_deposit_samples(), bm.GridParams(),
                              "kriging", bm.Variogram())
    params = po.OptParams()
    shells = po.nested_shells(model, params)
    assert [rf for rf, _m, _s in shells] == [0.5, 0.6, 0.7, 0.8, 0.9, 1.0]
    totals = [s["total_m3"] for _rf, _m, s in shells]
    assert totals == sorted(totals)               # nested: shells only grow
    for (rf1, m1, _), (rf2, m2, _) in zip(shells, shells[1:]):
        assert not (m1 & ~m2).any()               # smaller shell inside bigger
    final = shells[-1][2]
    assert final["ore_m3"] > 0 and final["value_usd"] > 0
    assert final["strip_ratio"] is not None and final["strip_ratio"] > 0
    hull = po.shell_crest_polygon(model, shells[-1][1])
    assert len(hull) >= 3


def test_shell_precedence_respected():
    model = bm.estimate_model(bm.sample_deposit_samples(), bm.GridParams(),
                              "idw")
    params = po.OptParams(slope_angle_deg=35)
    mask = po.ultimate_pit(model, params, 1.0)
    offsets = po.precedence_offsets(model.grid, 35)
    nx, ny, nz = mask.shape
    for i in range(nx):
        for j in range(ny):
            for k in range(1, nz):
                if mask[i, j, k]:
                    for di, dj in offsets:
                        pi, pj = i + di, j + dj
                        if 0 <= pi < nx and 0 <= pj < ny:
                            assert mask[pi, pj, k - 1]
