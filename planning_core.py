"""Placer mine planning engine. No GUI imports. Volumes are bank m3 unless stated."""
import csv, json, math, random, sqlite3, statistics
from collections import defaultdict
from dataclasses import dataclass, field, fields, asdict
from datetime import date, timedelta

VERSION = "7.0"
TROY_G = 31.1034768
UNITS = ("g/m3", "mg/m3", "g/t", "mg/t")
STAGES = ("OB", "PAY", "REHAB")
HORIZONS = ("Daily", "Weekly", "Monthly", "Quarterly", "Yearly", "Life-of-Mine")

def convert(value, src, dst, density):
    if src not in UNITS or dst not in UNITS or density <= 0:
        raise ValueError("Bad grade unit or density")
    g = value / (1000 if src[:2] == "mg" else 1) * (density if src.endswith("/t") else 1)
    return g * (1000 if dst[:2] == "mg" else 1) / (density if dst.endswith("/t") else 1)

# ---------------- data model ----------------
@dataclass
class Block:
    pit: str = "P1"; panel: int = 1; stage: str = "PAY"
    area_m2: float = 1000.0; thickness_m: float = 2.0
    volume: float = 0.0          # 0 = area x thickness
    density: float = 1.8; swell: float = 1.25; gold_mg: float = 0.0
    clay_pct: float = 0.0; oversize_pct: float = 0.0
    confidence: str = "Indicated"; haul_km: float = 0.3
    depends_on: str = ""         # panels that must finish first: "P1:1;P1:2"
    x_m: float = 0.0; y_m: float = 0.0          # plan-view corner (local grid, metres)
    length_m: float = 0.0; width_m: float = 0.0 # 0 = square with side sqrt(area)
    @property
    def bank(self): return self.volume or self.area_m2 * self.thickness_m
    @property
    def g_m3(self): return self.gold_mg / 1000 / self.bank if self.bank else 0.0

@dataclass
class Fleet:
    name: str = "Excavator"; role: str = "dig"   # dig (excavator/dozer/loader) or haul (truck)
    count: int = 1; capacity_m3: float = 1.5     # bank m3 per cycle
    cycle_min: float = 0.5                       # haul: load+dump, travel added
    speed_kmh: float = 15.0; availability: float = 0.85; utilisation: float = 0.8
    fuel_lph: float = 25.0; maint_per_h: float = 15.0

@dataclass
class Labour:
    role: str = "Operator"; headcount: int = 1; wage_month: float = 500.0
    camp_food_month: float = 100.0; transport_ppe_month: float = 30.0

@dataclass
class Capex:
    item: str = "Plant"; amount: float = 0.0
    year: int = 0                 # 0 = initial, n = spent in mine year n
    replace_every: int = 0; salvage: float = 0.0

@dataclass
class SizeFraction:
    size: str = "-2 mm"; gold_share_pct: float = 100.0; recovery_pct: float = 85.0

@dataclass
class Scenario:
    name: str = "Base"; price_x: float = 1.0; grade_x: float = 1.0
    recovery_x: float = 1.0; opex_x: float = 1.0; capex_x: float = 1.0

@dataclass
class Settings:
    # calendar
    start: str = "2027-01-01"; shifts: int = 1; hours: float = 10.0; days_per_week: int = 6
    holidays: str = ""            # YYYY-MM-DD, comma separated
    wet_months: str = ""          # e.g. 7,8
    wet_factor: float = 0.5       # productive fraction in wet months (0 = stop)
    # relocation
    relocation_h: float = 20.0; relocation_cost: float = 0.0
    ramp_days: int = 0; ramp_factor: float = 0.7
    # plant, water, power
    feed_m3h: float = 100.0; plant_availability: float = 0.9
    clay_recovery_loss: float = 0.2   # % recovery points per 1% clay
    clay_rate_loss: float = 0.5       # % throughput per 1% clay
    water_m3_per_m3: float = 3.0; water_recycle_pct: float = 70.0; water_cost_m3: float = 0.05
    pond_m3: float = 3000.0; plant_diesel_lph: float = 30.0; fuel_price: float = 1.0
    # dilution, cut-off, stockpile
    dilution_pct: float = 5.0; mining_loss_pct: float = 5.0
    cutoff_g_m3: float = 0.0; process_stockpile: int = 0; rehandle_cost: float = 0.8
    # unit opex (USD per m3 unless stated)
    strip_cost: float = 1.0; mine_cost: float = 1.0; process_cost: float = 1.5
    haul_cost_m3km: float = 0.3; consumables_m3: float = 0.2; wear_screen_m3: float = 0.2
    oversize_cost_m3: float = 0.5; ga_day: float = 200.0; insurance_security_year: float = 10000.0
    escalation_pct: float = 0.0
    # environment
    rehab_cost_ha: float = 3000.0; topsoil_cost_m3: float = 0.0
    closure_cost: float = 0.0; closure_bond: float = 0.0
    # revenue and finance
    price_oz: float = 4000.0; fineness: float = 0.9; payability_pct: float = 99.0
    smelt_loss_pct: float = 1.0; refining_oz: float = 10.0; transport_g: float = 0.2
    royalty_pct: float = 5.0; tax_pct: float = 0.0; discount_pct: float = 10.0
    contingency_pct: float = 10.0; working_capital: float = 0.0
    # pit design basics
    slope_angle_deg: float = 35.0; bench_height_m: float = 3.0
    max_strip_ratio: float = 3.0; min_pit_width_m: float = 20.0

LISTS = {"blocks": Block, "fleet": Fleet, "labour": Labour, "capex": Capex,
         "fractions": SizeFraction, "scenarios": Scenario}

@dataclass
class Project:
    name: str = "New project"
    settings: Settings = field(default_factory=Settings)
    blocks: list = field(default_factory=list)
    fleet: list = field(default_factory=list)
    labour: list = field(default_factory=list)
    capex: list = field(default_factory=list)
    fractions: list = field(default_factory=list)
    scenarios: list = field(default_factory=list)

# ---------------- persistence / import ----------------
def make(cls, data):
    """Build a dataclass from strings or numbers, with readable errors."""
    out = {}
    for f in fields(cls):
        v = data.get(f.name)
        if v is None or v == "": continue
        kind = type(f.default)
        try: out[f.name] = kind(float(str(v).replace(",", ""))) if kind in (int, float) else str(v).strip()
        except ValueError: raise ValueError(f"{cls.__name__}.{f.name}: '{v}' is not a number")
    return cls(**out)

def from_dict(d):
    return Project(d.get("name", "Project"), make(Settings, d.get("settings", {})),
                   **{k: [make(c, x) for x in d.get(k, [])] for k, c in LISTS.items()})

def save_project(p, path):
    text = json.dumps(dict(asdict(p), version=VERSION), indent=1)
    if str(path).endswith(".db"):
        db = sqlite3.connect(path)
        with db:
            db.execute("CREATE TABLE IF NOT EXISTS project_v3(id INTEGER PRIMARY KEY, data TEXT)")
            db.execute("REPLACE INTO project_v3 VALUES(1,?)", (text,))
        db.close()
    else:
        with open(path, "w", encoding="utf-8") as fh: fh.write(text)

def load_project(path):
    if str(path).endswith(".db"):
        db = sqlite3.connect(path)
        text = None
        for table in ("project_v3", "project_v2"):
            try:
                row = db.execute(f"SELECT data FROM {table} WHERE id=1").fetchone()
                if row: text = row[0]; break
            except sqlite3.OperationalError: pass
        db.close()
        if text is None: raise ValueError("No project in this database")
    else:
        with open(path, encoding="utf-8") as fh: text = fh.read()
    return from_dict(json.loads(text))

def import_blocks(path):
    """CSV or XLSX with a header row using Block field names."""
    if str(path).lower().endswith(".csv"):
        with open(path, newline="", encoding="utf-8-sig") as fh: rows = list(csv.reader(fh))
    else:
        from openpyxl import load_workbook
        rows = [list(r) for r in load_workbook(path, data_only=True).active.iter_rows(values_only=True)]
    if not rows: raise ValueError("File is empty")
    head = [str(h).strip().lower() for h in rows[0]]
    if not {"pit", "panel", "stage"} <= set(head): raise ValueError("Header needs pit, panel, stage")
    return [make(Block, dict(zip(head, r))) for r in rows[1:] if any(v not in (None, "") for v in r)]

# ---------------- validation ----------------
def validate(p):
    s, errs = p.settings, []
    def need(ok, msg):
        if not ok: errs.append(msg)
    panels = {f"{b.pit}:{b.panel}" for b in p.blocks}
    need(p.blocks, "Add at least one block")
    for i, b in enumerate(p.blocks, 1):
        need(b.stage in STAGES, f"Block {i}: stage must be OB, PAY or REHAB")
        need(b.bank > 0 and b.density > 0 and b.swell >= 1, f"Block {i}: volume/density > 0, swell >= 1")
        need(b.gold_mg >= 0 and 0 <= b.clay_pct <= 100 and 0 <= b.oversize_pct <= 100 and b.haul_km >= 0,
             f"Block {i}: gold, clay, oversize or haul out of range")
        for d in filter(None, b.depends_on.split(";")):
            need(d.strip() in panels, f"Block {i}: unknown dependency {d}")
    for f in p.fleet:
        need(f.role in ("dig", "haul"), f"{f.name}: role must be dig or haul")
        need(f.count >= 0 and f.capacity_m3 > 0 and f.cycle_min > 0 and f.speed_kmh > 0
             and 0 < f.availability <= 1 and 0 < f.utilisation <= 1, f"{f.name}: check fleet values")
    need(any(f.role == "dig" and f.count > 0 for f in p.fleet), "Add at least one digging unit")
    need(p.fractions and sum(f.gold_share_pct for f in p.fractions) > 0, "Add recovery size fractions")
    need(all(0 <= f.recovery_pct <= 100 and f.gold_share_pct >= 0 for f in p.fractions), "Check size fractions")
    need(s.shifts > 0 and s.hours > 0 and s.shifts * s.hours <= 24, "Shifts x hours must be 1-24")
    need(1 <= s.days_per_week <= 7, "Days per week must be 1-7")
    need(s.feed_m3h > 0 and 0 < s.plant_availability <= 1, "Check plant feed rate and availability")
    need(0 <= s.wet_factor <= 1 and s.ramp_factor > 0, "Wet factor 0-1, ramp factor > 0")
    need(s.price_oz > 0 and s.discount_pct > -100, "Check gold price and discount rate")
    need(0 < s.slope_angle_deg < 90 and s.bench_height_m > 0 and s.max_strip_ratio > 0
         and s.min_pit_width_m >= 0, "Check pit design settings (slope, bench, strip ratio)")
    try:
        date.fromisoformat(s.start)
        [date.fromisoformat(x.strip()) for x in s.holidays.split(",") if x.strip()]
        months = {int(x) for x in s.wet_months.split(",") if x.strip()}
        need(months <= set(range(1, 13)), "Wet months must be 1-12")
        need(s.wet_factor > 0 or len(months) < 12, "No working months")
    except ValueError: errs.append("Dates must be YYYY-MM-DD and months 1-12")
    return errs

# ---------------- plant and schedule ----------------
def recovery(p, b):
    share = sum(f.gold_share_pct for f in p.fractions)
    base = sum(f.gold_share_pct * f.recovery_pct for f in p.fractions) / share / 100
    return max(0.0, min(1.0, base - b.clay_pct * p.settings.clay_recovery_loss / 100))

def fleet_rate(p, haul_km):
    """Bank m3/h: diggers, limited by trucks when trucks are listed."""
    rates = {"dig": 0.0, "haul": None}
    for f in p.fleet:
        cycle = f.cycle_min + (120 * haul_km / f.speed_kmh if f.role == "haul" else 0)
        r = f.count * f.capacity_m3 * 60 / cycle * f.availability * f.utilisation
        rates[f.role] = (rates[f.role] or 0) + r
    return rates["dig"] if not rates["haul"] else min(rates["dig"], rates["haul"])

def task_rate(p, stage, b):
    s = p.settings
    plant = s.feed_m3h * s.plant_availability * max(0.05, 1 - b.clay_pct * s.clay_rate_loss / 100)
    # plant sees diluted tonnage, so express its limit in in-situ bank m3
    plant /= (1 - s.mining_loss_pct / 100) * (1 + s.dilution_pct / 100)
    if stage == "STOCK": return plant
    rate = fleet_rate(p, b.haul_km)
    return min(rate, plant) if stage == "PAY" and b.g_m3 >= s.cutoff_g_m3 else rate

def schedule(p):
    """One mining front, finite capacity. Returns time slices."""
    s = p.settings
    off = {date.fromisoformat(x.strip()) for x in s.holidays.split(",") if x.strip()}
    wet = {int(x) for x in s.wet_months.split(",") if x.strip()}
    start = date.fromisoformat(s.start)
    pending = sorted(p.blocks, key=lambda b: (b.pit, b.panel, STAGES.index(b.stage)))
    out, day, shift, used, ramp_until, pit = [], 0, 0, 0.0, -1, None

    def run(b, stage, amount, rate):
        """amount is bank m3, or hours when b is None (relocation)."""
        nonlocal day, shift, used
        total = amount
        while amount > 1e-7:
            d = start + timedelta(day)
            cap = s.hours * (s.wet_factor if d.month in wet else 1)
            if d.weekday() >= s.days_per_week or d in off or cap <= 0:
                day, shift, used = day + 1, 0, 0.0
                continue
            r = rate * (s.ramp_factor if b and day < ramp_until else 1)
            h = min(cap - used, amount / r)
            q = h * r
            if h > 0:
                out.append(dict(day=day, date=d, shift=shift + 1, block=b, stage=stage,
                                hours=h, volume=q if b else 0.0, frac=q / total))
            amount -= q; used += h
            if used >= cap - 1e-9:
                shift, used = shift + 1, 0.0
                if shift >= s.shifts: day, shift = day + 1, 0

    while pending:
        def ready(x):
            deps = {d.strip() for d in x.depends_on.split(";") if d.strip()}
            return not any(f"{y.pit}:{y.panel}" in deps or ((y.pit, y.panel) == (x.pit, x.panel)
                           and STAGES.index(y.stage) < STAGES.index(x.stage)) for y in pending)
        b = next((x for x in pending if ready(x)), None)
        if b is None: raise ValueError("Circular panel dependency")
        if pit is not None and b.pit != pit:
            run(None, "MOVE", s.relocation_h, 1.0)
            ramp_until = day + s.ramp_days
        rate = task_rate(p, b.stage, b)
        if rate <= 0: raise ValueError("Fleet capacity is zero")
        run(b, b.stage, b.bank, rate)
        pit = b.pit
        pending.remove(b)
    if s.process_stockpile:
        for b in p.blocks:
            if b.stage == "PAY" and b.g_m3 < s.cutoff_g_m3:
                run(b, "STOCK", b.bank, task_rate(p, "STOCK", b))
    return out

# ---------------- economics ----------------
def period_key(d, day, horizon):
    return {"Daily": str(d), "Weekly": "%d-W%02d" % d.isocalendar()[:2], "Monthly": f"{d:%Y-%m}",
            "Quarterly": f"{d.year}-Q{(d.month + 2) // 3}", "Yearly": f"Y{day // 365 + 1:02d}",
            "Life-of-Mine": "LOM"}[horizon]

def operations(p, slices, horizon):
    """Physicals and operating costs per period."""
    s, rows = p.settings, defaultdict(lambda: defaultdict(float))
    start = date.fromisoformat(s.start)
    esc = lambda day: (1 + s.escalation_pct / 100) ** (day // 365)
    feed_x = (1 - s.mining_loss_pct / 100) * (1 + s.dilution_pct / 100)
    fleet_h = sum(f.count * (f.fuel_lph * f.utilisation * s.fuel_price + f.maint_per_h) for f in p.fleet)
    for t in slices:
        r, b, e = rows[period_key(t["date"], t["day"], horizon)], t["block"], esc(t["day"])
        r["hours"] += t["hours"]
        if b is None:
            r["relocation"] += s.relocation_cost * t["frac"] * e
            continue
        q, stage = t["volume"], t["stage"]
        if stage != "STOCK":
            unit = {"OB": s.strip_cost, "PAY": s.mine_cost, "REHAB": s.topsoil_cost_m3}[stage]
            r["moved_m3"] += q
            r["mining"] += q * unit * e
            r["haulage"] += q * b.swell * b.haul_km * s.haul_cost_m3km * e
            r["fleet"] += t["hours"] * fleet_h * e
        if stage == "OB": r["ob_m3"] += q
        if stage == "REHAB":
            ha = b.area_m2 * t["frac"] / 10000
            r["rehab_ha"] += ha
            r["rehab"] += ha * s.rehab_cost_ha * e
        if stage == "STOCK": r["rehandle"] += q * s.rehandle_cost * e
        if stage == "STOCK" or (stage == "PAY" and b.g_m3 >= s.cutoff_g_m3):
            feed = q * feed_x
            gold = b.gold_mg / 1000 * t["frac"] * (1 - s.mining_loss_pct / 100)
            r["feed_m3"] += feed
            r["gold_in_g"] += gold
            r["gold_g"] += gold * recovery(p, b) * (1 - s.smelt_loss_pct / 100)
            water = feed * s.water_m3_per_m3 * (1 - s.water_recycle_pct / 100) * s.water_cost_m3
            r["processing"] += (feed * (s.process_cost + s.consumables_m3 + s.wear_screen_m3)
                + feed * b.swell * b.oversize_pct / 100 * s.oversize_cost_m3 + water
                + t["hours"] * s.plant_diesel_lph * s.fuel_price) * e
    if slices:
        labour = sum(l.headcount * (l.wage_month + l.camp_food_month + l.transport_ppe_month)
                     for l in p.labour) * 12
        for day in range(slices[-1]["day"] + 1):   # fixed costs run on rest days too
            r, e = rows[period_key(start + timedelta(day), day, horizon)], esc(day)
            r["labour"] += labour / 365 * e
            r["ga"] += (s.ga_day + s.insurance_security_year / 365) * e
    keys = ("mining", "haulage", "fleet", "processing", "rehandle", "relocation", "labour", "ga")
    out = []
    for name, r in sorted(rows.items()):
        oz = r["gold_g"] / TROY_G
        revenue = oz * s.price_oz * s.fineness * s.payability_pct / 100
        selling = oz * s.refining_oz + r["gold_g"] * s.transport_g
        royalty = revenue * s.royalty_pct / 100
        opex = sum(r[k] for k in keys)
        out.append(dict(r, period=name, oz=oz, revenue=revenue, selling=selling, royalty=royalty,
                        opex=opex, margin=revenue - selling - royalty - opex - r["rehab"]))
    return out

def cash_flows(p, years):
    """Annual after-tax cash flow. Index 0 is time zero."""
    s, n = p.settings, len(years)
    cont = 1 + s.contingency_pct / 100
    initial = sum(c.amount for c in p.capex if c.year == 0) * cont
    cap = [0.0] * (n + 1)
    for c in p.capex:
        t = c.year
        if t > 0 and t <= n: cap[t] += c.amount * cont
        while c.replace_every > 0 and t + c.replace_every < n:
            t += c.replace_every; cap[t + 1] += c.amount * cont
    rows = [dict(period="Y00", operating=0.0, capex=initial, tax=0.0,
                 other=-(s.working_capital + s.closure_bond))]
    pool, losses = initial, 0.0
    for i, y in enumerate(years, 1):
        pool += cap[i]
        depreciation = pool / (n - i + 1); pool -= depreciation   # straight line to mine end
        taxable = y["margin"] - depreciation - losses
        losses = max(0.0, -taxable)
        other = 0.0
        if i == n:
            other = (sum(c.salvage for c in p.capex) + s.working_capital
                     + s.closure_bond - s.closure_cost)
        rows.append(dict(period=y["period"], operating=y["margin"], capex=cap[i],
                         tax=max(0.0, taxable) * s.tax_pct / 100, other=other))
    total = 0.0
    for r in rows:
        r["cash_flow"] = r["operating"] - r["capex"] - r["tax"] + r["other"]
        total += r["cash_flow"]; r["cumulative"] = total
    return rows

def npv(rate, flows): return sum(f / (1 + rate) ** t for t, f in enumerate(flows))

def irr(flows):
    lo, hi = -0.99, 1000.0
    a = npv(lo, flows)
    if a * npv(hi, flows) > 0: return None
    for _ in range(200):
        mid = (lo + hi) / 2; m = npv(mid, flows)
        if a * m <= 0: hi = mid
        else: lo, a = mid, m
    return (lo + hi) / 2

def payback(flows):
    total = flows[0]
    if total >= 0: return 0.0
    for t, f in enumerate(flows[1:], 1):
        if total + f >= 0: return t - 1 - total / f
        total += f
    return None

def flexed(p, price=1, grade=1, recov=1, opex=1, capex=1):
    q = from_dict(asdict(p)); s = q.settings
    s.price_oz *= price
    for k in ("strip_cost", "mine_cost", "process_cost", "haul_cost_m3km", "consumables_m3",
              "wear_screen_m3", "oversize_cost_m3", "ga_day", "insurance_security_year",
              "fuel_price", "rehandle_cost", "relocation_cost", "water_cost_m3"):
        setattr(s, k, getattr(s, k) * opex)
    for b in q.blocks: b.gold_mg *= grade
    for f in q.fractions: f.recovery_pct = min(100.0, f.recovery_pct * recov)
    for l in q.labour:
        l.wage_month *= opex; l.camp_food_month *= opex; l.transport_ppe_month *= opex
    for f in q.fleet: f.maint_per_h *= opex
    for c in q.capex: c.amount *= capex
    return q

def metrics(p, slices=None):
    s = p.settings
    slices = slices if slices is not None else schedule(p)
    years = operations(p, slices, "Yearly")
    cf = cash_flows(p, years)
    flows = [r["cash_flow"] for r in cf]
    tot = lambda k: sum(y.get(k, 0) for y in years)
    oz, feed = tot("oz"), tot("feed_m3")
    cash = tot("opex") + tot("selling") + tot("royalty")
    aisc = (cash + tot("rehab") + sum(r["capex"] for r in cf[1:]) + s.closure_cost) / oz if oz else None
    net_g = (s.price_oz * s.fineness * s.payability_pct / 100 * (1 - s.royalty_pct / 100)
             - s.refining_oz) / TROY_G - s.transport_g
    rec_g = tot("gold_g") / tot("gold_in_g") if tot("gold_in_g") else 0
    be = mc = None
    if feed and rec_g and net_g > 0:
        # In-situ break-even grade (g per bank m3), directly comparable with
        # cutoff_g_m3 / Block.g_m3. feed = bank x (1-mining loss) x
        # (1+dilution) and gold_in already excludes mining loss, so the
        # per-feed-m3 grade must be scaled by (1+dilution) to get the
        # in-situ grade. (V8.1 audit fix: previously understated by the
        # dilution factor, e.g. 5% low at 5% dilution.)
        dil = 1 + s.dilution_pct / 100
        be = (tot("opex") + tot("rehab")) / feed * dil / (net_g * rec_g)
        mc = (tot("processing") + tot("ga")) / feed * dil / (net_g * rec_g)
    return dict(npv=npv(s.discount_pct / 100, flows), irr=irr(flows), payback=payback(flows),
                oz=oz, gold_g=tot("gold_g"), revenue=tot("revenue"),
                cash_cost=cash / oz if oz else None, aisc=aisc,
                aisc_g=aisc / TROY_G if aisc is not None else None,
                margin_oz=(tot("revenue") / oz - aisc) if oz else None,
                price_g=s.price_oz / TROY_G, breakeven=be, marginal=mc,
                strip_ratio=tot("ob_m3") / (tot("moved_m3") - tot("ob_m3") - sum(
                    b.bank for b in p.blocks if b.stage == "REHAB")) if any(
                    b.stage == "PAY" for b in p.blocks) else None,
                water_demand_m3h=s.feed_m3h * s.water_m3_per_m3,
                makeup_water_m3h=s.feed_m3h * s.water_m3_per_m3 * (1 - s.water_recycle_pct / 100),
                mine_life_days=slices[-1]["day"] + 1 if slices else 0)

def sensitivity(p, delta=0.2):
    """{driver: (NPV at -delta, NPV at +delta)}; schedule is recalculated."""
    drivers = {"Gold price": "price", "Grade": "grade", "Recovery": "recov", "Opex": "opex", "Capex": "capex"}
    return {n: tuple(metrics(flexed(p, **{k: 1 + d}))["npv"] for d in (-delta, delta))
            for n, k in drivers.items()}

def scenarios(p):
    return [(c.name, metrics(flexed(p, c.price_x, c.grade_x, c.recovery_x, c.opex_x, c.capex_x)))
            for c in p.scenarios]

def block_table(p, unit):
    s, out = p.settings, []
    for b in p.blocks:
        pay = b.stage == "PAY"
        head = ("Block value",)
        value = -b.bank * {"OB": s.strip_cost, "PAY": s.mine_cost, "REHAB": s.topsoil_cost_m3}[b.stage]
        if pay and b.g_m3 >= s.cutoff_g_m3:
            # Same revenue basis as operations(): mining loss, plant
            # recovery, smelt loss, fineness, payability, royalty, selling
            # costs; processing charged per feed m3 (diluted), not bank m3.
            # (V8.1 audit fix: payability/smelt/selling were omitted and
            # process cost used bank m3, overstating direct value.)
            # Still a DIRECT value only: haulage, fleet, labour, G&A,
            # consumables/wear/water/oversize are excluded.
            gold = (b.gold_mg / 1000 * (1 - s.mining_loss_pct / 100)
                    * recovery(p, b) * (1 - s.smelt_loss_pct / 100))
            oz = gold / TROY_G
            revenue = oz * s.price_oz * s.fineness * s.payability_pct / 100
            selling = oz * s.refining_oz + gold * s.transport_g
            feed = b.bank * (1 - s.mining_loss_pct / 100) * (1 + s.dilution_pct / 100)
            value += (revenue * (1 - s.royalty_pct / 100) - selling
                      - feed * s.process_cost)
        out.append([b.pit, b.panel, b.stage, b.confidence, b.area_m2, b.thickness_m, b.bank,
                    b.bank * b.swell, b.bank * b.density, convert(b.g_m3, "g/m3", unit, b.density),
                    b.gold_mg / 1000, b.gold_mg / 1000 / TROY_G, value])
    return (["Pit", "Panel", "Stage", "Confidence", "Area m2", "Thick m", "Bank m3", "Loose m3",
             "Tonnes", f"Grade {unit}", "Gold g", "Gold oz", "Direct value USD"], out)

def grade_volume(p, steps=10):
    pay = [b for b in p.blocks if b.stage == "PAY"]
    top = max((b.g_m3 for b in pay), default=0)
    rows = []
    for i in range(steps):
        cut = top * i / steps
        sel = [b for b in pay if b.g_m3 >= cut]
        v, g = sum(b.bank for b in sel), sum(b.gold_mg / 1000 for b in sel)
        rows.append([cut, v, sum(b.bank * b.density for b in sel), g / v if v else 0.0, g])
    return rows

def export_excel(path, tables):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    wb = Workbook(); wb.remove(wb.active)
    for name, (head, rows) in tables.items():
        ws = wb.create_sheet(name[:31]); ws.append(head)
        for row in rows: ws.append(row)
        for c in ws[1]:
            c.font = Font(bold=True, color="FFFFFF"); c.fill = PatternFill("solid", fgColor="1F4E78")
            ws.column_dimensions[c.column_letter].width = 18
        for row in ws.iter_rows(min_row=2):
            for c in row:
                if isinstance(c.value, float): c.number_format = "#,##0.00"
        ws.freeze_panes = "A2"
        ws.oddFooter.center.text = f"Placer Mine Planner v{VERSION}"
    wb.save(path)

def sample_project():
    """Illustrative numbers only; every value is editable."""
    blocks = []
    for pit, panel, grade in (("P1", 1, 0.35), ("P1", 2, 0.22), ("P2", 1, 0.08), ("P2", 2, 0.30)):
        px, py = (panel - 1) * 120.0, 0.0 if pit == "P1" else 150.0
        for stage, thick in (("OB", 2.0), ("PAY", 3.0), ("REHAB", 0.3)):
            blocks.append(Block(pit, panel, stage, 10000, thick,
                gold_mg=grade * 10000 * thick * 1000 if stage == "PAY" else 0,
                clay_pct=8, oversize_pct=15, confidence="Measured" if panel == 1 else "Inferred",
                x_m=px, y_m=py, length_m=100.0, width_m=100.0))
    return Project("Sample placer project", Settings(wet_months="7,8", cutoff_g_m3=0.1, ramp_days=5,
                   relocation_cost=8000, closure_cost=25000, closure_bond=20000,
                   working_capital=50000, tax_pct=15), blocks,
        [Fleet("Excavator", "dig", 2), Fleet("Truck", "haul", 4, 10, 5, fuel_lph=18)],
        [Labour("Operator", 12), Labour("Supervisor", 2, 1200), Labour("Security", 4, 350)],
        [Capex("Wash plant", 400000, salvage=60000), Capex("Mobile fleet", 600000, salvage=100000),
         Capex("Camp and ponds", 100000)],
        [SizeFraction("+2 mm", 15, 95), SizeFraction("0.2-2 mm", 65, 90), SizeFraction("-0.2 mm", 20, 55)],
        [Scenario(), Scenario("Upside", 1.15, 1.1), Scenario("Downside", 0.85, 0.85, 0.95, 1.15, 1.1)])

# ---------------- v3: Monte Carlo ----------------
def _percentile(sorted_vals, q):
    if not sorted_vals: return None
    if len(sorted_vals) == 1: return sorted_vals[0]
    pos = q * (len(sorted_vals) - 1)
    lo, hi = int(math.floor(pos)), int(math.ceil(pos))
    return sorted_vals[lo] if lo == hi else sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (pos - lo)

def monte_carlo(p, trials=300, seed=42, price_sigma=0.15, grade_sigma=0.25,
                recovery_sigma=0.08, opex_sigma=0.15):
    """NPV distribution under lognormal uncertainty on price/grade/recovery/opex.

    Sigmas are relative standard deviations (0.15 = 15%). Recovery multiplier is
    applied through flexed() and capped at 100% there. The schedule timing is
    held fixed (rates do not change), so only economics vary per trial.
    Returns dict with npvs list, mean, stdev, p10/p50/p90, prob_positive, min, max.
    """
    if trials < 1: raise ValueError("trials must be >= 1")
    for name, sg in (("price", price_sigma), ("grade", grade_sigma),
                     ("recovery", recovery_sigma), ("opex", opex_sigma)):
        if sg < 0: raise ValueError(f"{name}_sigma must be >= 0")
    rng = random.Random(seed)
    def mult(sigma):
        return math.exp(rng.gauss(-sigma * sigma / 2, sigma)) if sigma else 1.0
    npvs = []
    for _ in range(trials):
        q = flexed(p, price=mult(price_sigma), grade=mult(grade_sigma),
                   recov=mult(recovery_sigma), opex=mult(opex_sigma))
        npvs.append(metrics(q)["npv"])
    ordered = sorted(npvs)
    return dict(trials=trials, seed=seed, npvs=npvs,
                mean=statistics.fmean(npvs),
                stdev=statistics.pstdev(npvs) if trials > 1 else 0.0,
                p10=_percentile(ordered, 0.10), p50=_percentile(ordered, 0.50),
                p90=_percentile(ordered, 0.90),
                prob_positive=sum(1 for v in npvs if v > 0) / trials,
                minimum=ordered[0], maximum=ordered[-1])

# ---------------- v3: drillhole / sample data + IDW ----------------
@dataclass
class Sample:
    hole_id: str = "DH1"; x: float = 0.0; y: float = 0.0
    depth_from: float = 0.0; depth_to: float = 1.0; grade_g_m3: float = 0.0
    @property
    def length(self): return self.depth_to - self.depth_from

_SAMPLE_ALIASES = {"hole_id": ("hole_id", "hole", "id", "dhid"),
                   "x": ("x", "easting", "east"), "y": ("y", "northing", "north"),
                   "depth_from": ("depth_from", "from", "from_m"),
                   "depth_to": ("depth_to", "to", "to_m"),
                   "grade_g_m3": ("grade_g_m3", "grade", "au_g_m3", "au")}

def import_samples(path):
    """CSV drillhole/sample intervals. Header: hole_id,x,y,depth_from,depth_to,grade_g_m3
    (common aliases accepted). Grade is g/m3."""
    with open(path, newline="", encoding="utf-8-sig") as fh:
        rows = [r for r in csv.reader(fh) if any(v.strip() for v in r)]
    if len(rows) < 2: raise ValueError("Sample file needs a header and at least one row")
    head = [h.strip().lower() for h in rows[0]]
    col = {}
    for field_name, aliases in _SAMPLE_ALIASES.items():
        col[field_name] = next((head.index(a) for a in aliases if a in head), None)
        if col[field_name] is None:
            raise ValueError(f"Sample header missing '{field_name}' (accepted: {', '.join(aliases)})")
    out = []
    for i, r in enumerate(rows[1:], 2):
        try:
            s = Sample(str(r[col["hole_id"]]).strip(),
                       *[float(str(r[col[k]]).replace(",", "")) for k in
                         ("x", "y", "depth_from", "depth_to", "grade_g_m3")])
        except (ValueError, IndexError):
            raise ValueError(f"Sample row {i}: non-numeric or missing value")
        if s.length <= 0: raise ValueError(f"Sample row {i}: depth_to must exceed depth_from")
        if s.grade_g_m3 < 0: raise ValueError(f"Sample row {i}: grade cannot be negative")
        out.append(s)
    return out

def composite_samples(samples):
    """Length-weighted grade per hole -> list of (hole_id, x, y, grade_g_m3, total_length)."""
    by_hole = {}
    for s in samples: by_hole.setdefault(s.hole_id, []).append(s)
    out = []
    for hole, ss in sorted(by_hole.items()):
        total = sum(s.length for s in ss)
        out.append((hole, ss[0].x, ss[0].y,
                    sum(s.grade_g_m3 * s.length for s in ss) / total, total))
    return out

def idw_grade(points, x, y, power=2.0, max_distance=None):
    """Inverse-distance-weighted grade at (x, y). points: (x, y, grade) tuples.
    Exact hit returns that grade. Returns None if no point within max_distance."""
    if power <= 0: raise ValueError("IDW power must be > 0")
    num = den = 0.0
    for px, py, g in points:
        d = math.hypot(px - x, py - y)
        if d < 1e-9: return g
        if max_distance is not None and d > max_distance: continue
        w = 1.0 / d ** power
        num += w * g; den += w
    return num / den if den else None

def block_centre(b):
    side = math.sqrt(b.area_m2) if b.area_m2 > 0 else 0.0
    length = b.length_m or side; width = b.width_m or side
    return b.x_m + length / 2, b.y_m + width / 2

def estimate_block_grades(p, samples, power=2.0, max_distance=None, apply=True):
    """IDW-estimate PAY block grades from composited holes at block centres.
    With apply=True, PAY gold_mg is updated. Returns rows:
    [pit, panel, centre_x, centre_y, old_grade_g_m3, new_grade_g_m3 or None]."""
    points = [(x, y, g) for _h, x, y, g, _l in composite_samples(samples)]
    if not points: raise ValueError("No samples to estimate from")
    rows = []
    for b in p.blocks:
        if b.stage != "PAY": continue
        cx, cy = block_centre(b)
        est = idw_grade(points, cx, cy, power, max_distance)
        rows.append([b.pit, b.panel, cx, cy, b.g_m3, est])
        if apply and est is not None:
            b.gold_mg = est * b.bank * 1000
    return rows

# ---------------- v3: panel layout (plan view) + pit design ----------------
def panel_layout(p):
    """One rectangle per pit/panel for the 2D plan view. Uses block x/y/length/width
    when set; panels without coordinates are auto-gridded so the view always works."""
    panels = {}
    for b in p.blocks:
        key = (b.pit, b.panel)
        d = panels.setdefault(key, dict(pit=b.pit, panel=b.panel, x=b.x_m, y=b.y_m,
                                        length=b.length_m, width=b.width_m,
                                        ob_m3=0.0, pay_m3=0.0, gold_g=0.0, area_m2=b.area_m2))
        if b.stage == "OB": d["ob_m3"] += b.bank
        if b.stage == "PAY": d["pay_m3"] += b.bank; d["gold_g"] += b.gold_mg / 1000
        d["area_m2"] = max(d["area_m2"], b.area_m2)
    pits = sorted({k[0] for k in panels})
    for d in panels.values():
        side = math.sqrt(d["area_m2"]) if d["area_m2"] > 0 else 100.0
        d["length"] = d["length"] or side; d["width"] = d["width"] or side
        if not d["x"] and not d["y"]:   # auto-grid: panel along x, pit along y
            d["x"] = (d["panel"] - 1) * (d["length"] + 20.0)
            d["y"] = pits.index(d["pit"]) * (d["width"] + 50.0)
        d["grade_g_m3"] = d["gold_g"] / d["pay_m3"] if d["pay_m3"] else 0.0
        d["strip_ratio"] = d["ob_m3"] / d["pay_m3"] if d["pay_m3"] else None
    return [panels[k] for k in sorted(panels)]

def pit_design_checks(p):
    """Basic geometric checks per panel: depth, benches, slope run, strip ratio.
    This is a sanity check, not a geotechnical design."""
    s = p.settings
    layout = {(d["pit"], d["panel"]): d for d in panel_layout(p)}
    rows = []
    for (pit, panel), d in sorted(layout.items()):
        depth = sum(b.thickness_m for b in p.blocks
                    if (b.pit, b.panel) == (pit, panel) and b.stage in ("OB", "PAY"))
        benches = math.ceil(depth / s.bench_height_m) if depth else 0
        slope_run = depth / math.tan(math.radians(s.slope_angle_deg)) if depth else 0.0
        floor_width = d["width"] - 2 * slope_run
        warnings = []
        if d["strip_ratio"] is not None and d["strip_ratio"] > s.max_strip_ratio:
            warnings.append(f"strip ratio {d['strip_ratio']:.2f} > max {s.max_strip_ratio}")
        if floor_width < s.min_pit_width_m:
            warnings.append(f"pit floor width {floor_width:.1f} m < min {s.min_pit_width_m} m "
                            f"(widen panel or flatten slope)")
        if d["pay_m3"] and d["grade_g_m3"] < s.cutoff_g_m3:
            warnings.append(f"grade {d['grade_g_m3']:.3f} g/m3 below cut-off {s.cutoff_g_m3}")
        rows.append(dict(pit=pit, panel=panel, depth_m=depth, benches=benches,
                         slope_angle_deg=s.slope_angle_deg, bench_height_m=s.bench_height_m,
                         slope_run_m=slope_run, panel_width_m=d["width"],
                         floor_width_m=floor_width, strip_ratio=d["strip_ratio"],
                         grade_g_m3=d["grade_g_m3"],
                         status="OK" if not warnings else "CHECK",
                         warnings="; ".join(warnings)))
    return rows

# ---------------- v3: PDF summary report ----------------
def export_pdf_report(path, p, mc=None, closure_plan=None):
    """Multi-page PDF summary via matplotlib (already a dependency)."""
    from matplotlib.backends.backend_pdf import PdfPages
    from matplotlib.figure import Figure
    from matplotlib.patches import Rectangle
    errors = validate(p)
    if errors: raise ValueError("\n".join(errors[:12]))
    slices = schedule(p)
    m = metrics(p, slices)
    cf = cash_flows(p, operations(p, slices, "Yearly"))
    sens = sensitivity(p)
    checks = pit_design_checks(p)
    fmt = lambda v, n=0: "n/a" if v is None else f"{v:,.{n}f}"
    with PdfPages(path) as pdf:
        fig = Figure(figsize=(8.27, 11.69)); ax = fig.add_axes([0, 0, 1, 1]); ax.axis("off")
        lines = [f"Placer / Alluvial Mine Plan — {p.name}", f"Planner v{VERSION}  |  Start {p.settings.start}", "",
                 f"NPV (USD): {fmt(m['npv'])}", f"IRR: {fmt(None if m['irr'] is None else m['irr']*100, 1)} %",
                 f"Payback (years): {fmt(m['payback'], 2)}", f"Mine life (days): {m['mine_life_days']}",
                 f"Gold recovered: {fmt(m['gold_g'])} g  ({fmt(m['oz'], 1)} oz)",
                 f"Revenue (USD): {fmt(m['revenue'])}", f"AISC (USD/oz): {fmt(m['aisc'])}",
                 f"Cash cost (USD/oz): {fmt(m['cash_cost'])}",
                 f"Break-even grade (g/m3): {fmt(m['breakeven'], 3)}",
                 f"Marginal cut-off (g/m3): {fmt(m['marginal'], 3)}",
                 f"Strip ratio (OB:pay): {fmt(m['strip_ratio'], 2)}",
                 f"Water demand / make-up (m3/h): {fmt(m['water_demand_m3h'], 1)} / {fmt(m['makeup_water_m3h'], 1)}", "",
                 "Sensitivity (NPV USD at -20% / +20%):"]
        lines += [f"  {k}: {fmt(v[0])} / {fmt(v[1])}" for k, v in sens.items()]
        if mc:
            lines += ["", f"Monte Carlo ({mc['trials']} trials): P10 {fmt(mc['p10'])} | "
                      f"P50 {fmt(mc['p50'])} | P90 {fmt(mc['p90'])} USD",
                      f"  Probability NPV > 0: {mc['prob_positive']*100:.1f} %"]
        lines += ["", "Pit design checks:"]
        lines += [f"  {r['pit']} panel {r['panel']}: depth {r['depth_m']:.1f} m, {r['benches']} benches, "
                  f"strip {fmt(r['strip_ratio'], 2)}, floor {r['floor_width_m']:.1f} m — {r['status']}"
                  + (f" ({r['warnings']})" if r["warnings"] else "") for r in checks]
        lines += ["", "Note: planning estimate only — not a substitute for geological",
                  "modelling, geotechnical design, or a feasibility study."]
        ax.text(0.07, 0.96, "\n".join(lines), va="top", family="monospace", fontsize=9.5)
        pdf.savefig(fig)
        fig = Figure(figsize=(8.27, 11.69)); axes = fig.subplots(2, 2)
        axes[0, 0].plot([r["period"] for r in cf], [r["cumulative"] for r in cf], marker="o")
        axes[0, 0].set_title("Cumulative cash flow (USD)"); axes[0, 0].tick_params(rotation=45)
        gv = grade_volume(p)
        axes[0, 1].plot([r[0] for r in gv], [r[1] for r in gv], marker=".")
        axes[0, 1].set_title("Grade-volume"); axes[0, 1].set_xlabel("Cut-off g/m3"); axes[0, 1].set_ylabel("Bank m3")
        ax = axes[1, 0]
        for d in panel_layout(p):
            ax.add_patch(Rectangle((d["x"], d["y"]), d["length"], d["width"],
                                   fill=False, edgecolor="tab:blue"))
            ax.text(d["x"] + d["length"] / 2, d["y"] + d["width"] / 2,
                    f"{d['pit']}:{d['panel']}\n{d['grade_g_m3']:.2f} g/m3",
                    ha="center", va="center", fontsize=7)
        ax.set_title("Panel plan view"); ax.set_xlabel("x (m)"); ax.set_ylabel("y (m)")
        ax.autoscale_view(); ax.set_aspect("equal", adjustable="datalim")
        if mc:
            axes[1, 1].hist(mc["npvs"], bins=25, color="tab:green")
            axes[1, 1].axvline(0, color="red", linestyle="--")
            axes[1, 1].set_title("Monte Carlo NPV (USD)")
        else:
            order = sorted(sens, key=lambda k: abs(sens[k][1] - sens[k][0]))
            for i, label in ((0, "-20%"), (1, "+20%")):
                axes[1, 1].barh(order, [sens[k][i] - m["npv"] for k in order], label=label)
            axes[1, 1].set_title("Tornado: change in NPV"); axes[1, 1].legend()
        fig.tight_layout(); pdf.savefig(fig)
        prod, clos = production_summary(p), closure_summary(p)
        fig = Figure(figsize=(8.27, 11.69)); ax = fig.add_axes([0, 0, 1, 1]); ax.axis("off")
        lines = [f"Production summary (life of mine) — {p.name}", "",
                 f"Overburden moved (bank m3): {fmt(prod['ob_m3'])}",
                 f"Pay material (bank m3): {fmt(prod['pay_m3'])}",
                 f"Plant feed (m3): {fmt(prod['feed_m3'])}",
                 f"Strip ratio (OB:pay): {fmt(prod['strip_ratio'], 2)}",
                 f"Head grade (g/m3): {fmt(prod['head_grade_g_m3'], 3)}",
                 f"Implied recovery (%): {fmt(prod['implied_recovery_pct'], 1)}",
                 f"Gold recovered: {fmt(prod['gold_recovered_g'])} g ({fmt(prod['oz'], 1)} oz)",
                 f"Revenue / opex / margin (USD): {fmt(prod['revenue'])} / {fmt(prod['opex'])} / {fmt(prod['margin'])}",
                 "", "Cut-off grade sensitivity (cut-off g/m3 -> NPV USD, oz):"]
        lines += [f"  {r['cutoff_g_m3']:.3f} -> {fmt(r['npv'])}, {fmt(r['oz'], 1)} oz"
                  for r in cutoff_sensitivity(p)]
        lines += ["", "Mine closure summary:",
                  f"  Rehabilitation area (ha): {fmt(clos['rehab_area_ha'], 2)}",
                  f"  Rehabilitation cost (USD): {fmt(clos['rehab_cost'])}",
                  f"  Closure cost (USD, due {clos['closure_due']}): {fmt(clos['closure_cost'])}",
                  f"  Closure bond (USD, posted at start, released {clos['bond_released']}): {fmt(clos['closure_bond'])}",
                  f"  Total closure liability (USD): {fmt(clos['total_closure_liability'])}",
                  "", "Plan horizons: short-term = first 3 months (weekly),",
                  "mid-term = first year (monthly), long-term = LOM (yearly).",
                  "Full horizon tables are in the Excel export / Plans tab."]
        ax.text(0.07, 0.96, "\n".join(lines), va="top", family="monospace", fontsize=9.5)
        pdf.savefig(fig)
        if closure_plan:
            import closure as cl
            q, c, cf2 = (closure_plan["quantities"], closure_plan["costs"],
                         closure_plan["cashflow"])
            fig = Figure(figsize=(8.27, 11.69)); ax = fig.add_axes([0, 0, 1, 1]); ax.axis("off")
            lines = [f"Mine closure plan & design — {p.name}", "",
                     f"Option: {q['option_label']}",
                     f"Pit void (m3): {fmt(q['void_m3'])}",
                     f"Backfill: {fmt(q['backfill_pct'], 0)} % = {fmt(q['backfill_bank_m3'])} bank m3 "
                     f"({fmt(q['backfill_loose_m3'])} loose m3)",
                     f"Fill level elevation (m): {fmt(q['fill_level_elev_m'], 1)}",
                     f"Remaining depth (m): {fmt(q['remaining_depth_m'], 1)}",
                     f"Regrade area (ha) at {fmt(q['final_slope_deg'], 0)} deg: {fmt(q['regrade_area_ha'], 2)}",
                     f"Revegetation area (ha): {fmt(q['revegetation_area_ha'], 2)}",
                     f"Topsoil (m3): {fmt(q['topsoil_m3'])}",
                     f"Pond area (ha) / volume (m3): {fmt(q['pond_area_ha'], 2)} / {fmt(q['pond_volume_m3'])}",
                     f"Material balance (m3): {fmt(q['material_balance_m3'])} — {q['material_status']}",
                     "", "Closure costs (USD):"]
            lines += [f"  {i['activity']}: {fmt(i['cost'])}" for i in c["items"]]
            lines += [f"  Contingency: {fmt(c['contingency'])}",
                      f"  Monitoring + water mgmt: {fmt(c['monitoring_total'])}",
                      f"  TOTAL liability: {fmt(c['total_liability'])}",
                      f"  Progressive (during mining): {fmt(c['progressive_cost'])}",
                      f"  Final closure + monitoring: {fmt(c['final_cost'])}",
                      f"  Bond / provision: {fmt(c['bond'])} (released mine year {cf2['bond_release_year']})",
                      f"  PV of closure plan: {fmt(cf2['pv_closure_plan'])}",
                      f"  NPV impact vs base allowance: {fmt(cf2['npv_impact'])}",
                      "", "Closure schedule (months from end of mining):"]
            lines += [f"  {a['activity']}: {a['start_month']:.0f} to {a['end_month']:.0f}"
                      for a in closure_plan["schedule"]]
            lines += ["", "Note: parametric closure landform estimate — not a regulatory",
                      "closure plan document or geotechnical stability analysis."]
            ax.text(0.07, 0.96, "\n".join(lines), va="top", family="monospace", fontsize=9.5)
            pdf.savefig(fig)
        # v6.1: NPV graphs page (same drawing as the NPV Graphs tab)
        import npv_graphs as ng
        fig = Figure(figsize=(8.27, 11.69), layout="constrained")
        ng.draw_npv_graphs(fig, p)
        pdf.savefig(fig)
    return path

# ---------------- v3: cut-off sensitivity, plan horizons, closure, production ----------------
def cutoff_sensitivity(p, cutoffs=None):
    """NPV / production at different cut-off grades (g/m3). Default: around break-even."""
    base = metrics(p)
    if cutoffs is None:
        be = base["breakeven"] or 0.1
        cutoffs = sorted({round(be * f, 4) for f in (0, 0.5, 0.75, 1.0, 1.25, 1.5, 2.0)})
    rows = []
    for cut in cutoffs:
        q = from_dict(asdict(p)); q.settings.cutoff_g_m3 = cut
        slices = schedule(q)
        m = metrics(q, slices)
        years = operations(q, slices, "Yearly")
        rows.append(dict(cutoff_g_m3=cut, npv=m["npv"], oz=m["oz"], aisc=m["aisc"],
                         breakeven=m["breakeven"], marginal=m["marginal"],
                         strip_ratio=m["strip_ratio"], mine_life_days=m["mine_life_days"],
                         feed_m3=sum(y.get("feed_m3", 0) for y in years),
                         revenue=m["revenue"]))
    return rows

def plan_horizons(p):
    """Short-term (first 3 months, weekly), mid-term (first year, monthly),
    long-term (life of mine, yearly) production/cost tables."""
    slices = schedule(p)
    return {
        "Short-term (3 months, weekly)": operations(p, [t for t in slices if t["day"] < 91], "Weekly"),
        "Mid-term (1 year, monthly)": operations(p, [t for t in slices if t["day"] < 365], "Monthly"),
        "Long-term (LOM, yearly)": operations(p, slices, "Yearly"),
    }

def production_summary(p):
    """Life-of-mine physicals and totals."""
    slices = schedule(p)
    years = operations(p, slices, "Yearly")
    m = metrics(p, slices)
    tot = lambda k: sum(y.get(k, 0) for y in years)
    pay_m3 = sum(b.bank for b in p.blocks if b.stage == "PAY")
    return dict(ob_m3=tot("ob_m3"), pay_m3=pay_m3, moved_m3=tot("moved_m3"),
                feed_m3=tot("feed_m3"), strip_ratio=m["strip_ratio"],
                gold_in_g=tot("gold_in_g"), gold_recovered_g=m["gold_g"], oz=m["oz"],
                head_grade_g_m3=tot("gold_in_g") / tot("feed_m3") if tot("feed_m3") else 0.0,
                implied_recovery_pct=(100 * m["gold_g"] / tot("gold_in_g")
                                      / (1 - p.settings.smelt_loss_pct / 100)
                                      if tot("gold_in_g") else 0.0),
                revenue=m["revenue"], opex=tot("opex"), margin=tot("margin"),
                npv=m["npv"], irr=m["irr"], payback=m["payback"], aisc=m["aisc"],
                breakeven_g_m3=m["breakeven"], marginal_g_m3=m["marginal"],
                mine_life_days=m["mine_life_days"], rehab_ha=tot("rehab_ha"))

def closure_summary(p):
    """Rehabilitation + closure costs, bond, and when they fall due.
    Closure cost and bond release are already in the final-year cash flow
    (see cash_flows); this is the readable summary of that module."""
    s = p.settings
    slices = schedule(p)
    years = operations(p, slices, "Yearly")
    rehab_ha = sum(y.get("rehab_ha", 0) for y in years)
    rehab_cost = sum(y.get("rehab", 0) for y in years)
    topsoil_m3 = sum(b.bank for b in p.blocks if b.stage == "REHAB")
    schedule_rows = [dict(period=y["period"], rehab_ha=y.get("rehab_ha", 0),
                          rehab_cost=y.get("rehab", 0)) for y in years
                     if y.get("rehab_ha", 0) or y.get("rehab", 0)]
    final_period = years[-1]["period"] if years else "n/a"
    schedule_rows.append(dict(period=f"{final_period} (closure)", rehab_ha=0.0,
                              rehab_cost=s.closure_cost))
    return dict(rehab_area_ha=rehab_ha, rehab_cost=rehab_cost,
                rehab_cost_per_ha=s.rehab_cost_ha, topsoil_m3=topsoil_m3,
                closure_cost=s.closure_cost, closure_bond=s.closure_bond,
                total_closure_liability=rehab_cost + s.closure_cost,
                bond_posted_at_start=s.closure_bond, bond_released=final_period,
                closure_due=final_period, schedule=schedule_rows)

def block_boxes_3d(p):
    """3D boxes per panel/stage for the 3D plan view. z=0 is surface, negative down:
    OB on top, PAY below it, REHAB as a thin cap back on surface."""
    layout = {(d["pit"], d["panel"]): d for d in panel_layout(p)}
    boxes = []
    for (pit, panel), d in sorted(layout.items()):
        stages = {b.stage: b for b in p.blocks if (b.pit, b.panel) == (pit, panel)}
        ob_t = stages["OB"].thickness_m if "OB" in stages else 0.0
        pay_t = stages["PAY"].thickness_m if "PAY" in stages else 0.0
        if "OB" in stages:
            boxes.append(dict(pit=pit, panel=panel, stage="OB", x=d["x"], y=d["y"],
                              length=d["length"], width=d["width"],
                              z_bottom=-ob_t, height=ob_t, grade_g_m3=0.0))
        if "PAY" in stages:
            boxes.append(dict(pit=pit, panel=panel, stage="PAY", x=d["x"], y=d["y"],
                              length=d["length"], width=d["width"],
                              z_bottom=-ob_t - pay_t, height=pay_t,
                              grade_g_m3=d["grade_g_m3"]))
        if "REHAB" in stages:
            boxes.append(dict(pit=pit, panel=panel, stage="REHAB", x=d["x"], y=d["y"],
                              length=d["length"], width=d["width"], z_bottom=0.0,
                              height=stages["REHAB"].thickness_m, grade_g_m3=0.0))
    return boxes
