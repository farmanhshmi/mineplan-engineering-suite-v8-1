"""V8.1 calculation verification: planning_core vs hand-computed references.

Every expected value below is derived by hand in the comments (independent
of the code under test) and cross-checked against calc_reference.py.
See ENGINEERING-CALCULATIONS.md for formulas, units and assumptions.
"""
import math

import pytest

import calc_reference as cr
import planning_core as pc

TROY = 31.1034768


# ---------------- unit conversions ----------------

def test_troy_ounce_and_hectare_constants():
    assert pc.TROY_G == TROY == cr.TROY_OZ_G
    # 31.1034768 g = 1 troy oz; 1000 g = 32.1507466 oz
    assert cr.grams_to_troy_oz(TROY) == pytest.approx(1.0)
    assert cr.grams_to_troy_oz(1000) == pytest.approx(32.1507466, abs=1e-7)
    assert cr.troy_oz_to_grams(1) == TROY
    # 1 ha = 10,000 m2
    assert cr.m2_to_ha(25000) == pytest.approx(2.5)
    assert cr.ha_to_m2(4) == 40000


def test_grade_unit_conversions_hand_values():
    # 0.35 g/m3, density 1.8 t/m3:
    #   mg/m3 = 0.35 x 1000 = 350
    #   g/t   = 0.35 / 1.8  = 0.194444...
    #   mg/t  = 194.444...
    assert pc.convert(0.35, "g/m3", "mg/m3", 1.8) == pytest.approx(350)
    assert pc.convert(0.35, "g/m3", "g/t", 1.8) == pytest.approx(0.35 / 1.8)
    assert pc.convert(0.35, "g/m3", "mg/t", 1.8) == pytest.approx(350 / 1.8)
    # Reverse: 1 g/t at 1.8 t/m3 = 1.8 g/m3; 500 mg/t = 0.9 g/m3
    assert pc.convert(1, "g/t", "g/m3", 1.8) == pytest.approx(1.8)
    assert pc.convert(500, "mg/t", "g/m3", 1.8) == pytest.approx(0.9)
    # planning_core and calc_reference agree on every pair; round-trips exact
    for src in pc.UNITS:
        for dst in pc.UNITS:
            assert pc.convert(0.35, src, dst, 1.8) == pytest.approx(
                cr.grade_convert(0.35, src, dst, 1.8), rel=1e-12)
            assert pc.convert(pc.convert(0.35, src, dst, 1.8), dst, src, 1.8) \
                == pytest.approx(0.35)
    with pytest.raises(ValueError):
        pc.convert(1, "g/m3", "oz/t", 1.8)
    with pytest.raises(ValueError):
        pc.convert(1, "g/m3", "g/t", 0)


def test_contained_gold_tonnes_swell():
    # 30,000 bank m3 at 0.35 g/m3 = 10,500 g contained; x1.8 = 54,000 t;
    # swell 1.25 -> 37,500 loose m3 (matches sample block table row).
    assert cr.contained_gold_g(30000, 0.35) == pytest.approx(10500)
    assert cr.tonnes(30000, 1.8) == pytest.approx(54000)
    assert cr.loose_volume_m3(30000, 1.25) == pytest.approx(37500)
    head, rows = pc.block_table(pc.sample_project(), "g/m3")
    pay = next(r for r in rows if r[2] == "PAY")
    assert pay[6] == 30000 and pay[7] == pytest.approx(37500)
    assert pay[8] == pytest.approx(54000) and pay[10] == pytest.approx(10500)
    assert pay[11] == pytest.approx(10500 / TROY)


# ---------------- recovery / strip ratio ----------------

def test_weighted_recovery_and_clay_penalty():
    # (15x95 + 65x90 + 20x55)/100 = (1425+5850+1100)/100 = 83.75%
    fractions = [(15, 95), (65, 90), (20, 55)]
    assert cr.weighted_recovery_pct(fractions) == pytest.approx(83.75)
    p = pc.sample_project()
    block = next(b for b in p.blocks if b.stage == "PAY")   # clay 8%
    # 83.75% - 8 x 0.2 points = 82.15%
    assert pc.recovery(p, block) == pytest.approx(0.8215)
    assert cr.recovery_after_clay(0.8375, 8, 0.2) == pytest.approx(0.8215)
    block.clay_pct = 0
    assert pc.recovery(p, block) == pytest.approx(0.8375)


def test_strip_ratio_sample():
    # Sample: OB 4 panels x 10,000 m2 x 2 m = 80,000 m3;
    #         PAY 4 x 10,000 x 3 = 120,000 m3; ratio = 2/3.
    assert cr.strip_ratio(80000, 120000) == pytest.approx(2 / 3)
    assert cr.strip_ratio(80000, 0) is None
    p = pc.sample_project()
    assert pc.metrics(p)["strip_ratio"] == pytest.approx(2 / 3)
    assert pc.production_summary(p)["strip_ratio"] == pytest.approx(2 / 3)


def test_fleet_haul_cycle_hand_value():
    # Truck: 10 m3, load/dump 5 min, haul 1.5 km at 15 km/h:
    # round-trip travel = 2x1.5/15 h = 12 min; cycle = 17 min.
    # rate = 10 x 60/17 x 0.85 x 0.80 = 24.0 bank m3/h exactly.
    p = pc.sample_project()
    p.fleet = [pc.Fleet("Excavator", "dig", 10, 10, 0.5),
               pc.Fleet("Truck", "haul", 1, 10, 5, speed_kmh=15)]
    assert pc.fleet_rate(p, 1.5) == pytest.approx(24.0)


# ---------------- NPV / IRR / payback ----------------

def test_npv_hand_value():
    # -1000 + 500/1.1 + 500/1.1^2 + 500/1.1^3
    # = -1000 + 454.5455 + 413.2231 + 375.6574 = 243.4260
    flows = [-1000, 500, 500, 500]
    assert pc.npv(0.10, flows) == pytest.approx(243.4260, abs=1e-4)
    assert cr.npv(0.10, flows) == pytest.approx(pc.npv(0.10, flows))
    assert pc.npv(0.0, flows) == pytest.approx(500)   # undiscounted sum
    assert pc.npv(0.10, [-1000]) == -1000             # time zero, no discount


def test_irr_hand_value():
    # -100 + 60x + 60x^2 = 0, x = 1/(1+r):
    # x = (-60 + sqrt(60^2 + 4x60x100)) / 120 = 0.8844373 -> r = 13.0662%
    x = (-60 + math.sqrt(3600 + 24000)) / 120
    expected = 1 / x - 1
    assert expected == pytest.approx(0.130662, abs=1e-6)
    assert pc.irr([-100, 60, 60]) == pytest.approx(expected, abs=1e-9)
    assert cr.irr([-100, 60, 60]) == pytest.approx(expected, abs=1e-9)
    # NPV at the IRR is zero; no sign change -> None
    assert pc.npv(pc.irr([-100, 60, 60]), [-100, 60, 60]) == pytest.approx(0, abs=1e-6)
    assert pc.irr([100, 100]) is None
    assert pc.irr([-100, -50]) is None


def test_payback_hand_values():
    # -100, +40, +40, +40: cumulative -20 after year 2, needs 20/40 of year 3
    assert pc.payback([-100, 40, 40, 40]) == pytest.approx(2.5)
    assert cr.payback_years([-100, 40, 40, 40]) == pytest.approx(2.5)
    assert pc.payback([50, -10]) == 0.0
    assert pc.payback([-100, 10, 10]) is None


def test_cash_flows_depreciation_and_tax():
    # Capex 60,000 at t0, no contingency; margin 100,000/yr for 2 years.
    # Straight-line to mine end: depreciation 30,000/yr; taxable 70,000;
    # tax 10% = 7,000/yr. Flows: [-60,000, 93,000, 93,000].
    p = pc.Project("t", pc.Settings(contingency_pct=0, tax_pct=10,
                                    working_capital=0, closure_bond=0,
                                    closure_cost=0),
                   capex=[pc.Capex("Plant", 60000)])
    years = [dict(period="Y01", margin=100000), dict(period="Y02", margin=100000)]
    cf = pc.cash_flows(p, years)
    assert [r["cash_flow"] for r in cf] == pytest.approx([-60000, 93000, 93000])
    assert [r["tax"] for r in cf] == pytest.approx([0, 7000, 7000])
    assert cf[-1]["cumulative"] == pytest.approx(126000)


# ---------------- minimal project: AISC / cut-off by hand ----------------

def minimal_project(dilution_pct=0.0):
    """One PAY block, every cost either zero or a round number.

    Bank 30,000 m3 (10,000 m2 x 3 m), grade 0.35 g/m3 -> 10,500 g in situ.
    Recovery 90%, no mining loss / smelt loss / royalty / selling costs,
    price 4,000 USD/oz, fineness 1, payability 100%.
    Recovered gold = 9,450 g = 303.824 oz; revenue = 9,450/31.1034768x4000.
    Opex = mining 30,000x1.00 + processing feed x 1.50.
    """
    s = pc.Settings(
        dilution_pct=dilution_pct, mining_loss_pct=0, cutoff_g_m3=0,
        strip_cost=1.0, mine_cost=1.0, process_cost=1.5,
        haul_cost_m3km=0, consumables_m3=0, wear_screen_m3=0,
        oversize_cost_m3=0, ga_day=0, insurance_security_year=0,
        water_cost_m3=0, plant_diesel_lph=0, rehandle_cost=0,
        price_oz=4000, fineness=1.0, payability_pct=100, smelt_loss_pct=0,
        refining_oz=0, transport_g=0, royalty_pct=0, tax_pct=0,
        discount_pct=10, contingency_pct=0, working_capital=0,
        closure_cost=5000, closure_bond=0)
    block = pc.Block("P1", 1, "PAY", 10000, 3.0, gold_mg=0.35 * 30000 * 1000,
                     clay_pct=0, oversize_pct=0, haul_km=0)
    return pc.Project("minimal", s, [block],
                      [pc.Fleet("Excavator", "dig", 2, fuel_lph=0, maint_per_h=0)],
                      [], [pc.Capex("Initial", 100000, year=0),
                           pc.Capex("Sustaining", 20000, year=1)],
                      [pc.SizeFraction("all", 100, 90)], [])


def test_minimal_project_aisc_and_cutoff():
    m = pc.metrics(minimal_project())
    oz = 9450 / TROY                                   # 303.824 oz
    assert m["oz"] == pytest.approx(oz)
    assert m["revenue"] == pytest.approx(oz * 4000)
    # opex 75,000 (30k mining + 45k processing); cash cost = 75,000/oz
    assert m["cash_cost"] == pytest.approx(75000 / oz)
    # AISC adds sustaining capex 20,000 + closure 5,000 (initial 100k excluded):
    # (75,000 + 20,000 + 5,000)/oz = 100,000/oz
    assert m["aisc"] == pytest.approx(100000 / oz)
    assert cr.aisc_usd_per_oz(75000, 0, 0, 0, 20000, 5000, oz) \
        == pytest.approx(m["aisc"])
    # Break-even: net value/g = 4000/31.1034768 = 128.6028 USD/g;
    # cost per bank m3 = 75,000/30,000 = 2.50; recovery 0.90
    # grade = 2.50 / (128.6028 x 0.90) = 0.021601 g/m3
    net_g = 4000 / TROY
    assert m["breakeven"] == pytest.approx(2.50 / (net_g * 0.90), rel=1e-9)
    assert cr.cutoff_grade_g_m3(2.50, net_g, 0.90) == pytest.approx(m["breakeven"])
    # Marginal: processing only 45,000/30,000 = 1.50 USD/m3 (G&A is zero here)
    assert m["marginal"] == pytest.approx(1.50 / (net_g * 0.90), rel=1e-9)
    # NPV: t0 -100,000; year 1 margin (revenue-75,000) - sustaining 20,000
    # - closure 5,000, discounted 1 year at 10%.
    margin = oz * 4000 - 75000
    assert m["npv"] == pytest.approx(-100000 + (margin - 25000) / 1.1, rel=1e-9)


def test_breakeven_includes_dilution_basis_fix():
    # V8.1 audit fix: with 10% dilution, feed = 33,000 m3, processing
    # = 49,500, opex = 79,500. In-situ break-even grade must be
    # (79,500/30,000) / (net_g x 0.90) — per BANK m3, comparable with
    # cutoff_g_m3. The old per-feed-m3 formula was 1/1.1 = 9.1% too low.
    m = pc.metrics(minimal_project(dilution_pct=10.0))
    net_g = 4000 / TROY
    assert m["breakeven"] == pytest.approx((79500 / 30000) / (net_g * 0.90),
                                           rel=1e-9)
    assert m["marginal"] == pytest.approx((49500 / 30000) / (net_g * 0.90),
                                          rel=1e-9)
    # Gold/revenue unchanged by dilution (barren waste adds volume only)
    assert m["oz"] == pytest.approx(9450 / TROY)


def test_net_value_per_gram_hand_value():
    # Sample settings: price 4000, fineness 0.9, payability 99%,
    # royalty 5%, refining 10 USD/oz, transport 0.20 USD/g.
    # gross/g = 4000x0.9x0.99/31.1034768 = 114.5853; x0.95 = 108.8560;
    # minus 10/31.1034768 = 0.3215 and 0.20 -> 108.3345 USD/g.
    expected = 4000 * 0.9 * 0.99 / TROY * 0.95 - 10 / TROY - 0.20
    assert expected == pytest.approx(108.3345, abs=1e-4)
    assert cr.net_value_per_gram(4000, 0.9, 99, 5, 10, 0.2) \
        == pytest.approx(expected, rel=1e-12)


def test_block_direct_value_revenue_basis_fix():
    # V8.1 audit fix: block_table direct value now uses the same revenue
    # basis as operations() (payability, smelt loss, selling costs,
    # processing per diluted feed m3). Sample P1 PAY block by hand:
    #   gold sold = 10,500 x 0.95 (mining loss) x 0.8215 (recovery)
    #               x 0.99 (smelt) = 8,111.6 g
    #   revenue = 8,111.6/31.1034768 x 4000 x 0.9 x 0.99
    #   value = revenue x 0.95 (royalty) - selling - feed x 1.50
    #           - bank x 1.00 (mine cost); feed = 30,000x0.95x1.05
    p = pc.sample_project()
    _, rows = pc.block_table(p, "g/m3")
    value = next(r[12] for r in rows if r[0] == "P1" and r[2] == "PAY")
    gold = 10500 * 0.95 * 0.8215 * 0.99
    oz = gold / TROY
    revenue = oz * 4000 * 0.9 * 0.99
    selling = oz * 10 + gold * 0.2
    expected = revenue * 0.95 - selling - 30000 * 0.95 * 1.05 * 1.5 - 30000
    assert value == pytest.approx(expected, rel=1e-9)
    assert value < 826027      # old (overstated) value before the fix


def test_sample_project_regression_unchanged():
    # Audit fixes must not move NPV/oz/AISC of the sample project.
    m = pc.metrics(pc.sample_project())
    assert m["oz"] == pytest.approx(648.3, abs=1)
    assert m["npv"] == pytest.approx(75759, abs=100)
    assert m["mine_life_days"] == 200
    # Break-even now on in-situ basis: old 0.111862 x 1.05 dilution = 0.117455
    assert m["breakeven"] == pytest.approx(0.111862 * 1.05, abs=1e-5)
    assert m["breakeven"] > m["marginal"] > 0
    # Water: demand 100x3 = 300 m3/h; make-up after 70% recycle = 90 m3/h
    assert m["water_demand_m3h"] == pytest.approx(300)
    assert m["makeup_water_m3h"] == pytest.approx(90)


def test_rehab_area_hectares():
    # 4 panels x 10,000 m2 = 40,000 m2 = 4.0 ha; at 3,000 USD/ha = 12,000.
    clos = pc.closure_summary(pc.sample_project())
    assert clos["rehab_area_ha"] == pytest.approx(cr.m2_to_ha(40000))
    assert clos["rehab_cost"] == pytest.approx(12000)
