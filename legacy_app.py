"""PyQt6 GUI for planning_core."""
import sys
from dataclasses import fields, asdict
from PyQt6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QFormLayout, QGridLayout, QTabWidget, QTableWidget, QTableWidgetItem, QComboBox, QPushButton,
    QLineEdit, QLabel, QFileDialog, QMessageBox, QScrollArea, QGroupBox, QToolBar, QSpinBox,
    QDoubleSpinBox, QSlider)
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg, NavigationToolbar2QT
from matplotlib.figure import Figure
import planning_core as pc
import pit_design as pd
import design_view as dv
import closure as cl
import npv_graphs as ng
import digitising as dg
import block_model as bm
import pit_optimisation as po

GROUPS = {"Calendar": "start shifts hours days_per_week holidays wet_months wet_factor",
    "Relocation": "relocation_h relocation_cost ramp_days ramp_factor",
    "Plant, water, power": "feed_m3h plant_availability clay_recovery_loss clay_rate_loss water_m3_per_m3 "
        "water_recycle_pct water_cost_m3 pond_m3 plant_diesel_lph fuel_price",
    "Cut-off, stockpile": "dilution_pct mining_loss_pct cutoff_g_m3 process_stockpile rehandle_cost",
    "Opex": "strip_cost mine_cost process_cost haul_cost_m3km consumables_m3 wear_screen_m3 "
        "oversize_cost_m3 ga_day insurance_security_year escalation_pct",
    "Environment": "rehab_cost_ha topsoil_cost_m3 closure_cost closure_bond",
    "Revenue, finance": "price_oz fineness payability_pct smelt_loss_pct refining_oz transport_g "
        "royalty_pct tax_pct discount_pct contingency_pct working_capital",
    "Pit design": "slope_angle_deg bench_height_m max_strip_ratio min_pit_width_m"}
TITLES = {"blocks": "Blocks", "fleet": "Fleet", "labour": "Labour", "capex": "Capex",
          "fractions": "Recovery", "scenarios": "Scenarios"}

def plt_colour(frac):
    """Green (high grade) to red (low grade) for PAY boxes."""
    frac = max(0.0, min(1.0, frac))
    return (1 - frac, 0.7 * frac + 0.2, 0.15)

def fill(table, head, rows):
    table.clear(); table.setColumnCount(len(head)); table.setRowCount(len(rows))
    table.setHorizontalHeaderLabels(head)
    for i, row in enumerate(rows):
        for j, v in enumerate(row):
            text = "n/a" if v is None else f"{v:,.2f}" if isinstance(v, float) else str(v)
            table.setItem(i, j, QTableWidgetItem(text))
    table.resizeColumnsToContents()

class Editor(QWidget):
    """Editable table generated from a dataclass."""
    def __init__(self, cls):
        super().__init__()
        self.cls, self.names = cls, [f.name for f in fields(cls)]
        lay = QVBoxLayout(self); bar = QHBoxLayout(); lay.addLayout(bar)
        for text, fn in (("Add row", lambda: self.add(cls())), ("Delete selected", self.delete)):
            b = QPushButton(text); b.clicked.connect(fn); bar.addWidget(b)
        bar.addStretch()
        self.table = QTableWidget(0, len(self.names)); self.table.setHorizontalHeaderLabels(self.names)
        self.table.setAlternatingRowColors(True); lay.addWidget(self.table)
    def add(self, obj):
        r = self.table.rowCount(); self.table.insertRow(r)
        for j, n in enumerate(self.names):
            self.table.setItem(r, j, QTableWidgetItem(str(getattr(obj, n))))
    def delete(self):
        for r in sorted({i.row() for i in self.table.selectedIndexes()}, reverse=True):
            self.table.removeRow(r)
    def load(self, items):
        self.table.setRowCount(0)
        for x in items: self.add(x)
    def rows(self):
        out = []
        for r in range(self.table.rowCount()):
            data = {n: (i.text() if (i := self.table.item(r, j)) else "") for j, n in enumerate(self.names)}
            try: out.append(pc.make(self.cls, data))
            except ValueError as e: raise ValueError(f"Row {r + 1}: {e}")
        return out

class Main(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"Placer Gold Mine Planner v{pc.VERSION}")
        bar = QToolBar(); self.addToolBar(bar)
        for text, fn in (("Sample", lambda: self.load(pc.sample_project())), ("Open", self.open),
                         ("Save", self.save), ("Import blocks", self.import_blocks),
                         ("Import samples (IDW)", self.import_samples),
                         ("Calculate", self.calculate), ("Export Excel", self.export),
                         ("Export PDF", self.export_pdf)):
            bar.addAction(text, fn)
        self.unit = QComboBox(); self.unit.addItems(pc.UNITS)
        self.horizon = QComboBox(); self.horizon.addItems(pc.HORIZONS); self.horizon.setCurrentText("Monthly")
        for w in (QLabel("  Grade "), self.unit, QLabel("  Horizon "), self.horizon): bar.addWidget(w)
        tabs = QTabWidget(); self.setCentralWidget(tabs); self.tabs = tabs

        inputs = QTabWidget(); tabs.addTab(inputs, "Inputs")
        self.editors = {k: Editor(c) for k, c in pc.LISTS.items()}
        for k, e in self.editors.items(): inputs.addTab(e, TITLES[k])
        host = QWidget(); grid = QGridLayout(host); self.edits = {}
        for i, (title, names) in enumerate(GROUPS.items()):
            box = QGroupBox(title); form = QFormLayout(box)
            for n in names.split():
                self.edits[n] = QLineEdit(); form.addRow(n.replace("_", " "), self.edits[n])
            grid.addWidget(box, i // 3, i % 3)
        scroll = QScrollArea(); scroll.setWidget(host); scroll.setWidgetResizable(True)
        inputs.addTab(scroll, "Settings")

        self.out = {}
        for name in ("Dashboard", "Blocks", "Grade-volume", "Schedule", "Cash flow", "Sensitivity",
                     "Scenarios", "Pit design", "Cut-off", "Closure"):
            self.out[name] = QTableWidget(); tabs.addTab(self.out[name], name)
        self.fig = Figure(layout="constrained"); self.canvas = FigureCanvasQTAgg(self.fig)
        tabs.addTab(self.canvas, "Charts")
        # v6.1: NPV Graphs tab right after Dashboard so it is easy to find
        self.npv_fig = Figure(layout="constrained")
        self.npv_canvas = FigureCanvasQTAgg(self.npv_fig)
        npv_host = QWidget(); npv_lay = QVBoxLayout(npv_host)
        npv_lay.addWidget(NavigationToolbar2QT(self.npv_canvas, npv_host))
        npv_lay.addWidget(self.npv_canvas)
        tabs.insertTab(2, npv_host, "NPV Graphs")
        self.plan_fig = Figure(layout="constrained"); self.plan_canvas = FigureCanvasQTAgg(self.plan_fig)
        tabs.addTab(self.plan_canvas, "Plan view")
        mc_tab = QWidget(); mc_lay = QVBoxLayout(mc_tab); mc_bar = QHBoxLayout(); mc_lay.addLayout(mc_bar)
        self.mc_trials = QSpinBox(); self.mc_trials.setRange(10, 5000); self.mc_trials.setValue(200)
        mc_btn = QPushButton("Run Monte Carlo"); mc_btn.clicked.connect(self.run_monte_carlo)
        mc_bar.addWidget(QLabel("Trials")); mc_bar.addWidget(self.mc_trials); mc_bar.addWidget(mc_btn)
        mc_bar.addStretch()
        self.mc_table = QTableWidget(); mc_lay.addWidget(self.mc_table)
        self.mc_fig = Figure(layout="constrained"); self.mc_canvas = FigureCanvasQTAgg(self.mc_fig)
        mc_lay.addWidget(self.mc_canvas)
        tabs.addTab(mc_tab, "Monte Carlo")
        self.mc_result = None
        plans = QTabWidget(); self.plan_out = {}
        for name in ("Short-term (3 months, weekly)", "Mid-term (1 year, monthly)",
                     "Long-term (LOM, yearly)"):
            self.plan_out[name] = QTableWidget(); plans.addTab(self.plan_out[name], name)
        tabs.addTab(plans, "Plans")
        self.fig3d = Figure(layout="constrained"); self.canvas3d = FigureCanvasQTAgg(self.fig3d)
        host3d = QWidget(); lay3d = QVBoxLayout(host3d)
        lay3d.addWidget(NavigationToolbar2QT(self.canvas3d, host3d)); lay3d.addWidget(self.canvas3d)
        tabs.addTab(host3d, "3D view")
        tabs.addTab(self._design_tab(), "3D Design")
        tabs.addTab(self._closure_tab(), "Closure Design")
        tabs.addTab(self._digitising_tab(), "Digitising")
        tabs.addTab(self._block_model_tab(), "Block Model")
        tabs.addTab(self._optimisation_tab(), "Pit Optimisation")
        self.data, self.name = {}, "New project"
        self.unit.currentTextChanged.connect(self.calculate)
        self.horizon.currentTextChanged.connect(self.calculate)
        self.load(pc.sample_project())
        self._draw_digitising()

    DESIGN_FIELDS = [
        ("shape", "Crest shape: oval or rectangle"),
        ("length_m", "Pit length m (crest)"), ("width_m", "Pit width m (crest)"),
        ("centre_x", "Centre X m"), ("centre_y", "Centre Y m"),
        ("polygon", "Polygon points x,y; x,y (optional, overrides length/width)"),
        ("surface_elev_m", "Surface elevation m"), ("depth_m", "Pit depth m"),
        ("bench_height_m", "Bench height m"),
        ("bench_face_angle_deg", "Bench face angle deg"),
        ("berm_width_m", "Berm width m"),
        ("overall_slope_deg", "Overall slope deg (0 = derive, berm adjusted)"),
        ("ramp_width_m", "Ramp width m"), ("ramp_gradient_pct", "Ramp gradient %"),
        ("pay_top_depth_m", "OB thickness / pay top depth m"),
        ("pay_thickness_m", "Pay thickness m"),
        ("section_y", "Cross-section Y m (blank = centre)")]

    def _design_tab(self):
        host = QWidget(); lay = QHBoxLayout(host)
        left = QWidget(); llay = QVBoxLayout(left)
        form = QFormLayout(); self.design_edits = {}
        defaults = pd.PitParams()
        for name, label in self.DESIGN_FIELDS:
            edit = QLineEdit("" if name in ("polygon", "section_y")
                             else str(getattr(defaults, name)))
            self.design_edits[name] = edit
            form.addRow(label, edit)
        llay.addLayout(form)
        ex_row = QHBoxLayout()
        ex_row.addWidget(QLabel("Vertical exaggeration (0 = Auto)"))
        self.exagg_spin = QDoubleSpinBox()
        self.exagg_spin.setRange(0.0, 10.0); self.exagg_spin.setSingleStep(0.5)
        self.exagg_spin.setValue(0.0)
        self.exagg_spin.setToolTip("0 = Auto (shallow pit ke benches wazeh dikhane ke liye). "
                                   "1 = asal scale. 10 tak barha sakte hain.")
        self.exagg_slider = QSlider()
        from PyQt6.QtCore import Qt as _Qt
        self.exagg_slider.setOrientation(_Qt.Orientation.Horizontal)
        self.exagg_slider.setRange(0, 20); self.exagg_slider.setValue(0)
        self.exagg_slider.valueChanged.connect(
            lambda v: self.exagg_spin.setValue(v / 2))
        self.exagg_spin.valueChanged.connect(
            lambda v: self.exagg_slider.setValue(int(round(v * 2))))
        self.exagg_spin.valueChanged.connect(self._redraw_design)
        ex_row.addWidget(self.exagg_spin)
        llay.addLayout(ex_row); llay.addWidget(self.exagg_slider)
        for text, fn in (("Generate 3D design", self.generate_design),
                         ("Import topography CSV (x,y,z)", self.import_topo),
                         ("Export DXF strings", self.export_dxf),
                         ("Export CSV points", self.export_design_csv)):
            b = QPushButton(text); b.clicked.connect(fn); llay.addWidget(b)
        self.design_table = QTableWidget(); llay.addWidget(self.design_table)
        scroll = QScrollArea(); scroll.setWidget(left); scroll.setWidgetResizable(True)
        scroll.setMaximumWidth(480)
        lay.addWidget(scroll)
        self.design_fig = Figure(layout="constrained")
        self.design_canvas = FigureCanvasQTAgg(self.design_fig)
        right = QWidget(); rlay = QVBoxLayout(right)
        rlay.addWidget(NavigationToolbar2QT(self.design_canvas, right))
        rlay.addWidget(self.design_canvas)
        lay.addWidget(right, 1)
        self.design = None
        self.topo = None
        return host

    def _design_params(self):
        data = {k: e.text() for k, e in self.design_edits.items() if k != "section_y"}
        return pc.make(pd.PitParams, data)

    def generate_design(self):
        def do():
            params = self._design_params()
            self.design = pd.generate_design(params)
            vol = pd.design_volumes(self.design)
            rows = [["Benches", vol["benches"]],
                    ["Overall slope deg", vol["overall_slope_deg"]],
                    ["Berm used m", vol["berm_used_m"]],
                    ["Crest area m2", vol["crest_area_m2"]],
                    ["Floor area m2", vol["floor_area_m2"]],
                    ["Total excavation m3", vol["total_excavation_m3"]],
                    ["OB volume m3", vol["ob_m3"]],
                    ["PAY volume m3", vol["pay_m3"]],
                    ["Below-pay m3", vol["below_pay_m3"]],
                    ["Strip ratio (OB:PAY)", vol["strip_ratio"]],
                    ["Ramp length m", vol["ramp_length_m"]],
                    ["Ramp loops around wall", vol["switchbacks"]],
                    ["Ramp cut approx m3 (not in bench volumes)", vol["ramp_cut_approx_m3"]]]
            try:
                cmp_ = pd.compare_with_blocks(self.design, self.collect())
                rows += [["--- vs planning blocks ---", None],
                         ["Block OB m3", cmp_["block_ob_m3"]],
                         ["OB design vs blocks %", cmp_["ob_diff_pct"]],
                         ["Block PAY m3", cmp_["block_pay_m3"]],
                         ["PAY design vs blocks %", cmp_["pay_diff_pct"]],
                         ["Block strip ratio", cmp_["block_strip_ratio"]]]
            except ValueError:
                pass
            rows += [["Warning", w] for w in self.design.warnings]
            fill(self.design_table, ["3D design summary", "Value"], rows)
            self._draw_design()
        self.guard(do)

    def _redraw_design(self, *_):
        if getattr(self, "design", None) is not None:
            self._draw_design()

    def _draw_design(self):
        d = self.design
        self.design_fig.clear()
        gs = self.design_fig.add_gridspec(2, 2, height_ratios=[1.5, 1.0])
        ax3 = self.design_fig.add_subplot(gs[0, :], projection="3d")
        exagg = self.exagg_spin.value() or None  # 0 = auto
        dv.draw_pit_3d(ax3, d, topo=self.topo, exaggeration=exagg)
        axp = self.design_fig.add_subplot(gs[1, 0])
        colours = {"crest": "#5b3a1e", "toe": "#b07a3f", "floor": "#2e7d32"}
        for ring in d.rings:
            pts = ring.points + ring.points[:1]
            axp.plot([x for x, _ in pts], [y for _, y in pts],
                     color=colours[ring.kind], linewidth=1.1)
            lp = pts[len(pts) // 4]
            axp.text(lp[0], lp[1], f"B{ring.bench} {ring.kind} {ring.z:.1f}",
                     fontsize=6)
        if d.ramp:
            axp.plot([x for x, _, _ in d.ramp], [y for _, y, _ in d.ramp],
                     color="tab:red", linewidth=2.5)
        axp.set_title("Plan: bench crest/toe lines")
        axp.set_aspect("equal", adjustable="datalim")
        axp.set_xlabel("x (m)"); axp.set_ylabel("y (m)"); axp.grid(alpha=0.3)
        axs = self.design_fig.add_subplot(gs[1, 1])
        sec_text = self.design_edits["section_y"].text().strip()
        profile = pd.cross_section(d, float(sec_text) if sec_text else None)
        axs.plot([x for x, _ in profile], [z for _, z in profile],
                 marker="o", color="#5b3a1e")
        pay_top_z = d.params.surface_elev_m - d.params.pay_top_depth_m
        pay_bot_z = pay_top_z - d.params.pay_thickness_m
        axs.axhspan(pay_bot_z, pay_top_z, color="gold", alpha=0.35, label="PAY horizon")
        axs.set_title("Cross-section"); axs.set_xlabel("x (m)"); axs.set_ylabel("z (m)")
        axs.grid(alpha=0.3); axs.legend(fontsize=7)
        self.design_canvas.draw_idle()

    def import_topo(self):
        path, _ = QFileDialog.getOpenFileName(self, "Import topography", "", "Topography CSV (*.csv)")
        if not path:
            return
        def do():
            self.topo = pd.import_topography(path)
            if self.design is None:
                self.generate_design()
            else:
                self._draw_design()
            QMessageBox.information(self, "Topography",
                                    f"{len(self.topo)} topography points loaded.")
        self.guard(do)

    def export_dxf(self):
        if self.design is None:
            self.generate_design()
        if self.design is None:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export DXF", "pit_design.dxf", "DXF (*.dxf)")
        if path:
            topo = pd.cut_topography(self.design, self.topo) if self.topo else None
            self.guard(lambda: pd.export_dxf(self.design, path, topo=topo))

    def export_design_csv(self):
        if self.design is None:
            self.generate_design()
        if self.design is None:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export CSV points", "pit_design_points.csv",
                                              "CSV (*.csv)")
        if path:
            self.guard(lambda: pd.export_csv_points(self.design, path))


    CLOSURE_FIELDS = [
        ("backfill_pct", "Backfill % of pit void (pond/regrade)"),
        ("final_slope_deg", "Final regraded slope deg"),
        ("topsoil_thickness_m", "Topsoil thickness m"),
        ("pond_depth_m", "Pond water depth m"),
        ("revegetation_area_ha", "Revegetation area ha (0 = auto)"),
        ("swell", "Backfill swell (loose/bank)"),
        ("ob_available_pct", "OB available %"),
        ("tailings_return_pct", "Tailings returned as fill %"),
        ("progressive_pct", "Progressive rehab % (during mining)"),
        ("backfill_rate_m3", "Backfill rate USD/bank m3"),
        ("regrade_rate_ha", "Regrade rate USD/ha"),
        ("topsoil_rate_m3", "Topsoil rate USD/m3"),
        ("seeding_rate_ha", "Seeding rate USD/ha"),
        ("demobilisation_cost", "Demobilisation USD"),
        ("pond_works_cost", "Pond works USD"),
        ("water_mgmt_cost_year", "Water management USD/year"),
        ("monitoring_cost_year", "Monitoring USD/year"),
        ("monitoring_years", "Monitoring years"),
        ("contingency_pct", "Contingency %"),
        ("bond_pct_of_liability", "Bond % of liability"),
        ("backfill_rate_m3_month", "Backfill rate m3/month")]

    def _closure_tab(self):
        host = QWidget(); lay = QHBoxLayout(host)
        left = QWidget(); llay = QVBoxLayout(left)
        form = QFormLayout(); self.closure_edits = {}
        self.closure_option = QComboBox()
        for key in cl.OPTIONS:
            self.closure_option.addItem(cl.OPTION_LABELS[key], key)
        self.closure_option.setCurrentIndex(1)  # pond
        form.addRow("Closure option", self.closure_option)
        defaults = cl.ClosureParams()
        for name, label in self.CLOSURE_FIELDS:
            edit = QLineEdit(str(getattr(defaults, name)))
            self.closure_edits[name] = edit
            form.addRow(label, edit)
        llay.addLayout(form)
        for text, fn in (("Generate closure design", self.generate_closure),
                         ("Export closure DXF/CSV strings", self.export_closure_csv)):
            b = QPushButton(text); b.clicked.connect(fn); llay.addWidget(b)
        self.closure_table = QTableWidget(); llay.addWidget(self.closure_table)
        scroll = QScrollArea(); scroll.setWidget(left); scroll.setWidgetResizable(True)
        scroll.setMaximumWidth(480)
        lay.addWidget(scroll)
        self.closure_fig = Figure(layout="constrained")
        self.closure_canvas = FigureCanvasQTAgg(self.closure_fig)
        right = QWidget(); rlay = QVBoxLayout(right)
        rlay.addWidget(NavigationToolbar2QT(self.closure_canvas, right))
        rlay.addWidget(self.closure_canvas)
        lay.addWidget(right, 1)
        self.closure_plan = None
        self.closure_params = None
        return host

    def _closure_params(self):
        data = {k: e.text() for k, e in self.closure_edits.items()}
        data["option"] = self.closure_option.currentData()
        return pc.make(cl.ClosureParams, data)

    def generate_closure(self):
        def do():
            if self.design is None:
                self.design = pd.generate_design(self._design_params())
            cp = self._closure_params()
            self.closure_params = cp
            self.closure_plan = cl.closure_plan(self.design, cp, self.collect())
            q, c, cf = (self.closure_plan["quantities"], self.closure_plan["costs"],
                        self.closure_plan["cashflow"])
            rows = [["Option", q["option_label"]],
                    ["Pit void m3", q["void_m3"]],
                    ["Backfill bank m3", q["backfill_bank_m3"]],
                    ["Backfill loose m3", q["backfill_loose_m3"]],
                    ["Fill level elevation m", q["fill_level_elev_m"]],
                    ["Remaining depth m", q["remaining_depth_m"]],
                    ["Regrade area ha", q["regrade_area_ha"]],
                    ["Revegetation area ha", q["revegetation_area_ha"]],
                    ["Topsoil m3", q["topsoil_m3"]],
                    ["Pond area ha", q["pond_area_ha"]],
                    ["Pond volume m3", q["pond_volume_m3"]],
                    ["Material balance m3", q["material_balance_m3"]],
                    ["Material status", q["material_status"]],
                    ["--- Costs USD ---", None]]
            rows += [[i["activity"], i["cost"]] for i in c["items"]]
            rows += [["Contingency", c["contingency"]],
                     ["Monitoring + water mgmt", c["monitoring_total"]],
                     ["TOTAL closure liability", c["total_liability"]],
                     ["Progressive (during mining)", c["progressive_cost"]],
                     ["Final closure + monitoring", c["final_cost"]],
                     ["Bond / provision", c["bond"]],
                     ["PV of closure plan", cf["pv_closure_plan"]],
                     ["NPV impact vs base allowance", cf["npv_impact"]]]
            fill(self.closure_table, ["Closure design summary", "Value"], rows)
            self.closure_fig.clear()
            dv.render_closure_figure(
                self.design, cp, self.closure_plan, topo=self.topo,
                exaggeration=self.exagg_spin.value() or None,
                fig=self.closure_fig)
            self.closure_canvas.draw_idle()
            self.calculate()
        self.guard(do)

    def export_closure_csv(self):
        if self.closure_plan is None:
            self.generate_closure()
        if self.closure_plan is None:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export closure tables CSV",
                                              "closure_plan.csv", "CSV (*.csv)")
        if not path:
            return
        def do():
            import csv as _csv
            with open(path, "w", newline="", encoding="utf-8") as fh:
                w = _csv.writer(fh)
                for name, (head, rows) in cl.closure_tables(self.closure_plan).items():
                    w.writerow([name]); w.writerow(head); w.writerows(rows); w.writerow([])
        self.guard(do)

    # ---------------- v7: Digitising / Block Model / Pit Optimisation ----------------
    def _holes_background(self):
        samples = getattr(self, "samples", None)
        if not samples:
            return None
        return pc.composite_samples(samples)

    def _digitising_tab(self):
        host = QWidget(); lay = QHBoxLayout(host)
        left = QWidget(); llay = QVBoxLayout(left)
        form = QFormLayout()
        self.dig_name = QLineEdit("CREST1")
        self.dig_z = QDoubleSpinBox(); self.dig_z.setRange(-1000, 10000)
        self.dig_z.setValue(100.0); self.dig_z.setSuffix(" m")
        self.dig_snap = QDoubleSpinBox(); self.dig_snap.setRange(0, 100)
        self.dig_snap.setValue(5.0); self.dig_snap.setSuffix(" m (0 = off)")
        self.dig_snap.valueChanged.connect(lambda *_: self._draw_digitising())
        form.addRow("String name", self.dig_name)
        form.addRow("Elevation Z", self.dig_z)
        form.addRow("Snap grid", self.dig_snap)
        llay.addLayout(form)
        llay.addWidget(QLabel("Left-click canvas = add point\n"
                              "Right-click = undo last point\n"
                              "(toolbar pan/zoom on ho to click nahi lagega)"))
        for text, fn in (("Close polygon", self._dig_close),
                         ("Undo point", self._dig_undo),
                         ("Delete last point", self._dig_undo),
                         ("New string", self._dig_new),
                         ("Clear all strings", self._dig_clear),
                         ("Load sample drillholes (background)", self._load_sample_deposit),
                         ("Import drillhole CSV (background)", self._import_samples_bg),
                         ("Save strings (JSON/CSV)", self._dig_save),
                         ("Load strings (JSON/CSV)", self._dig_load),
                         ("Export DXF", self._dig_dxf),
                         ("Send polygon to 3D Design (pit crest)", self._dig_to_design)):
            b = QPushButton(text); b.clicked.connect(fn); llay.addWidget(b)
        self.dig_table = QTableWidget(); llay.addWidget(self.dig_table)
        scroll = QScrollArea(); scroll.setWidget(left); scroll.setWidgetResizable(True)
        scroll.setMaximumWidth(420)
        lay.addWidget(scroll)
        self.dig_fig = Figure(layout="constrained")
        self.dig_canvas = FigureCanvasQTAgg(self.dig_fig)
        self.dig_canvas.mpl_connect("button_press_event", self._dig_click)
        right = QWidget(); rlay = QVBoxLayout(right)
        self.dig_toolbar = NavigationToolbar2QT(self.dig_canvas, right)
        rlay.addWidget(self.dig_toolbar); rlay.addWidget(self.dig_canvas)
        lay.addWidget(right, 1)
        self.strings = [dg.DigitisedString(name="CREST1", z=100.0)]
        self.current_string = 0
        self.samples = None
        return host

    def _dig_current(self):
        if not self.strings:
            self.strings = [dg.DigitisedString(name=self.dig_name.text() or "STRING1",
                                               z=self.dig_z.value())]
            self.current_string = 0
        s = self.strings[self.current_string]
        s.name = self.dig_name.text().strip() or s.name
        s.z = self.dig_z.value()
        return s

    def _dig_click(self, event):
        if event.inaxes is None or event.xdata is None:
            return
        if getattr(self.dig_toolbar, "mode", ""):
            return  # pan/zoom active
        if event.button == 3:
            self._dig_undo(); return
        if event.button != 1:
            return
        s = self._dig_current()
        x, y = dg.snap_point(event.xdata, event.ydata, self.dig_snap.value())
        s.points.append((round(x, 3), round(y, 3)))
        s.closed = False
        self._draw_digitising()

    def _draw_digitising(self):
        crest = None
        try:
            crest = pd.crest_outline(self._design_params())
        except Exception:
            pass
        self.dig_fig.clear()
        ax = self.dig_fig.subplots()
        dg.draw_digitising(ax, self.strings, current=self.current_string,
                           holes=self._holes_background(), crest=crest,
                           grid=self.dig_snap.value())
        self.dig_canvas.draw_idle()
        rows = [[s.name, len(s.points), s.z, "yes" if s.closed else "no",
                 round(s.length, 1), round(s.area, 1)] for s in self.strings]
        fill(self.dig_table, ["String", "Points", "Z m", "Closed",
                              "Length m", "Area m2"], rows)

    def _dig_close(self):
        def do():
            s = self._dig_current()
            if len(s.points) < 3:
                raise ValueError("Polygon close karne ke liye kam az kam 3 points chahiye")
            s.closed = True
            self._draw_digitising()
        self.guard(do)

    def _dig_undo(self):
        s = self._dig_current()
        if s.points:
            s.points.pop()
            s.closed = False
        self._draw_digitising()

    def _dig_new(self):
        self._dig_current()
        n = len(self.strings) + 1
        self.strings.append(dg.DigitisedString(name=f"STRING{n}", z=self.dig_z.value()))
        self.current_string = len(self.strings) - 1
        self.dig_name.setText(f"STRING{n}")
        self._draw_digitising()

    def _dig_clear(self):
        self.strings = [dg.DigitisedString(name="CREST1", z=self.dig_z.value())]
        self.current_string = 0
        self.dig_name.setText("CREST1")
        self._draw_digitising()

    def _dig_save(self):
        self._dig_current()
        path, _ = QFileDialog.getSaveFileName(self, "Save strings", "strings.json",
                                              "Strings (*.json *.csv)")
        if path:
            self.guard(lambda: dg.save_strings(self.strings, path))

    def _dig_load(self):
        path, _ = QFileDialog.getOpenFileName(self, "Load strings", "",
                                              "Strings (*.json *.csv)")
        if not path:
            return
        def do():
            self.strings = dg.load_strings(path)
            self.current_string = 0
            self.dig_name.setText(self.strings[0].name)
            self.dig_z.setValue(self.strings[0].z)
            self._draw_digitising()
        self.guard(do)

    def _dig_dxf(self):
        self._dig_current()
        path, _ = QFileDialog.getSaveFileName(self, "Export DXF", "strings.dxf", "DXF (*.dxf)")
        if path:
            self.guard(lambda: dg.export_dxf(self.strings, path))

    def _dig_to_design(self):
        def do():
            s = self._dig_current()
            self.design_edits["polygon"].setText(dg.polygon_text(s))
            self.design_edits["surface_elev_m"].setText(str(s.z))
            self.generate_design()
            for i in range(self.tabs.count()):
                if self.tabs.tabText(i) == "3D Design":
                    self.tabs.setCurrentIndex(i); break
        self.guard(do)

    def _load_sample_deposit(self):
        self.samples = bm.sample_deposit_samples()
        self._draw_digitising()
        QMessageBox.information(self, "Sample deposit",
            f"{len(self.samples)} sample intervals loaded "
            f"({len(pc.composite_samples(self.samples))} drillholes). "
            "Ab Block Model tab mein Estimate dabayein.")

    def _import_samples_bg(self):
        path, _ = QFileDialog.getOpenFileName(self, "Import drillhole samples", "",
                                              "Samples CSV (*.csv)")
        if not path:
            return
        def do():
            self.samples = pc.import_samples(path)
            self._draw_digitising()
        self.guard(do)

    BM_FIELDS = [("origin_x", "Origin X m"), ("origin_y", "Origin Y m"),
                 ("top_z", "Top elevation m"), ("dx", "Block dx m"),
                 ("dy", "Block dy m"), ("dz", "Block dz (bench) m"),
                 ("nx", "Blocks X"), ("ny", "Blocks Y"), ("nz", "Benches (Z)"),
                 ("density", "Density t/m3")]

    def _block_model_tab(self):
        host = QWidget(); lay = QHBoxLayout(host)
        left = QWidget(); llay = QVBoxLayout(left)
        form = QFormLayout(); self.bm_edits = {}
        defaults = bm.GridParams()
        for name, label in self.BM_FIELDS:
            edit = QLineEdit(str(getattr(defaults, name)))
            self.bm_edits[name] = edit
            form.addRow(label, edit)
        self.bm_method = QComboBox(); self.bm_method.addItems(["kriging", "idw"])
        form.addRow("Estimation method", self.bm_method)
        self.vg_model = QComboBox(); self.vg_model.addItems(list(bm.MODELS))
        form.addRow("Variogram model", self.vg_model)
        self.vg_edits = {}
        vg = bm.Variogram()
        for name, label in (("nugget", "Nugget"), ("sill", "Sill (partial)"),
                            ("range_m", "Range m")):
            edit = QLineEdit(str(getattr(vg, name)))
            self.vg_edits[name] = edit
            form.addRow(label, edit)
        self.bm_cutoff = QDoubleSpinBox(); self.bm_cutoff.setRange(0, 10)
        self.bm_cutoff.setDecimals(3); self.bm_cutoff.setValue(0.10)
        self.bm_cutoff.setSuffix(" g/m3")
        form.addRow("Cut-off grade", self.bm_cutoff)
        self.bm_layer = QSpinBox(); self.bm_layer.setRange(1, 50); self.bm_layer.setValue(4)
        self.bm_layer.valueChanged.connect(lambda *_: self._draw_block_model())
        form.addRow("Slice bench (1 = top)", self.bm_layer)
        llay.addLayout(form)
        for text, fn in (("Load sample deposit", self._load_sample_deposit),
                         ("Import drillhole CSV", self._import_samples_bg),
                         ("Estimate block model", self.estimate_block_model),
                         ("Export block model CSV", self._export_block_csv)):
            b = QPushButton(text); b.clicked.connect(fn); llay.addWidget(b)
        self.bm_table = QTableWidget(); llay.addWidget(self.bm_table)
        scroll = QScrollArea(); scroll.setWidget(left); scroll.setWidgetResizable(True)
        scroll.setMaximumWidth(420)
        lay.addWidget(scroll)
        self.bm_fig = Figure(layout="constrained")
        self.bm_canvas = FigureCanvasQTAgg(self.bm_fig)
        right = QWidget(); rlay = QVBoxLayout(right)
        rlay.addWidget(NavigationToolbar2QT(self.bm_canvas, right))
        rlay.addWidget(self.bm_canvas)
        lay.addWidget(right, 1)
        self.block_model = None
        return host

    def estimate_block_model(self):
        def do():
            if not getattr(self, "samples", None):
                self.samples = bm.sample_deposit_samples()
            grid = pc.make(bm.GridParams, {k: e.text() for k, e in self.bm_edits.items()})
            vg_data = {k: e.text() for k, e in self.vg_edits.items()}
            vg_data["model"] = self.vg_model.currentText()
            vg = pc.make(bm.Variogram, vg_data)
            self.block_model = bm.estimate_model(
                self.samples, grid, method=self.bm_method.currentText(),
                variogram=vg, surface_elev=grid.top_z)
            self._draw_block_model()
        self.guard(do)

    def _draw_block_model(self):
        if getattr(self, "block_model", None) is None:
            return
        model = self.block_model
        cutoff = self.bm_cutoff.value()
        s = model.summary(cutoff)
        rows = [["Method", model.method], ["Blocks", s["blocks"]],
                ["Estimated blocks", s["estimated"]],
                ["Ore blocks >= cut-off", s["ore_blocks"]],
                ["Waste blocks", s["waste_blocks"]],
                ["Ore m3", s["ore_m3"]], ["Ore tonnes", s["ore_tonnes"]],
                ["Ore grade g/m3", s["ore_grade"]],
                ["Contained gold g", s["contained_gold_g"]],
                ["Max block grade g/m3", s["max_grade"]],
                ["Mean grade g/m3", s["mean_grade"]]]
        fill(self.bm_table, ["Block model summary", "Value"], rows)
        self.bm_fig.clear()
        gs = self.bm_fig.add_gridspec(2, 2)
        ax1 = self.bm_fig.add_subplot(gs[0, 0])
        bm.draw_slice(ax1, model, layer=self.bm_layer.value() - 1, cutoff=cutoff,
                      holes=self._holes_background())
        ax2 = self.bm_fig.add_subplot(gs[0, 1], projection="3d")
        bm.draw_blocks_3d(ax2, model, cutoff=cutoff)
        ax3 = self.bm_fig.add_subplot(gs[1, 0])
        bm.draw_grade_tonnage(ax3, model)
        ax4 = self.bm_fig.add_subplot(gs[1, 1])
        import numpy as _np
        grades = model.grade[_np.isfinite(model.grade)]
        ax4.hist(grades, bins=25, color="tab:orange")
        ax4.axvline(cutoff, color="darkgreen", linestyle="--", label="cut-off")
        ax4.set_title("Block grade histogram"); ax4.set_xlabel("grade g/m3")
        ax4.legend(fontsize=7); ax4.grid(alpha=0.3)
        self.bm_canvas.draw_idle()

    def _export_block_csv(self):
        if getattr(self, "block_model", None) is None:
            self.estimate_block_model()
        if self.block_model is None:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export block model",
                                              "block_model.csv", "CSV (*.csv)")
        if path:
            self.guard(lambda: self.block_model.export_csv(path, self.bm_cutoff.value()))

    OPT_FIELDS = [("price_oz", "Gold price USD/oz"),
                  ("recovery_pct", "Recovery %"),
                  ("payability_pct", "Payability %"),
                  ("royalty_pct", "Royalty %"),
                  ("mining_cost_m3", "Mining cost USD/m3"),
                  ("process_cost_m3", "Process cost USD/m3"),
                  ("slope_angle_deg", "Overall slope deg"),
                  ("cutoff_g_m3", "Cut-off g/m3 (0 = break-even)")]

    def _optimisation_tab(self):
        host = QWidget(); lay = QHBoxLayout(host)
        left = QWidget(); llay = QVBoxLayout(left)
        form = QFormLayout(); self.opt_edits = {}
        defaults = po.OptParams()
        for name, label in self.OPT_FIELDS:
            edit = QLineEdit(str(getattr(defaults, name)))
            self.opt_edits[name] = edit
            form.addRow(label, edit)
        self.opt_rf = QLineEdit("0.5, 0.6, 0.7, 0.8, 0.9, 1.0")
        form.addRow("Revenue factors", self.opt_rf)
        self.opt_shell = QSpinBox(); self.opt_shell.setRange(1, 20)
        self.opt_shell.setValue(6)
        self.opt_shell.valueChanged.connect(lambda *_: self._draw_shell())
        form.addRow("Show shell # (1 = smallest)", self.opt_shell)
        self.opt_layer = QSpinBox(); self.opt_layer.setRange(1, 50)
        self.opt_layer.setValue(4)
        self.opt_layer.valueChanged.connect(lambda *_: self._draw_shell())
        form.addRow("Slice bench (1 = top)", self.opt_layer)
        llay.addLayout(form)
        llay.addWidget(QLabel("Lerchs-Grossmann exact optimisation\n"
                              "(max closure / min cut). Pehle Block\n"
                              "Model estimate karein, warna sample\n"
                              "deposit khud load ho jayega."))
        for text, fn in (("Run pit optimisation", self.run_optimisation),
                         ("Send shell to 3D Design", self._shell_to_design),
                         ("Export shells table CSV", self._export_shells_csv)):
            b = QPushButton(text); b.clicked.connect(fn); llay.addWidget(b)
        self.opt_table = QTableWidget(); llay.addWidget(self.opt_table)
        scroll = QScrollArea(); scroll.setWidget(left); scroll.setWidgetResizable(True)
        scroll.setMaximumWidth(460)
        lay.addWidget(scroll)
        self.opt_fig = Figure(layout="constrained")
        self.opt_canvas = FigureCanvasQTAgg(self.opt_fig)
        right = QWidget(); rlay = QVBoxLayout(right)
        rlay.addWidget(NavigationToolbar2QT(self.opt_canvas, right))
        rlay.addWidget(self.opt_canvas)
        lay.addWidget(right, 1)
        self.shells = None
        self.opt_params = None
        return host

    def _opt_params(self):
        return pc.make(po.OptParams, {k: e.text() for k, e in self.opt_edits.items()})

    def run_optimisation(self):
        def do():
            if getattr(self, "block_model", None) is None:
                self.estimate_block_model()
            if self.block_model is None:
                return
            params = self._opt_params()
            self.opt_params = params
            rfs = [float(x) for x in self.opt_rf.text().replace(";", ",").split(",")
                   if x.strip()]
            if not rfs or any(not 0 < r <= 2 for r in rfs):
                raise ValueError("Revenue factors 0 se baray aur 2 tak hon, maslan 0.5, 0.8, 1.0")
            self.shells = po.nested_shells(self.block_model, params, rfs)
            self.opt_shell.setRange(1, len(self.shells))
            self.opt_shell.setValue(len(self.shells))
            rows = [[s["revenue_factor"], s["ore_m3"], s["waste_m3"],
                     s["strip_ratio"], s["ore_grade"], s["gold_oz"],
                     s["value_usd"], s["depth_m"]]
                    for _rf, _mask, s in self.shells]
            fill(self.opt_table,
                 ["RF", "Ore m3", "Waste m3", "Strip ratio", "Ore grade g/m3",
                  "Gold oz", "Shell value USD", "Depth m"], rows)
            self._draw_shell()
        self.guard(do)

    def _draw_shell(self):
        if not getattr(self, "shells", None):
            return
        idx = min(self.opt_shell.value(), len(self.shells)) - 1
        rf, mask, stats = self.shells[idx]
        self.opt_fig.clear()
        gs = self.opt_fig.add_gridspec(2, 2)
        ax1 = self.opt_fig.add_subplot(gs[0, 0])
        po.draw_shell_slice(ax1, self.block_model, mask, self.opt_params,
                            layer=self.opt_layer.value() - 1,
                            title=f"Shell RF {rf:g} slice — bench {self.opt_layer.value()}")
        ax2 = self.opt_fig.add_subplot(gs[0, 1], projection="3d")
        po.draw_shell_3d(ax2, self.block_model, mask, self.opt_params,
                         title=f"Shell RF {rf:g} 3D — value USD {stats['value_usd']:,.0f}")
        ax3 = self.opt_fig.add_subplot(gs[1, :])
        po.draw_shells_chart(ax3, self.shells)
        self.opt_canvas.draw_idle()

    def _shell_to_design(self):
        def do():
            if not getattr(self, "shells", None):
                self.run_optimisation()
            if not self.shells:
                return
            idx = min(self.opt_shell.value(), len(self.shells)) - 1
            _rf, mask, stats = self.shells[idx]
            hull = po.shell_crest_polygon(self.block_model, mask)
            self.design_edits["polygon"].setText(
                "; ".join(f"{x:.1f},{y:.1f}" for x, y in hull))
            if stats["depth_m"] > 0:
                self.design_edits["depth_m"].setText(str(stats["depth_m"]))
            self.design_edits["surface_elev_m"].setText(
                str(self.block_model.grid.top_z))
            self.generate_design()
            for i in range(self.tabs.count()):
                if self.tabs.tabText(i) == "3D Design":
                    self.tabs.setCurrentIndex(i); break
        self.guard(do)

    def _export_shells_csv(self):
        if not getattr(self, "shells", None):
            self.run_optimisation()
        if not self.shells:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export shells", "pit_shells.csv",
                                              "CSV (*.csv)")
        if not path:
            return
        def do():
            import csv as _csv
            keys = ["revenue_factor", "blocks", "ore_m3", "waste_m3", "total_m3",
                    "strip_ratio", "ore_grade", "gold_g", "gold_oz",
                    "value_usd", "depth_m", "cutoff_g_m3"]
            with open(path, "w", newline="", encoding="utf-8") as fh:
                w = _csv.writer(fh); w.writerow(keys)
                for _rf, _mask, s in self.shells:
                    w.writerow([s[k] for k in keys])
        self.guard(do)

    def guard(self, fn):
        try: return fn()
        except (ValueError, OSError, KeyError, ZeroDivisionError, OverflowError) as e:
            QMessageBox.warning(self, "Please check", str(e))

    def collect(self):
        return pc.Project(self.name, pc.make(pc.Settings, {k: e.text() for k, e in self.edits.items()}),
                          **{k: e.rows() for k, e in self.editors.items()})

    def load(self, p):
        self.name = p.name
        for k, v in asdict(p.settings).items(): self.edits[k].setText(str(v))
        for k, e in self.editors.items(): e.load(getattr(p, k))
        self.calculate()

    def open(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open", "", "Project (*.json *.db)")
        if path: self.guard(lambda: self.load(pc.load_project(path)))

    def save(self):
        path, _ = QFileDialog.getSaveFileName(self, "Save", "project.json", "Project (*.json *.db)")
        if path: self.guard(lambda: pc.save_project(self.collect(), path))

    def import_blocks(self):
        path, _ = QFileDialog.getOpenFileName(self, "Import", "", "Blocks (*.csv *.xlsx)")
        if path: self.guard(lambda: self.editors["blocks"].load(pc.import_blocks(path)))

    def export(self):
        if not self.calculate(): return
        path, _ = QFileDialog.getSaveFileName(self, "Export", "mine_plan.xlsx", "Excel (*.xlsx)")
        if path: self.guard(lambda: pc.export_excel(path, self.data))

    def import_samples(self):
        path, _ = QFileDialog.getOpenFileName(self, "Import drillhole samples", "", "Samples CSV (*.csv)")
        if not path: return
        def do():
            p = self.collect()
            self.samples = pc.import_samples(path)
            rows = pc.estimate_block_grades(p, self.samples)
            self.editors["blocks"].load(p.blocks)
            self.calculate()
            QMessageBox.information(self, "IDW grade estimation",
                "\n".join(f"{r[0]} panel {r[1]}: {r[4]:.3f} -> "
                          + ("no sample in range" if r[5] is None else f"{r[5]:.3f} g/m3") for r in rows))
        self.guard(do)

    def export_pdf(self):
        if not self.calculate(): return
        path, _ = QFileDialog.getSaveFileName(self, "Export PDF report", "mine_plan_report.pdf", "PDF (*.pdf)")
        if path: self.guard(lambda: pc.export_pdf_report(path, self.collect(), self.mc_result, getattr(self, "closure_plan", None)))

    def run_monte_carlo(self):
        def do():
            p = self.collect()
            errors = pc.validate(p)
            if errors: raise ValueError("\n".join(errors[:12]))
            mc = pc.monte_carlo(p, trials=self.mc_trials.value())
            self.mc_result = mc
            fill(self.mc_table, ["Monte Carlo", "NPV USD"],
                 [["Trials", mc["trials"]], ["Mean", mc["mean"]], ["Std dev", mc["stdev"]],
                  ["P10", mc["p10"]], ["P50 (median)", mc["p50"]], ["P90", mc["p90"]],
                  ["Min", mc["minimum"]], ["Max", mc["maximum"]],
                  ["Probability NPV > 0 %", mc["prob_positive"] * 100]])
            self.mc_fig.clear(); ax = self.mc_fig.subplots()
            ax.hist(mc["npvs"], bins=25, color="tab:green")
            ax.axvline(0, color="red", linestyle="--"); ax.set_title("Monte Carlo NPV (USD)")
            self.mc_canvas.draw_idle()
        self.guard(do)

    def calculate(self, *_):
        return self.guard(self._calculate) or False

    def _calculate(self):
        self.data = {}
        for t in self.out.values(): t.clear(); t.setRowCount(0)
        self.fig.clear(); self.canvas.draw_idle()
        self.npv_fig.clear(); self.npv_canvas.draw_idle()
        p, unit = self.collect(), self.unit.currentText()
        errors = pc.validate(p)
        if errors: raise ValueError("\n".join(errors[:12]))
        slices = pc.schedule(p)
        ops = pc.operations(p, slices, self.horizon.currentText())
        cf = pc.cash_flows(p, pc.operations(p, slices, "Yearly"))
        m = pc.metrics(p, slices)
        sens, scen = pc.sensitivity(p), pc.scenarios(p)
        def head(r):   # feed grade; tonnes use the mean PAY density
            pay = [b for b in p.blocks if b.stage == "PAY"]
            if not r.get("feed_m3"): return 0.0
            rho = sum(b.bank * b.density for b in pay) / sum(b.bank for b in pay)
            return pc.convert(r.get("gold_in_g", 0) / r["feed_m3"], "g/m3", unit, rho)
        rho = next((b.density for b in p.blocks if b.stage == "PAY"), 1.8)
        kpis = [("NPV USD", m["npv"]), ("IRR %", None if m["irr"] is None else m["irr"] * 100),
            ("Payback years", m["payback"]), ("Gold recovered g", m["gold_g"]), ("Gold recovered oz", m["oz"]),
            ("Revenue USD", m["revenue"]), ("Gold price USD/g", m["price_g"]),
            ("Cash cost USD/oz", m["cash_cost"]), ("AISC USD/oz", m["aisc"]), ("AISC USD/g", m["aisc_g"]),
            ("Margin USD/oz", m["margin_oz"])]
        for label, key in (("Break-even", "breakeven"), ("Marginal cut-off", "marginal")):
            kpis.append((f"{label} {unit}", None if m[key] is None else pc.convert(m[key], "g/m3", unit, rho)))
        kpis += [("Strip ratio (OB:pay)", m["strip_ratio"]), ("Mine life days", m["mine_life_days"]),
            ("Water demand m3/h", m["water_demand_m3h"]), ("Make-up water m3/h", m["makeup_water_m3h"]),
            ("Pond cover, operating hours", p.settings.pond_m3 / m["makeup_water_m3h"]
             if m["makeup_water_m3h"] else None)]
        prod, clos = pc.production_summary(p), pc.closure_summary(p)
        kpis += [("--- Production (LOM) ---", None), ("Overburden bank m3", prod["ob_m3"]),
            ("Pay bank m3", prod["pay_m3"]), ("Plant feed m3", prod["feed_m3"]),
            ("Head grade g/m3", prod["head_grade_g_m3"]),
            ("Implied recovery %", prod["implied_recovery_pct"]),
            ("--- Closure ---", None), ("Rehab area ha", clos["rehab_area_ha"]),
            ("Rehab cost USD", clos["rehab_cost"]), ("Closure cost USD", clos["closure_cost"]),
            ("Closure bond USD", clos["closure_bond"]),
            ("Total closure liability USD", clos["total_closure_liability"])]
        cols = ["hours", "moved_m3", "ob_m3", "feed_m3", "gold_g", "oz", "revenue", "mining", "haulage",
                "fleet", "processing", "rehandle", "relocation", "labour", "ga", "rehab", "royalty", "margin"]
        cf_cols = ["period", "operating", "capex", "tax", "other", "cash_flow", "cumulative"]
        gv = [[pc.convert(c, "g/m3", unit, rho), v, t, pc.convert(g, "g/m3", unit, rho), au]
              for c, v, t, g, au in pc.grade_volume(p)]
        self.data = {
            "Dashboard": (["KPI", "Value"], [list(k) for k in kpis]),
            "Blocks": pc.block_table(p, unit),
            "Grade-volume": ([f"Cut-off {unit}", "Bank m3", "Tonnes", f"Grade {unit}", "Gold g"], gv),
            "Schedule": (["period", f"head {unit}"] + cols,
                         [[r["period"], head(r)] + [float(r.get(c, 0)) for c in cols] for r in ops]),
            "Cash flow": (cf_cols, [[r[c] for c in cf_cols] for r in cf]),
            "Sensitivity": (["Driver", "NPV at -20%", "NPV at +20%"], [[k, *v] for k, v in sens.items()]),
            "Scenarios": (["Scenario", "NPV", "IRR %", "AISC USD/oz", "Gold oz"],
                [[n, x["npv"], None if x["irr"] is None else x["irr"] * 100, x["aisc"], x["oz"]]
                 for n, x in scen]),
            "Pit design": (["Pit", "Panel", "Depth m", "Benches", "Slope deg", "Bench m",
                            "Slope run m", "Panel width m", "Floor width m", "Strip ratio",
                            "Grade g/m3", "Status", "Warnings"],
                [[r["pit"], r["panel"], r["depth_m"], r["benches"], r["slope_angle_deg"],
                  r["bench_height_m"], r["slope_run_m"], r["panel_width_m"], r["floor_width_m"],
                  r["strip_ratio"], r["grade_g_m3"], r["status"], r["warnings"]]
                 for r in pc.pit_design_checks(p)]),
            "Cut-off": (["Cut-off g/m3", "NPV USD", "Gold oz", "Feed m3", "AISC USD/oz",
                         "Break-even g/m3", "Marginal g/m3", "Strip ratio", "Life days"],
                [[r["cutoff_g_m3"], r["npv"], r["oz"], r["feed_m3"], r["aisc"], r["breakeven"],
                  r["marginal"], r["strip_ratio"], r["mine_life_days"]]
                 for r in pc.cutoff_sensitivity(p)]),
            "Closure": (["Item", "Value"],
                [["Rehab area ha", clos["rehab_area_ha"]], ["Rehab cost USD", clos["rehab_cost"]],
                 ["Rehab cost per ha USD", clos["rehab_cost_per_ha"]],
                 ["Topsoil bank m3", clos["topsoil_m3"]],
                 ["Closure cost USD", clos["closure_cost"]],
                 ["Closure due", clos["closure_due"]],
                 ["Closure bond USD", clos["closure_bond"]],
                 ["Bond released", clos["bond_released"]],
                 ["Total closure liability USD", clos["total_closure_liability"]]]
                + [[f"Schedule {r['period']}: rehab ha / cost USD", r["rehab_cost"]]
                   for r in clos["schedule"]]),
            "Production": (["Item", "Value"], [[k, v] for k, v in prod.items()])}
        for name, rows in pc.plan_horizons(p).items():
            self.data[name] = (["period", f"head {unit}"] + cols,
                [[r["period"], head(r)] + [float(r.get(c, 0)) for c in cols] for r in rows])
        if getattr(self, "closure_plan", None):
            self.data.update(cl.closure_tables(self.closure_plan))
        for name, table in self.out.items(): fill(table, *self.data[name])
        for name, table in self.plan_out.items(): fill(table, *self.data[name])
        axes = self.fig.subplots(2, 2).flat
        a, b, c, d = axes
        x = [r["period"] for r in ops]
        a.plot(x, [head(r) for r in ops], marker="."); a.set_title(f"Head grade ({unit})")
        b.bar(x, [r.get("gold_g", 0) for r in ops]); b.set_title("Gold production (g)")
        for ax in (a, b): ax.set_xticks(range(0, len(x), max(1, len(x) // 6)))
        c.plot([r["period"] for r in cf], [r["cumulative"] for r in cf], marker="o")
        c.set_title("Cumulative cash flow (USD)")
        order = sorted(sens, key=lambda k: abs(sens[k][1] - sens[k][0]))
        for i, label in ((0, "-20%"), (1, "+20%")):
            d.barh(order, [sens[k][i] - m["npv"] for k in order], label=label)
        d.set_title("Tornado: change in NPV"); d.legend()
        self.canvas.draw_idle()
        # v6.1: NPV Graphs tab + Excel tables behind the graphs
        npv_data = ng.draw_npv_graphs(self.npv_fig, p)
        self.data.update(ng.npv_tables(npv_data))
        self.npv_canvas.draw_idle()
        from matplotlib.patches import Rectangle
        self.plan_fig.clear(); ax = self.plan_fig.subplots()
        for lay in pc.panel_layout(p):
            colour = "tab:green" if lay["grade_g_m3"] >= p.settings.cutoff_g_m3 else "tab:red"
            ax.add_patch(Rectangle((lay["x"], lay["y"]), lay["length"], lay["width"],
                                   facecolor=colour, alpha=0.25, edgecolor=colour))
            ax.text(lay["x"] + lay["length"] / 2, lay["y"] + lay["width"] / 2,
                    f"{lay['pit']}:{lay['panel']}\n{lay['grade_g_m3']:.2f} g/m3",
                    ha="center", va="center", fontsize=8)
        ax.set_title("Panel plan view (green = above cut-off)")
        ax.set_xlabel("x (m)"); ax.set_ylabel("y (m)")
        ax.autoscale_view(); ax.set_aspect("equal", adjustable="datalim")
        self.plan_canvas.draw_idle()
        self.fig3d.clear(); ax3 = self.fig3d.add_subplot(111, projection="3d")
        boxes = pc.block_boxes_3d(p)
        top_grade = max((b["grade_g_m3"] for b in boxes), default=0) or 1
        colours = {"OB": "tan", "REHAB": "green"}
        for b in boxes:
            colour = colours.get(b["stage"]) or plt_colour(b["grade_g_m3"] / top_grade)
            ax3.bar3d(b["x"], b["y"], b["z_bottom"], b["length"], b["width"], b["height"],
                      color=colour, alpha=0.75, shade=True)
            if b["stage"] == "PAY":
                ax3.text(b["x"] + b["length"] / 2, b["y"] + b["width"] / 2, b["z_bottom"],
                         f"{b['pit']}:{b['panel']} {b['grade_g_m3']:.2f}", fontsize=7)
        if boxes:  # true proportions (v5: no more tall-box distortion)
            xr = max(b["x"] + b["length"] for b in boxes) - min(b["x"] for b in boxes)
            yr = max(b["y"] + b["width"] for b in boxes) - min(b["y"] for b in boxes)
            zr = max(b["z_bottom"] + b["height"] for b in boxes) - min(b["z_bottom"] for b in boxes)
            ax3.set_box_aspect((max(xr, 1), max(yr, 1), max(zr, 1)))
        ax3.set_title("3D panels: OB (tan) / PAY (grade colour) / REHAB (green) — drag to rotate")
        ax3.set_xlabel("x (m)"); ax3.set_ylabel("y (m)"); ax3.set_zlabel("z (m)")
        self.canvas3d.draw_idle()
        return True

if __name__ == "__main__":
    app = QApplication(sys.argv); app.setStyle("Fusion")
    w = Main(); w.resize(1280, 800); w.show()
    sys.exit(app.exec())
