"""NPV graphs (v6.1): data + matplotlib drawing for the "NPV Graphs" tab.

Six graphs, all in USD:
  1. Cumulative discounted cash flow (NPV curve) with discounted payback marked
  2. NPV vs discount rate (0-30 %) with IRR marked where NPV = 0
  3. NPV vs gold price with break-even price marked
  4. NPV vs cut-off grade with the current cut-off marked
  5. Tornado / sensitivity chart (price, grade, recovery, opex, capex +/-20 %)
  6. Annual cash-flow bars + cumulative (undiscounted) line

No GUI imports: the GUI passes its Figure in, the PDF export and the
headless preview render use the same drawing code.
"""
from dataclasses import asdict

import planning_core as pc


def usd(v):
    """Compact USD label: $75.8k, $1.23M, -$293.6k."""
    if v is None:
        return "n/a"
    sign = "-" if v < 0 else ""
    a = abs(v)
    if a >= 1_000_000:
        return f"{sign}\\${a / 1_000_000:,.2f}M"
    if a >= 1_000:
        return f"{sign}\\${a / 1_000:,.1f}k"
    return f"{sign}\\${a:,.0f}"


def _crossing(xs, ys):
    """First x where y crosses zero (linear interpolation), else None."""
    for (x0, y0), (x1, y1) in zip(zip(xs, ys), zip(xs[1:], ys[1:])):
        if y0 == 0:
            return x0
        if (y0 < 0) != (y1 < 0):
            return x0 + (x1 - x0) * (0 - y0) / (y1 - y0)
    return None


def npv_graph_data(p):
    """All series behind the six NPV graphs, computed from the project."""
    s = p.settings
    slices = pc.schedule(p)
    cf = pc.cash_flows(p, pc.operations(p, slices, "Yearly"))
    flows = [r["cash_flow"] for r in cf]
    years = list(range(len(flows)))            # 0 = time zero, 1..n mine years
    rate = s.discount_pct / 100
    discounted = [f / (1 + rate) ** t for t, f in enumerate(flows)]
    cum_disc, cum = [], []
    td = tu = 0.0
    for d, f in zip(discounted, flows):
        td += d; tu += f
        cum_disc.append(td); cum.append(tu)
    base_npv = cum_disc[-1] if cum_disc else 0.0
    disc_payback = pc.payback(discounted)      # payback on discounted flows
    irr = pc.irr(flows)

    rates = [i * 0.01 for i in range(31)]      # 0 % .. 30 %
    npv_by_rate = [pc.npv(r, flows) for r in rates]

    price_factors = [0.5 + 0.05 * i for i in range(21)]   # 50 % .. 150 %
    prices = [s.price_oz * f for f in price_factors]
    npv_by_price = [pc.metrics(pc.flexed(p, price=f))["npv"] for f in price_factors]
    breakeven_price = _crossing(prices, npv_by_price)

    be = pc.metrics(p, slices)["breakeven"] or 0.1
    top_grade = max((b.g_m3 for b in p.blocks if b.stage == "PAY"), default=0.0)
    cut_top = max(be * 2.5, top_grade * 1.1, s.cutoff_g_m3 * 1.5, 0.05)
    cutoffs = [cut_top * i / 12 for i in range(13)]
    cut_rows = pc.cutoff_sensitivity(p, cutoffs)
    npv_by_cutoff = [r["npv"] for r in cut_rows]
    best_i = max(range(len(cutoffs)), key=lambda i: npv_by_cutoff[i])

    sens = pc.sensitivity(p, 0.2)
    return dict(
        periods=[r["period"] for r in cf], years=years, flows=flows,
        discounted=discounted, cumulative_discounted=cum_disc,
        cumulative=cum, base_npv=base_npv, discount_pct=s.discount_pct,
        discounted_payback=disc_payback, payback=pc.payback(flows), irr=irr,
        rates_pct=[r * 100 for r in rates], npv_by_rate=npv_by_rate,
        prices=prices, npv_by_price=npv_by_price, base_price=s.price_oz,
        breakeven_price=breakeven_price,
        cutoffs=cutoffs, npv_by_cutoff=npv_by_cutoff,
        current_cutoff=s.cutoff_g_m3, breakeven_grade=be,
        best_cutoff=cutoffs[best_i], best_cutoff_npv=npv_by_cutoff[best_i],
        sensitivity=sens)


def npv_tables(d):
    """Excel-ready tables behind every NPV graph."""
    return {
        "NPV cash flow": (
            ["Year", "Period", "Cash flow USD", "Discounted USD",
             "Cumulative discounted USD (NPV curve)", "Cumulative USD"],
            [[t, per, f, disc, cd, cu] for t, per, f, disc, cd, cu in zip(
                d["years"], d["periods"], d["flows"], d["discounted"],
                d["cumulative_discounted"], d["cumulative"])]),
        "NPV vs discount rate": (
            ["Discount rate %", "NPV USD"],
            [[r, v] for r, v in zip(d["rates_pct"], d["npv_by_rate"])]),
        "NPV vs gold price": (
            ["Gold price USD/oz", "NPV USD"],
            [[pr, v] for pr, v in zip(d["prices"], d["npv_by_price"])]),
        "NPV vs cut-off": (
            ["Cut-off grade g/m3", "NPV USD"],
            [[c, v] for c, v in zip(d["cutoffs"], d["npv_by_cutoff"])]),
        "NPV tornado": (
            ["Driver", "NPV at -20% USD", "Base NPV USD", "NPV at +20% USD"],
            [[k, lo, d["base_npv"], hi] for k, (lo, hi) in d["sensitivity"].items()]),
    }


def _usd_axis(ax):
    from matplotlib.ticker import FuncFormatter
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _pos: usd(v)))


def draw_npv_graphs(fig, p, d=None):
    """Draw the six NPV graphs into fig (3 rows x 2 cols). Returns the data."""
    if d is None:
        d = npv_graph_data(p)
    fig.clear()
    axes = fig.subplots(3, 2)
    (a, b), (c, e), (f, g) = axes
    base = d["base_npv"]

    # 1. Cumulative discounted cash flow (NPV curve) + discounted payback
    a.plot(d["years"], d["cumulative_discounted"], marker="o", color="tab:blue",
           linewidth=2, label="Cumulative discounted")
    a.plot(d["years"], d["cumulative"], marker=".", color="grey", linestyle="--",
           label="Cumulative (undiscounted)")
    a.axhline(0, color="red", linestyle="--", linewidth=1)
    a.fill_between(d["years"], d["cumulative_discounted"], 0,
                   where=[v >= 0 for v in d["cumulative_discounted"]],
                   color="tab:green", alpha=0.15, interpolate=True)
    a.fill_between(d["years"], d["cumulative_discounted"], 0,
                   where=[v < 0 for v in d["cumulative_discounted"]],
                   color="tab:red", alpha=0.15, interpolate=True)
    if d["discounted_payback"] is not None:
        a.plot([d["discounted_payback"]], [0], marker="o", color="darkgreen",
               markersize=9, zorder=5)
        a.annotate(f"Discounted payback\n{d['discounted_payback']:.2f} years",
                   (d["discounted_payback"], 0), textcoords="offset points",
                   xytext=(-118, 12), fontsize=8, color="darkgreen")
    a.annotate(f"NPV = {usd(base)}", (d["years"][-1], base),
               textcoords="offset points", xytext=(-118, -20), fontsize=9,
               fontweight="bold", color="tab:blue")
    a.set_title(f"1. Cumulative discounted cash flow (NPV @ {d['discount_pct']:g}%)")
    a.set_xlabel("Mine year (0 = start)"); a.set_ylabel("USD")
    a.grid(alpha=0.3); a.legend(fontsize=7); _usd_axis(a)

    # 2. NPV vs discount rate, IRR marked
    b.plot(d["rates_pct"], d["npv_by_rate"], marker=".", color="tab:purple", linewidth=2)
    b.axhline(0, color="red", linestyle="--", linewidth=1)
    b.axvline(d["discount_pct"], color="tab:blue", linestyle=":", linewidth=1.2)
    b.plot([d["discount_pct"]], [base], marker="o", color="tab:blue", markersize=7)
    b.annotate(f"Base {d['discount_pct']:g}%: {usd(base)}",
               (d["discount_pct"], base), textcoords="offset points",
               xytext=(8, 8), fontsize=8, color="tab:blue")
    if d["irr"] is not None and d["irr"] * 100 <= 30:
        b.plot([d["irr"] * 100], [0], marker="o", color="darkgreen", markersize=9, zorder=5)
        b.annotate(f"IRR = {d['irr'] * 100:.1f}% (NPV = 0)",
                   (d["irr"] * 100, 0), textcoords="offset points",
                   xytext=(-110, -18), fontsize=8, color="darkgreen")
    elif d["irr"] is not None:
        b.annotate(f"IRR = {d['irr'] * 100:.1f}% (off chart)",
                   (0.98, 0.92), xycoords="axes fraction", ha="right",
                   fontsize=8, color="darkgreen")
    b.set_title("2. NPV vs discount rate")
    b.set_xlabel("Discount rate (%)"); b.set_ylabel("NPV (USD)")
    b.grid(alpha=0.3); _usd_axis(b)

    # 3. NPV vs gold price, break-even price marked
    c.plot(d["prices"], d["npv_by_price"], marker=".", color="darkgoldenrod", linewidth=2)
    c.axhline(0, color="red", linestyle="--", linewidth=1)
    c.axvline(d["base_price"], color="tab:blue", linestyle=":", linewidth=1.2)
    c.plot([d["base_price"]], [base], marker="o", color="tab:blue", markersize=7)
    c.annotate(f"Base \\${d['base_price']:,.0f}/oz: {usd(base)}",
               (d["base_price"], base), textcoords="offset points",
               xytext=(8, 8), fontsize=8, color="tab:blue")
    if d["breakeven_price"] is not None:
        c.plot([d["breakeven_price"]], [0], marker="o", color="darkgreen",
               markersize=9, zorder=5)
        c.annotate(f"Break-even price\n\\${d['breakeven_price']:,.0f}/oz",
                   (d["breakeven_price"], 0), textcoords="offset points",
                   xytext=(-95, -26), fontsize=8, color="darkgreen")
    c.set_title("3. NPV vs gold price")
    c.set_xlabel("Gold price (USD/oz)"); c.set_ylabel("NPV (USD)")
    c.grid(alpha=0.3); _usd_axis(c)

    # 4. NPV vs cut-off grade
    e.plot(d["cutoffs"], d["npv_by_cutoff"], marker="o", color="tab:green", linewidth=2)
    e.axhline(0, color="red", linestyle="--", linewidth=1)
    e.axvline(d["current_cutoff"], color="tab:blue", linestyle=":", linewidth=1.2)
    e.annotate(f"Current cut-off\n{d['current_cutoff']:.3f} g/m3",
               (d["current_cutoff"], base), textcoords="offset points",
               xytext=(8, -4), fontsize=8, color="tab:blue")
    e.plot([d["best_cutoff"]], [d["best_cutoff_npv"]], marker="*", color="darkorange",
           markersize=16, zorder=5)
    e.annotate(f"Best {d['best_cutoff']:.3f} g/m3: {usd(d['best_cutoff_npv'])}",
               (d["best_cutoff"], d["best_cutoff_npv"]), textcoords="offset points",
               xytext=(10, -16), fontsize=8, color="darkorange")
    if d["breakeven_grade"]:
        e.axvline(d["breakeven_grade"], color="grey", linestyle="--", linewidth=1)
        e.annotate(f"Break-even grade {d['breakeven_grade']:.3f} g/m3",
                   (d["breakeven_grade"], 0), textcoords="offset points",
                   xytext=(6, -30), fontsize=7.5, color="grey")
    e.set_title("4. NPV vs cut-off grade")
    e.set_xlabel("Cut-off grade (g/m3)"); e.set_ylabel("NPV (USD)")
    e.grid(alpha=0.3); _usd_axis(e)

    # 5. Tornado / sensitivity (+/-20 % around base NPV)
    sens = d["sensitivity"]
    order = sorted(sens, key=lambda k: abs(sens[k][1] - sens[k][0]))
    for i, (label, colour) in enumerate((("-20%", "tab:red"), ("+20%", "tab:green"))):
        f.barh(order, [sens[k][i] - base for k in order], label=label,
               color=colour, alpha=0.75)
    for k in order:
        lo, hi = sens[k]
        f.annotate(usd(lo), (lo - base, k), textcoords="offset points",
                   xytext=(-4, -3), ha="right", fontsize=7.5)
        f.annotate(usd(hi), (hi - base, k), textcoords="offset points",
                   xytext=(4, -3), ha="left", fontsize=7.5)
    f.axvline(0, color="black", linewidth=1)
    lo_x = min(v[0] - base for v in sens.values()); hi_x = max(v[1] - base for v in sens.values())
    pad = 0.28 * max(abs(lo_x), abs(hi_x), 1)
    f.set_xlim(lo_x - pad, hi_x + pad)
    f.set_title(f"5. Tornado: NPV change at +/-20% (base NPV {usd(base)})")
    f.set_xlabel("Change in NPV (USD)"); f.grid(alpha=0.3, axis="x")
    f.legend(fontsize=8)
    from matplotlib.ticker import FuncFormatter
    f.xaxis.set_major_formatter(FuncFormatter(lambda v, _pos: usd(v)))

    # 6. Annual cash-flow bars + cumulative line
    colours = ["tab:red" if v < 0 else "tab:green" for v in d["flows"]]
    g.bar(d["years"], d["flows"], width=0.55, color=colours, alpha=0.75, label="Annual cash flow")
    for t, v in zip(d["years"], d["flows"]):
        g.annotate(usd(v), (t, v), textcoords="offset points",
                   xytext=(0, 4 if v >= 0 else -12), ha="center", fontsize=7.5)
    g.plot(d["years"], d["cumulative"], marker="o", color="tab:blue",
           linewidth=2, label="Cumulative")
    g.axhline(0, color="red", linestyle="--", linewidth=1)
    if d["payback"] is not None:
        g.plot([d["payback"]], [0], marker="o", color="darkgreen", markersize=9, zorder=5)
        g.annotate(f"Payback {d['payback']:.2f} years", (d["payback"], 0),
                   textcoords="offset points", xytext=(8, -16), fontsize=8,
                   color="darkgreen")
    g.set_title("6. Annual cash flow + cumulative (USD)")
    g.set_xlabel("Mine year (0 = start)"); g.set_ylabel("USD")
    g.grid(alpha=0.3, axis="y"); g.legend(fontsize=7); _usd_axis(g)

    fig.suptitle(f"NPV Graphs — {p.name}  |  Base NPV {usd(base)} @ "
                 f"{d['discount_pct']:g}% discount", fontweight="bold")
    return d
