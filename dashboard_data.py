"""Dashboard data layer for MinePlan Engineering Suite V8 (Stage 1).

No GUI imports. Every value comes from the existing planning_core backend
(metrics / production_summary / block data / settings). Nothing is hard-coded
demonstration data: if the project has not been calculated (or cannot be),
cards report value=None and the UI shows "No data".
"""
import planning_core as pc

VERSION = "8.0-stage1"

# (key, title, unit, format) — order is the card order on the dashboard.
CARDS = [
    ("mine_area_ha", "Total mine area", "ha", "{:,.2f}"),
    ("ore_t", "Ore tonnage (PAY)", "t", "{:,.0f}"),
    ("waste_t", "Waste tonnage (OB)", "t", "{:,.0f}"),
    ("strip_ratio", "Stripping ratio (OB:PAY, m3/m3)", "", "{:,.2f}"),
    ("mine_life_days", "Mine life", "days", "{:,.0f}"),
    ("daily_production_m3", "Daily production (moved)", "m3/day", "{:,.0f}"),
    ("plant_capacity_m3h", "Plant capacity (feed)", "m3/h", "{:,.0f}"),
    ("gold_recovery_pct", "Gold recovery (implied)", "%", "{:,.1f}"),
    ("water_m3h", "Water requirement (make-up)", "m3/h", "{:,.0f}"),
    ("opex_usd", "Operating cost (LOM opex)", "USD", "{:,.0f}"),
    ("npv_usd", "Project NPV", "USD", "{:,.0f}"),
    ("gold_oz", "Gold recovered", "oz", "{:,.0f}"),
]


def _tonnes(project, stage):
    return sum(b.bank * b.density for b in project.blocks if b.stage == stage)


def _mine_area_ha(project):
    """Unique panel footprint (pit:panel) so OB/PAY/REHAB of one panel count once."""
    seen = {}
    for b in project.blocks:
        seen[(b.pit, b.panel)] = max(seen.get((b.pit, b.panel), 0.0), b.area_m2)
    return sum(seen.values()) / 10000.0 if seen else None


def dashboard_values(project, calculated=True):
    """Return {key: value or None} for every dashboard card.

    calculated=False (or an invalid/empty project) -> all values None,
    which the UI renders as "No data".
    """
    values = {key: None for key, *_ in CARDS}
    if project is None or not calculated or not project.blocks:
        return values
    errors = pc.validate(project)
    if errors:
        raise ValueError("\n".join(errors[:12]))
    summary = pc.production_summary(project)
    m = pc.metrics(project)
    life = summary["mine_life_days"]
    values.update(
        mine_area_ha=_mine_area_ha(project),
        ore_t=_tonnes(project, "PAY"),
        waste_t=_tonnes(project, "OB"),
        strip_ratio=summary["strip_ratio"],
        mine_life_days=life,
        daily_production_m3=(summary["moved_m3"] / life) if life else None,
        plant_capacity_m3h=project.settings.feed_m3h,
        gold_recovery_pct=summary["implied_recovery_pct"],
        water_m3h=m["makeup_water_m3h"],
        opex_usd=summary["opex"],
        npv_usd=m["npv"],
        gold_oz=m["oz"],
    )
    return values


def format_card(key, value):
    """Human text for a card; 'No data' when not calculated."""
    if value is None:
        return "No data"
    fmt = next(f for k, _t, _u, f in CARDS if k == key)
    unit = next(u for k, _t, u, _f in CARDS if k == key)
    return (fmt.format(value) + (" " + unit if unit else "")).strip()
