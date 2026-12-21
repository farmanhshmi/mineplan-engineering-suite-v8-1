"""Tests for the v6 mine closure plan & design module."""
import math

import pytest

import closure as cl
import pit_design as pd
import planning_core as pc


@pytest.fixture(scope="module")
def design():
    return pd.generate_design(pd.PitParams())


def test_backfill_to_surface(design):
    q = cl.closure_quantities(design, cl.ClosureParams(option="backfill"))
    assert q["backfill_pct"] == 100
    assert q["backfill_bank_m3"] == pytest.approx(q["void_m3"])
    assert q["remaining_depth_m"] == 0
    assert q["pond_volume_m3"] == 0
    # landform at centre is back at surface
    assert cl.landform_z(design, cl.ClosureParams(option="backfill"), 0, 0) == \
        pytest.approx(design.params.surface_elev_m)


def test_pond_partial_backfill(design):
    cp = cl.ClosureParams(option="pond", backfill_pct=40, pond_depth_m=3)
    q = cl.closure_quantities(design, cp)
    assert 0 < q["backfill_bank_m3"] < q["void_m3"]
    assert q["backfill_loose_m3"] > q["backfill_bank_m3"]  # swell
    assert q["pond_volume_m3"] > 0 and q["pond_area_ha"] > 0
    assert q["water_level_elev_m"] > q["fill_level_elev_m"]
    assert 0 < q["remaining_depth_m"] < design.params.depth_m


def test_regrade_no_backfill(design):
    cp = cl.ClosureParams(option="regrade", backfill_pct=0, final_slope_deg=18)
    q = cl.closure_quantities(design, cp)
    assert q["backfill_bank_m3"] == 0
    assert q["regrade_area_ha"] > 0
    # regraded 18 deg slope from crest sits above the old floor at centre
    zc = cl.landform_z(design, cp, 0, 0)
    assert design.params.surface_elev_m - design.params.depth_m < zc < \
        design.params.surface_elev_m


def test_fill_level_monotonic(design):
    depths = [cl.fill_level_depth(design, pct) for pct in (0, 25, 50, 75, 100)]
    assert depths == sorted(depths, reverse=True)
    assert depths[0] == design.params.depth_m and depths[-1] == 0


def test_material_balance(design):
    q = cl.closure_quantities(design, cl.ClosureParams(option="backfill"))
    assert q["material_available_m3"] == pytest.approx(
        q["ob_available_m3"] + q["tailings_available_m3"])
    assert q["material_balance_m3"] == pytest.approx(
        q["material_available_m3"] - q["backfill_bank_m3"])


def test_topsoil_and_reveg(design):
    cp = cl.ClosureParams(topsoil_thickness_m=0.3, revegetation_area_ha=10)
    q = cl.closure_quantities(design, cp)
    assert q["topsoil_m3"] == pytest.approx(10 * 10000 * 0.3)


def test_costs_split_and_bond(design):
    cp = cl.ClosureParams(progressive_pct=30)
    c = cl.closure_costs(design, cp)
    assert c["total_liability"] == pytest.approx(
        c["subtotal"] + c["contingency"] + c["monitoring_total"])
    assert c["progressive_cost"] + c["final_cost"] == pytest.approx(c["total_liability"])
    assert 0 < c["progressive_cost"] < c["total_liability"]
    assert c["bond"] == pytest.approx(c["total_liability"])  # 100% default


def test_schedule_order(design):
    acts = cl.closure_schedule(design, cl.ClosureParams(), mine_years=2)
    names = [a["activity"] for a in acts]
    assert names[0].startswith("Progressive")
    assert acts[0]["start_month"] == -24 and acts[0]["end_month"] == 0
    assert any("Backfill" in n for n in names)
    assert any("monitoring" in n.lower() for n in names)
    final = [a for a in acts if a["phase"] == "final"]
    for a, b in zip(final, final[1:]):
        assert b["start_month"] >= a["end_month"] - 1e-9


def test_cashflow_npv_impact(design):
    plan = cl.closure_plan(design, cl.ClosureParams(), pc.sample_project())
    cf = plan["cashflow"]
    assert cf["pv_closure_plan"] > 0
    assert cf["npv_impact"] == pytest.approx(
        -(cf["pv_closure_plan"] - cf["pv_base_allowance"]))
    assert cf["bond_release_year"] > cf["mine_years"]
    assert sum(r["cost"] for r in cf["rows"]) == pytest.approx(
        plan["costs"]["total_liability"], rel=1e-6)


def test_validation(design):
    with pytest.raises(ValueError):
        cl.closure_quantities(design, cl.ClosureParams(option="bogus"))
    with pytest.raises(ValueError):
        cl.closure_quantities(design, cl.ClosureParams(backfill_pct=150))


def test_closure_tables(design):
    plan = cl.closure_plan(design, cl.ClosureParams(), pc.sample_project())
    tables = cl.closure_tables(plan)
    assert set(tables) == {"Closure quantities", "Closure costs",
                           "Closure schedule", "Closure cashflow"}
    for head, rows in tables.values():
        assert head and rows


def test_render_closure_figure(design):
    import matplotlib
    matplotlib.use("Agg")
    import design_view as dv
    fig, exagg = dv.render_closure_figure(design, cl.ClosureParams())
    assert exagg >= 1
    assert len(fig.axes) >= 3
