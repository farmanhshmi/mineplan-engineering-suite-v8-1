# MinePlan V8.1 — Engineering Calculations Reference

Formulas, units, assumptions and hand-checked reference examples for
`bench_design.py`, `planning_core.py` and `calc_reference.py`.
Verified by `test_bench_design.py` and `test_calculation_verification.py`.

> **Geometric design only — NOT geotechnical stability verification.**
> Bench/berm geometry in this software does not check slope stability,
> factor of safety, groundwater, or rock/soil mass strength. A qualified
> geotechnical study is required before construction.
> *Ye sirf geometric design hai, geotechnical stability ki tasdeeq nahi.*

## 1. Units and constants

| Quantity | Unit | Notes |
|---|---|---|
| Length / elevation | m | elevations on project datum |
| Volume | bank m³ | in-situ; loose = bank × swell (swell ≥ 1, e.g. 1.25) |
| Mass | t | tonnes = bank m³ × density (t/m³) |
| Grade | g/m³ (primary) | also mg/m³, g/t, mg/t |
| Gold | g, troy oz | 1 troy oz = **31.1034768 g** exactly |
| Area | m², ha | 1 ha = **10,000 m²** |
| Money | USD | price USD/troy oz |

### Grade conversion (density ρ in t/m³)

```
g/m3  = mg/m3 / 1000
g/m3  = g/t × ρ          (1 m³ weighs ρ tonnes)
g/m3  = mg/t / 1000 × ρ
```

Reference: 0.35 g/m³ at ρ = 1.8 → 350 mg/m³ = 0.19444 g/t = 194.44 mg/t.
Contained gold (g) = bank volume (m³) × grade (g/m³).
Example: 30,000 m³ × 0.35 g/m³ = 10,500 g = 337.58 oz; mass 54,000 t;
loose volume at swell 1.25 = 37,500 m³.

## 2. Bench geometry (`bench_design.py`)

Conventions: benches numbered **B1 (top) downwards**; section symmetric
about x = 0; berm listed for bench Bi is the catch-berm width at the toe
elevation of Bi (between Bi toe and B(i+1) crest); no berm below the
bottom bench (pit floor there).

```
face run_i      = h_i / tan(face angle_i)
wall run        = Σ face runs + Σ berms        (one side)
crest width     = floor width + 2 × wall run
depth           = Σ bench heights
floor elevation = surface elevation − depth
overall slope   = atan(depth / wall run)       (floor edge → surface crest)
inter-ramp      = atan(depth / wall run)       (bench stack; equals overall
                                                slope when no ramp is cut
                                                into the section)
bench stack angle_i = atan(h_i / (face run_i + berm below Bi))
section area    = shoelace over the stepped void polygon (exact)
prismatic volume      V = A × strike length L
average-end-area      V = (A1 + A2)/2 × L      (different end sections)
prismoidal            V = L/6 × (A1 + 4·Am + A2)
```

### Reference example (test case)

2 benches × 5 m, 60° faces, 3 m berm, 20 m floor, surface 100 m:

- face run = 5 / tan 60° = 2.886751 m
- wall run = 2 × 2.886751 + 3 = 8.773503 m
- crest width = 20 + 2 × 8.773503 = **37.547005 m**
- depth 10 m, floor elevation 90 m
- overall/inter-ramp = atan(10 / 8.773503) = **48.7379°** → warning (>45°)
- area by trapezoids: bottom layer (20 + 25.773503)/2 × 5 = 114.433757 m²;
  top layer (31.773503 + 37.547005)/2 × 5 = 173.301270 m²;
  total **287.735027 m²** (shoelace agrees exactly)
- prismatic volume at 100 m strike = **28,773.5 m³**
- B1 crest (18.774, 100), B1 toe (15.887, 95), B2 crest (12.887, 95),
  B2 toe (10.000, 90) — right wall; left wall mirrored.

### Validation (errors) and guidance (warnings)

Errors (`ValueError`): bench height ≤ 0; face angle ≤ 0 or ≥ 90°;
berm < 0; floor width ≤ 0; floor elevation ≥ surface elevation;
floor elevation inconsistent with surface − Σ heights (>0.01 m);
list lengths not matching bench count; strike length ≤ 0.

Warnings only (design still generates) — placer/alluvial guidance:
face angle > 70° (unrealistic in unconsolidated material);
overall slope > 45°; catch berm < bench height/3 or zero berm;
bench height > 15 m (excavator reach). These are rules of thumb for
review, **not** stability criteria.

Assumptions: symmetric walls, flat surface at surface elevation,
constant section along strike for prismatic volume, no ramp cut,
no topography variation across the section.

## 3. Recovery, strip ratio, fleet

```
weighted recovery = Σ(gold share_i × recovery_i) / Σ gold share_i
clay penalty      = clay % × loss points per 1% clay (percentage points)
strip ratio       = OB bank m3 / PAY bank m3
truck cycle (min) = load+dump + 120 × haul km / speed km/h   (round trip)
fleet rate        = count × capacity × 60/cycle × availability × utilisation
```

Reference: fractions 15%@95, 65%@90, 20%@55 → 83.75%; with 8% clay at
0.2 points/% → 82.15%. Sample project strip ratio = 80,000/120,000 = 0.667.
Truck 10 m³, 5 min load/dump, 1.5 km at 15 km/h → cycle 17 min →
24.0 bank m³/h at 85% availability, 80% utilisation.

Plant feed: `feed = bank × (1 − mining loss) × (1 + dilution)`;
gold to plant = contained × (1 − mining loss) (dilution is barren).
Water make-up = feed rate × water ratio × (1 − recycle %).
Reference: 100 m³/h × 3 m³/m³ = 300 m³/h demand, 90 m³/h make-up at 70% recycle.

## 4. Revenue and costs (`operations`)

```
gold sold (g) = contained × (1 − mining loss) × recovery × (1 − smelt loss)
oz            = gold sold / 31.1034768
revenue       = oz × price × fineness × payability %
selling       = oz × refining USD/oz + gold sold × transport USD/g
royalty       = revenue × royalty %
margin        = revenue − selling − royalty − opex − rehab
rehab cost    = area m2 / 10,000 × cost per ha
haulage       = bank m3 × swell × haul km × USD/loose-m3-km
```

Assumption: `fineness` is applied to recovered gold weight, i.e. the
recovered grams are treated as doré weight. If plant recovery already
reports fine gold, set fineness = 1.0. Labour/G&A/insurance are fixed
calendar costs (charged on rest days too); fleet fuel is charged on
operating hours × utilisation.

## 5. Finance (`cash_flows`, `npv`, `irr`, `payback`)

```
NPV  = Σ flow_t / (1 + r)^t        flow_0 at time zero, end-of-year discounting
IRR  = rate where NPV = 0          (bisection; None if no sign change)
payback = years to cumulative ≥ 0, linear interpolation in the payback year
```

Capex: initial (year 0) plus contingency %; sustaining/replacement capex
in its year (replacements land in the year after each replacement
interval — confirm against project convention). Depreciation is
straight-line over remaining mine life; tax losses carry forward.
Final year adds salvage + working capital + bond release − closure cost.

Reference: flows [−1000, 500, 500, 500] at 10% → NPV **243.426**.
Flows [−100, 60, 60] → IRR **13.0662%** (solve 60x + 60x² = 100,
x = 1/(1+r)). Flows [−100, 40, 40, 40] → payback **2.5 years**.

## 6. Cut-off grade, AISC (`metrics`)

```
net value per g = price × fineness × payability% × (1 − royalty%)
                  / 31.1034768 − refining/31.1034768 − transport
break-even grade (in-situ, g/bank m3)
                = (opex + rehab) / bank m3 processed
                  / (net value per g × overall recovery)
marginal grade  = (processing + G&A) basis, same form
overall recovery = gold sold / gold to plant (incl. smelt loss);
                   mining loss enters via feed/bank relationship
AISC (USD/oz)   = (opex + selling + royalty + rehab
                   + sustaining capex + closure cost) / oz
cash cost       = (opex + selling + royalty) / oz
```

AISC excludes initial capex, tax, working capital and salvage
(WGC-style sustaining basis). Marginal grade includes allocated G&A,
so it is a "processing + G&A" cut-off, not a pure incremental cost.

Reference (minimal project in tests): 30,000 bank m³ at 0.35 g/m³,
90% recovery, price 4,000 USD/oz, no losses/royalty/selling:
recovered 9,450 g = 303.824 oz; opex 75,000 USD;
cash cost = 75,000/303.824 = 246.85 USD/oz;
AISC with 20,000 sustaining + 5,000 closure = 100,000/303.824 = 329.14 USD/oz;
net value = 128.6028 USD/g; break-even = 2.50/(128.6028 × 0.90)
= **0.021601 g/m³**; marginal = **0.012960 g/m³**.

### V8.1 audit fixes (planning_core)

1. **Break-even/marginal grade basis.** Previously computed per feed m³
   (diluted), understating the in-situ grade by the dilution factor
   (5% low at 5% dilution) and not comparable with `cutoff_g_m3`.
   Now scaled by (1 + dilution) to g per bank m³. Sample project
   break-even: 0.111862 → 0.117455 g/m³. NPV/oz/AISC unchanged.
2. **Block direct value** (`block_table`). Previously omitted payability,
   smelt loss and selling costs, and charged processing per bank m³.
   Now uses the same revenue basis as `operations()` and processing per
   diluted feed m³. It remains a *direct* value only (excludes haulage,
   fleet, labour, G&A, consumables/wear/water/oversize).

Audit checked and found correct: grade conversions, troy oz, ha,
weighted recovery + clay penalty, strip ratio, truck cycle, NPV/IRR/
payback, depreciation/tax loss carry-forward, water make-up, rehab
area, AISC composition, sample-project regression values
(NPV ≈ 75,759 USD, 648.3 oz, 200 days).

## 7. Limitations

- Bench design is a symmetric 2D section; no ramp, topography, or
  geotechnical analysis. Prismatic volume assumes a constant section.
- Economics are annual end-of-year discounted; intra-year timing,
  financing, and price hedging are not modelled.
- Recovery/clay/dilution/loss factors are user assumptions, not
  metallurgical test results.
- IRR bisection returns one root; non-conventional cash flows can have
  multiple IRRs (check NPV profile).
