"""Independent engineering-calculation reference for MinePlan V8.1.

Small, transparent implementations of the key formulas used by
planning_core.py and bench_design.py, written directly from the textbook
definitions (see ENGINEERING-CALCULATIONS.md). Their purpose is
verification: test_calculation_verification.py checks planning_core
against hand-computed values, and these helpers against the same values,
so a formula error in either place shows up as a mismatch.

Units: metres, bank m3, grams, troy ounces, USD unless stated.
"""
import math

VERSION = "8.1"

TROY_OZ_G = 31.1034768        # grams per troy ounce (exact definition)
M2_PER_HA = 10_000.0          # square metres per hectare
MG_PER_G = 1_000.0

DISCLAIMER = ("Geometric slope design only — NOT geotechnical stability "
              "verification. Factor of safety, groundwater and rock-mass "
              "checks require a qualified geotechnical study.")


# ---------------- unit conversions ----------------

def grams_to_troy_oz(grams):
    return grams / TROY_OZ_G


def troy_oz_to_grams(oz):
    return oz * TROY_OZ_G


def m2_to_ha(area_m2):
    return area_m2 / M2_PER_HA


def ha_to_m2(area_ha):
    return area_ha * M2_PER_HA


def grade_convert(value, src, dst, density_t_m3):
    """Convert a gold grade between g/m3, mg/m3, g/t, mg/t.

    density_t_m3 is the in-situ (bank) bulk density: 1 m3 weighs
    density tonnes, so grade[g/m3] = grade[g/t] x density.
    Example: 0.35 g/m3 at 1.8 t/m3 = 350 mg/m3 = 0.1944 g/t = 194.4 mg/t.
    """
    units = ("g/m3", "mg/m3", "g/t", "mg/t")
    if src not in units or dst not in units:
        raise ValueError(f"Grade unit must be one of {units}")
    if density_t_m3 <= 0:
        raise ValueError("Density must be > 0 t/m3")
    # Step 1: express in g/m3.
    g_m3 = value
    if src.startswith("mg"):
        g_m3 = g_m3 / MG_PER_G
    if src.endswith("/t"):
        g_m3 = g_m3 * density_t_m3
    # Step 2: express g/m3 in the target unit.
    out = g_m3
    if dst.endswith("/t"):
        out = out / density_t_m3
    if dst.startswith("mg"):
        out = out * MG_PER_G
    return out


def contained_gold_g(volume_bank_m3, grade_g_m3):
    """In-situ contained gold: V x grade."""
    return volume_bank_m3 * grade_g_m3


def tonnes(volume_bank_m3, density_t_m3):
    return volume_bank_m3 * density_t_m3


def loose_volume_m3(bank_m3, swell_factor):
    """Loose (broken) volume = bank x swell (swell >= 1, e.g. 1.25)."""
    if swell_factor < 1:
        raise ValueError("Swell factor must be >= 1")
    return bank_m3 * swell_factor


# ---------------- recovery / strip ratio ----------------

def weighted_recovery_pct(fractions):
    """fractions: [(gold_share_pct, recovery_pct), ...] -> overall %.

    Example: (15% @95, 65% @90, 20% @55) ->
    (15*95 + 65*90 + 20*55)/100 = 83.75%.
    """
    share = sum(s for s, _ in fractions)
    if share <= 0:
        raise ValueError("Gold shares must sum to > 0")
    return sum(s * r for s, r in fractions) / share


def recovery_after_clay(base_recovery_fraction, clay_pct,
                        loss_points_per_clay_pct):
    """Clay penalty in recovery percentage points, clamped to [0, 1]."""
    return max(0.0, min(1.0, base_recovery_fraction
                        - clay_pct * loss_points_per_clay_pct / 100.0))


def strip_ratio(ob_bank_m3, pay_bank_m3):
    """Overburden : pay ratio (bank m3 basis). None if no pay."""
    if pay_bank_m3 <= 0:
        return None
    return ob_bank_m3 / pay_bank_m3


# ---------------- finance ----------------

def npv(rate, flows):
    """NPV with flows[0] at time 0, flows[t] discounted t years (end-year)."""
    return sum(f / (1 + rate) ** t for t, f in enumerate(flows))


def irr(flows, lo=-0.99, hi=10.0):
    """IRR by bisection; None if NPV does not change sign on (lo, hi)."""
    a, b = npv(lo, flows), npv(hi, flows)
    if a == 0:
        return lo
    if a * b > 0:
        return None
    for _ in range(200):
        mid = (lo + hi) / 2
        m = npv(mid, flows)
        if a * m <= 0:
            hi = mid
        else:
            lo, a = mid, m
    return (lo + hi) / 2


def payback_years(flows):
    """Undiscounted payback, linear interpolation inside the payback year."""
    total = flows[0]
    if total >= 0:
        return 0.0
    for t, f in enumerate(flows[1:], 1):
        if total + f >= 0:
            return t - 1 - total / f
        total += f
    return None


def net_value_per_gram(price_oz, fineness=1.0, payability_pct=100.0,
                       royalty_pct=0.0, refining_oz=0.0, transport_g=0.0):
    """Net USD received per gram of recovered (post-smelt-loss) gold.

    revenue/g = price x fineness x payability / 31.1034768, less royalty
    on revenue, less refining (per oz) and transport (per g).
    """
    gross_g = price_oz * fineness * payability_pct / 100.0 / TROY_OZ_G
    return gross_g * (1 - royalty_pct / 100.0) - refining_oz / TROY_OZ_G \
        - transport_g


def cutoff_grade_g_m3(cost_per_bank_m3, net_usd_per_g, recovery_fraction,
                      smelt_loss_pct=0.0, mining_loss_pct=0.0):
    """In-situ break-even grade: cost / (net value per g x overall recovery).

    Overall recovery from in-situ gold to sold gold =
    (1 - mining loss) x plant recovery x (1 - smelt loss).
    Dilution does not change contained gold; it only adds feed volume,
    so it enters through cost_per_bank_m3 if processing is charged per
    feed m3 (feed = bank x (1-loss) x (1+dilution)).
    """
    overall = (1 - mining_loss_pct / 100.0) * recovery_fraction \
        * (1 - smelt_loss_pct / 100.0)
    if net_usd_per_g <= 0 or overall <= 0:
        raise ValueError("Net value per gram and recovery must be > 0")
    return cost_per_bank_m3 / (net_usd_per_g * overall)


def aisc_usd_per_oz(opex, selling, royalty, rehab, sustaining_capex,
                    closure_cost, oz):
    """All-in sustaining cost per ounce (WGC-style, excl. initial capex/tax)."""
    if oz <= 0:
        return None
    return (opex + selling + royalty + rehab + sustaining_capex
            + closure_cost) / oz


# ---------------- bench geometry reference ----------------

def face_run_m(height_m, face_angle_deg):
    """Horizontal run of one bench face: h / tan(angle)."""
    if height_m <= 0 or not (0 < face_angle_deg < 90):
        raise ValueError("Height > 0 and 0 < face angle < 90 required")
    return height_m / math.tan(math.radians(face_angle_deg))


def wall_run_m(heights, face_angles_deg, berms_below):
    """One wall: sum of face runs + sum of berms (no berm below last bench)."""
    runs = sum(face_run_m(h, a) for h, a in zip(heights, face_angles_deg))
    return runs + sum(berms_below[:max(0, len(heights) - 1)])


def crest_width_m(floor_width_m, heights, face_angles_deg, berms_below):
    return floor_width_m + 2 * wall_run_m(heights, face_angles_deg, berms_below)


def overall_slope_deg(depth_m, wall_run):
    return math.degrees(math.atan2(depth_m, wall_run))


def section_area_trapezoids(floor_width_m, heights, face_angles_deg, berms_below):
    """Void area by stacking one trapezoid per bench layer (bottom-up).

    Independent cross-check of bench_design's shoelace area: layer i has
    bottom width w, top width w + 2 x face_run_i, height h_i; the next
    layer starts wider by 2 x berm below the bench above.
    """
    n = len(heights)
    width = floor_width_m
    area = 0.0
    for idx in range(n - 1, -1, -1):           # bottom bench first
        run = face_run_m(heights[idx], face_angles_deg[idx])
        top_width = width + 2 * run
        area += (width + top_width) / 2.0 * heights[idx]
        width = top_width
        if idx > 0:
            width += 2 * berms_below[idx - 1]
    return area
