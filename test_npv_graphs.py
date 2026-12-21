"""v6.1 NPV graphs: data correctness + headless render."""
import planning_core as pc
import npv_graphs as ng


def data():
    return ng.npv_graph_data(pc.sample_project())


def test_cumulative_discounted_ends_at_npv():
    p = pc.sample_project()
    d = ng.npv_graph_data(p)
    assert abs(d["cumulative_discounted"][-1] - pc.metrics(p)["npv"]) < 1e-6
    assert abs(d["base_npv"] - 75759.40) < 1.0
    assert d["years"][0] == 0 and len(d["years"]) == len(d["flows"])


def test_discounted_payback_after_undiscounted():
    d = data()
    assert d["payback"] is not None and d["discounted_payback"] is not None
    assert d["discounted_payback"] >= d["payback"]


def test_npv_vs_discount_rate_and_irr():
    d = data()
    assert d["rates_pct"][0] == 0 and d["rates_pct"][-1] == 30
    assert len(d["npv_by_rate"]) == 31
    # NPV falls as the discount rate rises (sample: one big inflow year)
    assert d["npv_by_rate"][0] > d["npv_by_rate"][-1]
    assert abs(d["irr"] - 0.1651) < 0.001
    # NPV at the IRR is ~0
    assert abs(pc.npv(d["irr"], d["flows"])) < 1.0
    # NPV at the base 10 % rate equals base NPV
    assert abs(d["npv_by_rate"][10] - d["base_npv"]) < 1e-6


def test_npv_vs_gold_price_breakeven():
    d = data()
    assert d["prices"][0] == 2000 and d["prices"][-1] == 6000
    assert d["npv_by_price"] == sorted(d["npv_by_price"])  # rises with price
    assert d["breakeven_price"] is not None
    assert 3000 < d["breakeven_price"] < d["base_price"]   # sample is profitable
    # NPV at the break-even price is ~0 (interpolated between plotted points)
    q = pc.flexed(pc.sample_project(), price=d["breakeven_price"] / d["base_price"])
    assert abs(pc.metrics(q)["npv"]) < 5000


def test_npv_vs_cutoff():
    d = data()
    assert len(d["cutoffs"]) == len(d["npv_by_cutoff"]) == 13
    assert d["cutoffs"][0] == 0
    assert d["best_cutoff_npv"] == max(d["npv_by_cutoff"])
    assert d["current_cutoff"] == 0.1


def test_tornado_matches_sensitivity():
    p = pc.sample_project()
    d = ng.npv_graph_data(p)
    assert d["sensitivity"] == pc.sensitivity(p, 0.2)
    assert set(d["sensitivity"]) == {"Gold price", "Grade", "Recovery", "Opex", "Capex"}


def test_npv_tables_for_excel():
    d = data()
    tables = ng.npv_tables(d)
    assert set(tables) == {"NPV cash flow", "NPV vs discount rate",
                           "NPV vs gold price", "NPV vs cut-off", "NPV tornado"}
    for head, rows in tables.values():
        assert head and rows and all(len(r) == len(head) for r in rows)
    assert len(tables["NPV vs discount rate"][1]) == 31


def test_usd_labels():
    assert ng.usd(75759) == r"\$75.8k"  # escaped for matplotlib
    assert ng.usd(-293564) == r"-\$293.6k"
    assert ng.usd(1_234_567) == r"\$1.23M"
    assert ng.usd(None) == "n/a"


def test_headless_render_six_graphs(tmp_path):
    import matplotlib
    matplotlib.use("Agg")
    from matplotlib.figure import Figure
    p = pc.sample_project()
    fig = Figure(figsize=(14, 16), layout="constrained")
    d = ng.draw_npv_graphs(fig, p)
    assert len(fig.axes) == 6
    titles = [ax.get_title() for ax in fig.axes]
    assert "Cumulative discounted" in titles[0]
    assert "discount rate" in titles[1]
    assert "gold price" in titles[2]
    assert "cut-off" in titles[3]
    assert "Tornado" in titles[4]
    assert "Annual cash flow" in titles[5]
    out = tmp_path / "npv.png"
    fig.savefig(out)
    assert out.stat().st_size > 10000
    assert d["base_npv"] > 0


def test_pdf_report_includes_npv_page(tmp_path):
    out = tmp_path / "report.pdf"
    pc.export_pdf_report(str(out), pc.sample_project())
    raw = out.read_bytes()
    assert raw.startswith(b"%PDF")
    # 4 pages without a closure plan: summary, charts, production, NPV graphs
    assert raw.count(b"/Type /Page") >= 4
