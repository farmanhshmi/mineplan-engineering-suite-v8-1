"""Mine closure plan & design for placer/alluvial pits. No GUI imports.

Parametric final-landform design on top of a pit_design.PitDesign:
  (a) "backfill"  - backfill the pit (default 100%) back to surface
  (b) "pond"      - partial backfill + pit lake / pond in the depression
  (c) "regrade"   - leave the void, regrade walls to a safe final slope

Quantities (backfill bank/loose, topsoil, regrade area, pond volume),
material balance (OB + returned tailings vs backfill needed), an
activity schedule (progressive rehab, demobilisation, backfill,
regrade, topsoil, seeding, water management, monitoring), activity
costs with editable rates, total liability, bond, and the NPV impact
versus the simple closure lump sum already in the planning cash flow.

This is a parametric planning tool. It is NOT a regulatory closure
plan document and NOT a geotechnical stability analysis. Volumes use
the pit area-vs-depth curve; the regrade wedge and pond use the same
curve, so they are estimates, not surveyed quantities.
"""
import math
from dataclasses import dataclass

import pit_design as pd

VERSION = "6.0"
OPTIONS = ("backfill", "pond", "regrade")
OPTION_LABELS = {
    "backfill": "Backfill to surface",
    "pond": "Partial backfill + pit pond",
    "regrade": "Leave void, regrade slopes",
}


@dataclass
class ClosureParams:
    option: str = "pond"               # backfill | pond | regrade
    backfill_pct: float = 40.0         # % of pit void backfilled (pond/regrade)
    final_slope_deg: float = 18.0      # regraded wall slope (safe angle)
    topsoil_thickness_m: float = 0.30
    pond_depth_m: float = 3.0          # water depth above backfill level
    revegetation_area_ha: float = 0.0  # 0 = auto (crest area)
    swell: float = 1.25                # loose / bank for backfill haulage
    ob_available_pct: float = 90.0     # % of OB dump still available
    tailings_return_pct: float = 85.0  # % of PAY returned as tailings fill
    progressive_pct: float = 30.0      # % of rehab done during mining
    # rates (USD, editable)
    backfill_rate_m3: float = 2.50     # per bank m3 placed
    regrade_rate_ha: float = 4000.0
    topsoil_rate_m3: float = 3.00
    seeding_rate_ha: float = 1500.0
    demobilisation_cost: float = 50000.0
    pond_works_cost: float = 30000.0   # bunds, spillway, fencing
    water_mgmt_cost_year: float = 10000.0
    monitoring_cost_year: float = 15000.0
    monitoring_years: int = 5
    contingency_pct: float = 15.0
    bond_pct_of_liability: float = 100.0
    # schedule rates
    backfill_rate_m3_month: float = 60000.0
    demobilisation_months: float = 2.0
    regrade_months: float = 3.0
    topsoil_months: float = 2.0
    seeding_months: float = 2.0


def validate_closure(p):
    errs = []
    if str(p.option).strip().lower() not in OPTIONS:
        errs.append("Closure option must be backfill, pond or regrade")
    if not 0 <= p.backfill_pct <= 100:
        errs.append("Backfill % must be 0-100")
    if not 3 < p.final_slope_deg < 60:
        errs.append("Final slope must be between 3 and 60 degrees")
    if p.topsoil_thickness_m < 0 or p.pond_depth_m < 0:
        errs.append("Topsoil thickness / pond depth cannot be negative")
    if p.swell < 1:
        errs.append("Swell must be >= 1")
    if not 0 <= p.progressive_pct <= 100:
        errs.append("Progressive % must be 0-100")
    if p.backfill_rate_m3_month <= 0:
        errs.append("Backfill rate m3/month must be > 0")
    if p.monitoring_years < 0:
        errs.append("Monitoring years cannot be negative")
    return errs


def _effective_backfill_pct(p):
    opt = str(p.option).strip().lower()
    if opt == "backfill":
        return 100.0
    if opt == "regrade":
        return min(p.backfill_pct, 20.0) if p.backfill_pct else 0.0
    return p.backfill_pct


def fill_level_depth(design, backfill_pct):
    """Depth below surface of the backfill top surface.

    Backfill fills the void from the floor up; find the level whose
    volume below it equals backfill_pct of the total void.
    """
    depth = design.params.depth_m
    if backfill_pct >= 100:
        return 0.0
    if backfill_pct <= 0:
        return depth
    total = pd.volume_between_depths(design, 0, depth)
    target = total * backfill_pct / 100.0
    lo, hi = 0.0, depth  # volume below lo..depth decreases as lo grows
    for _ in range(60):
        mid = (lo + hi) / 2
        if pd.volume_between_depths(design, mid, depth, steps=100) > target:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


_fill_cache = {}

def _fill_depth_cached(design, cp):
    key = (id(design), _effective_backfill_pct(cp))
    if key not in _fill_cache:
        _fill_cache.clear()
        _fill_cache[key] = fill_level_depth(design, key[1])
    return _fill_cache[key]


def landform_z(design, cp, x, y):
    """Final closure landform elevation at (x, y)."""
    p = design.params
    crest = design.rings[0].points
    if not pd.point_in_polygon(x, y, crest):
        return p.surface_elev_m
    d = pd.distance_to_polygon(x, y, crest)
    fill_z = p.surface_elev_m - _fill_depth_cached(design, cp)
    profile_z = p.surface_elev_m - d * math.tan(math.radians(cp.final_slope_deg))
    orig_z = max(p.surface_elev_m - p.depth_m,
                 p.surface_elev_m - d * math.tan(math.radians(design.overall_slope_deg)))
    return max(fill_z, profile_z, orig_z)


def closure_quantities(design, cp):
    errs = validate_closure(cp)
    if errs:
        raise ValueError("\n".join(errs))
    p = design.params
    opt = str(cp.option).strip().lower()
    vol = pd.design_volumes(design)
    void = vol["total_excavation_m3"]
    bf_pct = _effective_backfill_pct(cp)
    backfill_bank = void * bf_pct / 100.0
    fill_depth = fill_level_depth(design, bf_pct)
    # regrade wedge: extra fill where the flatter final slope sits above
    # the original wall. Approx: wall area x mean wedge thickness.
    crest_perim = sum(math.dist(a, b) for a, b in
                      zip(design.rings[0].points,
                          design.rings[0].points[1:] + design.rings[0].points[:1]))
    floor_perim = sum(math.dist(a, b) for a, b in
                      zip(design.rings[-1].points,
                          design.rings[-1].points[1:] + design.rings[-1].points[:1]))
    mean_perim = (crest_perim + floor_perim) / 2
    slope_len = p.depth_m / max(0.05, math.sin(math.radians(cp.final_slope_deg)))
    regrade_area_m2 = mean_perim * slope_len if opt != "backfill" else 0.0
    # cap regrade area at crest area (shallow wide pits)
    regrade_area_m2 = min(regrade_area_m2, design.crest_area_m2 * 1.5)
    reveg_ha = cp.revegetation_area_ha or design.crest_area_m2 / 10000.0
    topsoil_m3 = reveg_ha * 10000 * cp.topsoil_thickness_m
    # pond
    pond_volume = pond_area = 0.0
    water_z = None
    if opt == "pond" and cp.pond_depth_m > 0 and bf_pct < 100:
        water_depth = max(0.0, fill_depth - cp.pond_depth_m)
        pond_volume = pd.volume_between_depths(design, water_depth, fill_depth)
        pond_area = pd._area_at_depth(design, water_depth)
        water_z = p.surface_elev_m - water_depth
    # material balance
    ob_available = vol["ob_m3"] * cp.ob_available_pct / 100.0
    tailings_available = vol["pay_m3"] * cp.tailings_return_pct / 100.0
    material_available = ob_available + tailings_available
    balance = material_available - backfill_bank
    return dict(
        option=opt, option_label=OPTION_LABELS[opt],
        void_m3=void, backfill_pct=bf_pct,
        backfill_bank_m3=backfill_bank,
        backfill_loose_m3=backfill_bank * cp.swell,
        fill_level_depth_m=fill_depth,
        fill_level_elev_m=p.surface_elev_m - fill_depth,
        remaining_depth_m=fill_depth,
        regrade_area_ha=regrade_area_m2 / 10000.0,
        revegetation_area_ha=reveg_ha,
        topsoil_m3=topsoil_m3,
        pond_volume_m3=pond_volume, pond_area_m2=pond_area,
        pond_area_ha=pond_area / 10000.0, water_level_elev_m=water_z,
        ob_available_m3=ob_available, tailings_available_m3=tailings_available,
        material_available_m3=material_available,
        material_balance_m3=balance,
        material_status=("Surplus — extra material stays in dump / landform"
                         if balance >= 0 else
                         "DEFICIT — import fill or reduce backfill %"),
        crest_area_ha=design.crest_area_m2 / 10000.0,
        final_slope_deg=cp.final_slope_deg,
    )


def closure_schedule(design, cp, q=None, mine_years=1):
    """Activity list: progressive rehab during mining, then final closure.

    Times are months from the END of mining (negative = during mining).
    """
    q = q or closure_quantities(design, cp)
    acts = []
    prog_months = max(1, int(round(mine_years * 12)))
    if cp.progressive_pct > 0:
        acts.append(dict(activity="Progressive rehabilitation (during mining)",
                         start_month=-prog_months, duration_months=float(prog_months),
                         phase="progressive"))
    t = 0.0
    def add(name, months, phase="final"):
        nonlocal t
        months = max(0.1, float(months))
        acts.append(dict(activity=name, start_month=t, duration_months=months,
                         phase=phase))
        t += months
        return t
    add("Demobilisation (plant, camp, fleet removal)", cp.demobilisation_months)
    if q["backfill_bank_m3"] > 0:
        add("Backfill pit (OB + tailings)", q["backfill_bank_m3"] / cp.backfill_rate_m3_month)
    if q["regrade_area_ha"] > 0:
        add("Regrade slopes to final angle", cp.regrade_months)
    if q["option"] == "pond":
        add("Pond works (bunds, spillway, fencing)", 1.5)
    add("Topsoil spreading", cp.topsoil_months)
    add("Seeding / revegetation", cp.seeding_months)
    closure_end = t
    if cp.monitoring_years > 0:
        acts.append(dict(activity="Water management + monitoring",
                         start_month=closure_end,
                         duration_months=float(cp.monitoring_years * 12),
                         phase="monitoring"))
    for a in acts:
        a["end_month"] = a["start_month"] + a["duration_months"]
    return acts


def closure_costs(design, cp, q=None):
    q = q or closure_quantities(design, cp)
    rows = [
        ("Demobilisation", 1, "lump", cp.demobilisation_cost),
        ("Backfill (place + compact)", q["backfill_bank_m3"], "bank m3", cp.backfill_rate_m3),
        ("Regrade slopes", q["regrade_area_ha"], "ha", cp.regrade_rate_ha),
        ("Topsoil spreading", q["topsoil_m3"], "m3", cp.topsoil_rate_m3),
        ("Seeding / revegetation", q["revegetation_area_ha"], "ha", cp.seeding_rate_ha),
    ]
    if q["option"] == "pond":
        rows.append(("Pond works (bunds, spillway, fencing)", 1, "lump", cp.pond_works_cost))
    items = [dict(activity=n, quantity=qty, unit=u, rate=r, cost=qty * r)
             for n, qty, u, r in rows]
    subtotal = sum(i["cost"] for i in items)
    contingency = subtotal * cp.contingency_pct / 100.0
    monitoring_total = (cp.monitoring_cost_year + cp.water_mgmt_cost_year) * cp.monitoring_years
    total = subtotal + contingency + monitoring_total
    # progressive share applies to earthworks/rehab items, not demob/monitoring
    prog_base = sum(i["cost"] for i in items if i["activity"] != "Demobilisation")
    progressive = prog_base * cp.progressive_pct / 100.0
    final = total - progressive
    return dict(items=items, subtotal=subtotal, contingency=contingency,
                monitoring_total=monitoring_total, total_liability=total,
                progressive_cost=progressive, final_cost=final,
                bond=total * cp.bond_pct_of_liability / 100.0)


def closure_cashflow(design, cp, project=None, q=None, costs=None):
    """Yearly closure spend and NPV impact.

    Years are mine years (1 = first mining year). Progressive cost is
    spread over the mining years, final closure falls in the year after
    mining ends, monitoring in the years after that. If a planning
    project is given, NPV impact = PV(closure plan) - PV(closure lump
    sum + rehab already in the base cash flow), so it is the EXTRA
    cost of this plan versus the simple allowance. Bond is posted at
    time zero and released after monitoring.
    """
    import planning_core as pc
    q = q or closure_quantities(design, cp)
    costs = costs or closure_costs(design, cp, q)
    mine_years, discount = 1, 0.10
    base_pv = 0.0
    if project is not None:
        slices = pc.schedule(project)
        years = pc.operations(project, slices, "Yearly")
        mine_years = max(1, len(years))
        discount = project.settings.discount_pct / 100.0
        for i, y in enumerate(years, 1):
            base_pv += y.get("rehab", 0) / (1 + discount) ** i
        base_pv += project.settings.closure_cost / (1 + discount) ** mine_years
    rows = []
    for yr in range(1, mine_years + 1):
        rows.append(dict(year=yr, phase="progressive",
                         cost=costs["progressive_cost"] / mine_years))
    rows.append(dict(year=mine_years + 1, phase="final closure",
                     cost=costs["final_cost"] - costs["monitoring_total"]))
    mon_year = cp.monitoring_cost_year + cp.water_mgmt_cost_year
    for k in range(cp.monitoring_years):
        rows.append(dict(year=mine_years + 2 + k, phase="monitoring", cost=mon_year))
    pv = sum(r["cost"] / (1 + discount) ** r["year"] for r in rows)
    bond_release_year = mine_years + 1 + cp.monitoring_years
    bond_pv_cost = costs["bond"] - costs["bond"] / (1 + discount) ** bond_release_year
    return dict(rows=rows, mine_years=mine_years, discount_pct=discount * 100,
                pv_closure_plan=pv, pv_base_allowance=base_pv,
                npv_impact=-(pv - base_pv), bond=costs["bond"],
                bond_release_year=bond_release_year, bond_pv_cost=bond_pv_cost,
                total_liability=costs["total_liability"])


def closure_plan(design, cp, project=None):
    """Everything in one dict: quantities, schedule, costs, cash flow."""
    q = closure_quantities(design, cp)
    costs = closure_costs(design, cp, q)
    cf = closure_cashflow(design, cp, project, q, costs)
    sched = closure_schedule(design, cp, q, mine_years=cf["mine_years"])
    return dict(params=cp, quantities=q, costs=costs, cashflow=cf, schedule=sched)


def closure_tables(plan):
    """(head, rows) tables for Excel export / GUI."""
    q, c, cf = plan["quantities"], plan["costs"], plan["cashflow"]
    qty_rows = [
        ["Closure option", q["option_label"]],
        ["Pit void m3", q["void_m3"]],
        ["Backfill % of void", q["backfill_pct"]],
        ["Backfill bank m3", q["backfill_bank_m3"]],
        ["Backfill loose m3 (haulage)", q["backfill_loose_m3"]],
        ["Fill level elevation m", q["fill_level_elev_m"]],
        ["Remaining depth m", q["remaining_depth_m"]],
        ["Regrade area ha", q["regrade_area_ha"]],
        ["Revegetation area ha", q["revegetation_area_ha"]],
        ["Topsoil m3", q["topsoil_m3"]],
        ["Pond area ha", q["pond_area_ha"]],
        ["Pond volume m3", q["pond_volume_m3"]],
        ["Water level elevation m", q["water_level_elev_m"]],
        ["OB available m3", q["ob_available_m3"]],
        ["Tailings available m3", q["tailings_available_m3"]],
        ["Material balance m3 (+ surplus / - deficit)", q["material_balance_m3"]],
        ["Material status", q["material_status"]],
    ]
    cost_rows = [[i["activity"], i["quantity"], i["unit"], i["rate"], i["cost"]]
                 for i in c["items"]]
    cost_rows += [["Subtotal", None, None, None, c["subtotal"]],
                  ["Contingency", None, None, None, c["contingency"]],
                  ["Monitoring + water management (all years)", None, None, None,
                   c["monitoring_total"]],
                  ["TOTAL closure liability USD", None, None, None, c["total_liability"]],
                  ["  of which progressive (during mining)", None, None, None,
                   c["progressive_cost"]],
                  ["  of which final closure + monitoring", None, None, None,
                   c["final_cost"]],
                  ["Bond / provision USD", None, None, None, c["bond"]],
                  ["PV of closure plan USD", None, None, None, cf["pv_closure_plan"]],
                  ["NPV impact vs base allowance USD", None, None, None, cf["npv_impact"]]]
    sched_rows = [[a["activity"], a["phase"], a["start_month"], a["duration_months"],
                   a["end_month"]] for a in plan["schedule"]]
    cf_rows = [[r["year"], r["phase"], r["cost"]] for r in cf["rows"]]
    return {
        "Closure quantities": (["Item", "Value"], qty_rows),
        "Closure costs": (["Activity", "Quantity", "Unit", "Rate USD", "Cost USD"], cost_rows),
        "Closure schedule": (["Activity", "Phase", "Start month (0 = end of mining)",
                              "Duration months", "End month"], sched_rows),
        "Closure cashflow": (["Mine year", "Phase", "Cost USD"], cf_rows),
    }
