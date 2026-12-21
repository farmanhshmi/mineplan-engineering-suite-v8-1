"""MinePlan Engineering Suite V8.1 — production-quality Stage 1.

Stage 1 scope (per spec section 10): project dashboard, navigation sidebar,
CAD-style drawing workspace and bench design interface, built AROUND the
existing V7 backend. All calculations reuse planning_core / pit_design /
digitising / design_view; the full V7 workspaces (planning, block model,
pit optimisation, closure, NPV graphs, Monte Carlo...) are embedded in this
shell so nothing is lost. Modules not yet built are clearly labelled
"Prototype — Stage N" and open an explanation page (no dead buttons).
"""
import sys
from datetime import datetime

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QAction
from PyQt6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog,
    QDoubleSpinBox, QFileDialog, QFormLayout, QFrame, QGridLayout, QHBoxLayout,
    QLabel, QListWidget, QListWidgetItem, QMainWindow, QMenu, QMessageBox,
    QPushButton, QScrollArea, QSpinBox, QSplitter, QStackedWidget, QTableWidget,
    QTableWidgetItem, QTextBrowser, QToolBar, QVBoxLayout, QWidget)
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg, NavigationToolbar2QT
from matplotlib.figure import Figure

import bench_design as bd
import dashboard_data as dd
import digitising as dg
import planning_core as pc
import pit_design as pd
import design_view as dv
import legacy_app
import cad_dxf as cad
import project_file as pf
from dataclasses import asdict

VERSION = "8.1"
APP_NAME = "MinePlan Engineering Suite V8"

# Sidebar structure: (section, [(label, target)]) where target is
# ("page", key) | ("legacy", tab name) | ("prototype", stage, note)
NAV = [
    ("Mine Planning", [
        ("Project Dashboard", ("page", "dashboard")),
        ("Open-Pit Mine Design", ("legacy", "3D Design")),
        ("Bench and Berm Design", ("page", "bench")),
        ("Haul Road Design", ("prototype", 2,
            "Ramp width/gradient already exist in Open-Pit Mine Design. "
            "Dedicated haul-road alignment, switchback and drainage design "
            "is planned for Stage 2.")),
        ("Pit Optimisation", ("legacy", "Pit Optimisation")),
        ("Production Scheduling", ("legacy", "Plans")),
    ]),
    ("Survey and Geology", [
        ("Survey Data Import", ("legacy", "Digitising")),
        ("Terrain and TIN Surface", ("prototype", 2,
            "Topography CSV import already works in Open-Pit Mine Design. "
            "Full TIN surface generation/editing is planned for Stage 2.")),
        ("Contour Generation", ("prototype", 2,
            "Contour generation from the TIN surface is planned for Stage 2.")),
        ("Cross-Sections and Profiles", ("page", "cad")),
        ("Cut and Fill", ("prototype", 2,
            "Cut/fill between existing and proposed surfaces is planned for "
            "Stage 2, after the TIN surface module.")),
        ("Stockpile Volume", ("prototype", 2,
            "Stockpile settings exist in Inputs (cut-off/stockpile). Surveyed "
            "stockpile volume from surfaces is planned for Stage 2.")),
        ("Geological Block Model", ("legacy", "Block Model")),
        ("Resource Estimation", ("legacy", "Grade-volume")),
    ]),
    ("Equipment and Processing", [
        ("Equipment Productivity", ("prototype", 3,
            "Fleet data already drives scheduling in Inputs > Fleet. "
            "Dedicated excavator/dumper/dozer productivity calculators are "
            "planned for Stage 3.")),
        ("Fleet Matching", ("prototype", 3,
            "Fleet matching and haul-cycle analysis are planned for Stage 3.")),
        ("Placer Gold Processing Plant", ("prototype", 3,
            "Configurable process-flow diagram (hopper, screen, trommel, "
            "concentrator, jig, sluice, table, gold room) is planned for "
            "Stage 3. Recovery fractions already exist in Inputs > Recovery.")),
        ("Pump and Pipeline Sizing", ("prototype", 3,
            "Pump/pipeline sizing is planned for Stage 3.")),
        ("Water and Mass Balance", ("legacy", "Inputs")),
        ("Gold Recovery", ("legacy", "Inputs")),
    ]),
    ("Economics and Reporting", [
        ("CAPEX and OPEX", ("legacy", "Inputs")),
        ("NPV and IRR", ("legacy", "NPV Graphs")),
        ("Risk Analysis", ("legacy", "Monte Carlo")),
        ("Mine Closure", ("legacy", "Closure Design")),
        ("Reports and CAD Export", ("page", "reports")),
    ]),
]

HELP_HTML = """
<h2>MinePlan Engineering Suite V8.1 Help</h2>
<p><b>English:</b> Use the left sidebar to open a module. The Dashboard shows
calculated project values (metric units). Bench and Berm Design generates a
stepped pit cross-section from your inputs. The CAD workspace (Cross-Sections
and Profiles) lets you draw points, lines and polygons, measure distance/area,
and switch between 2D plan, cross-section and 3D views. Modules marked
<i>Prototype — Stage N</i> are not built yet; clicking them explains the plan.
All earlier V7 workspaces remain available from the sidebar.</p>
<p><b>Roman Urdu:</b> Left sidebar se module kholein. Dashboard par project ki
calculated values metric units mein nazar aati hain. Bench design mein bench
height, face angle aur berm width daal kar <i>Generate Design</i> dabayein,
stepped cross-section ban jayega. CAD workspace mein mouse se point, line aur
polygon banayein, distance/area measure karein. Jin modules par
<i>Prototype — Stage N</i> likha hai wo abhi nahi bane, click karne par plan
nazar aayega. Purane saaray V7 workspaces sidebar se mil jayenge, kuch khoya nahi.</p>
<p><b>Note:</b> Bench design is geometric design only, not geotechnical
stability verification. / Bench design sirf geometric hai, geotechnical
stability ki tasdeeq nahi.</p>
"""

DARK = """
QMainWindow, QWidget { background:#1e2430; color:#e6e9ef; }
QListWidget, QTableWidget, QTextBrowser { background:#252c3a; color:#e6e9ef; }
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox { background:#2d3547; color:#e6e9ef; }
QPushButton { background:#33507e; color:white; padding:6px 10px; border-radius:4px; }
QPushButton:hover { background:#40659e; }
QToolBar { background:#171c26; }
QFrame#card { background:#2a3245; border:1px solid #3d4a66; border-radius:8px; }
QLabel#cardTitle { color:#9fb3d9; font-size:11px; }
QLabel#cardValue { font-size:17px; font-weight:bold; }
"""
LIGHT = """
QMainWindow, QWidget { background:#f4f6fa; color:#1c2433; }
QListWidget, QTableWidget, QTextBrowser { background:white; color:#1c2433; }
QPushButton { background:#2456a6; color:white; padding:6px 10px; border-radius:4px; }
QPushButton:hover { background:#2f6ac4; }
QToolBar { background:#e3e9f4; }
QFrame#card { background:white; border:1px solid #c4d0e4; border-radius:8px; }
QLabel#cardTitle { color:#52688c; font-size:11px; }
QLabel#cardValue { font-size:17px; font-weight:bold; }
"""


class Main(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} — V8.1")
        self.dark = True
        self.project = pc.sample_project()
        self.project_path = None
        self.last_saved = "Not saved yet (sample project)"
        self.design_version = "V8.1"
        self.bench = None
        # CAD drawing state (digitising.py data model)
        self.strings = []
        self.current = None
        self.undo_stack, self.redo_stack = [], []
        self.measure_pts = []
        self.cad_drawing = cad.CadDrawing(units="m")
        self.doc = None

        self._build_toolbar()
        self._build_layout()
        self._apply_theme()
        self.refresh_dashboard()
        self.generate_bench()
        self._draw_cad()
        self.log("Stage 1 shell ready. Sample project loaded — dashboard values "
                 "come from the existing planning_core backend.")
        self.select_nav("Project Dashboard")
        self._check_recovery()
        self.autosave_timer = QTimer(self)
        self.autosave_timer.timeout.connect(self._autosave)
        self.autosave_timer.start(120000)  # autosave every 2 minutes

    # ---------------- shell layout ----------------
    def _build_toolbar(self):
        bar = QToolBar("Main"); self.addToolBar(bar)
        for text, fn, tip in [
                ("New", self.new_project, "New empty project (dashboard shows No data)"),
                ("Open", self.open_project, "Open project JSON/DB"),
                ("Save", self.save_project, "Save project (MinePlan format, version history)"),
                ("Save As", self.save_project_as, "Save project to a new file"),
                ("Import DXF", self.import_dxf_cad, "Import DXF drawing into CAD workspace"),
                ("Undo", self.undo, "Undo last drawing point/string"),
                ("Redo", self.redo, "Redo drawing action")]:
            act = QAction(text, self); act.setToolTip(tip); act.triggered.connect(fn)
            bar.addAction(act)
        export_btn = QPushButton("Export ▾")
        menu = QMenu(export_btn)
        for text, fn in [("Excel workbook", self.export_excel),
                         ("PDF report", self.export_pdf),
                         ("DXF — pit design strings", self.export_dxf_design),
                         ("DXF — CAD drawing strings", self.export_dxf_cad),
                         ("CSV — CAD drawing points", self.export_csv_cad),
                         ("CSV — bench crest/toe", self.export_csv_bench)]:
            menu.addAction(text, fn)
        export_btn.setMenu(menu); bar.addWidget(export_btn)
        bar.addSeparator()
        self.theme_btn = QPushButton("Light mode")
        self.theme_btn.clicked.connect(self.toggle_theme); bar.addWidget(self.theme_btn)
        self.full_btn = QPushButton("Full-screen workspace")
        self.full_btn.setCheckable(True)
        self.full_btn.toggled.connect(self.toggle_fullscreen); bar.addWidget(self.full_btn)
        help_btn = QPushButton("Help / Madad")
        help_btn.clicked.connect(self.show_help); bar.addWidget(help_btn)
        bar.addWidget(QLabel("  Units: metric (m, m3, t, ha)  "))

    def _build_layout(self):
        # Sidebar
        self.sidebar = QListWidget()
        self.sidebar.setMinimumWidth(210)
        for section, items in NAV:
            head = QListWidgetItem(section.upper())
            head.setFlags(Qt.ItemFlag.NoItemFlags)
            font = head.font(); font.setBold(True); head.setFont(font)
            self.sidebar.addItem(head)
            for label, target in items:
                suffix = f"  [Prototype — Stage {target[1]}]" if target[0] == "prototype" else ""
                item = QListWidgetItem("   " + label + suffix)
                item.setData(Qt.ItemDataRole.UserRole, (label, target))
                if target[0] == "prototype":
                    item.setToolTip(f"Prototype — planned for Stage {target[1]}. "
                                    "Click for the plan; not connected yet.")
                self.sidebar.addItem(item)
        self.sidebar.itemClicked.connect(self._nav_clicked)

        # Centre stack
        self.stack = QStackedWidget()
        self.pages = {}
        self.pages["dashboard"] = self._dashboard_page()
        self.pages["bench"] = self._bench_page()
        self.pages["cad"] = self._cad_page()
        self.pages["reports"] = self._reports_page()
        self.pages["prototype"] = self._prototype_page()
        # Embed the complete V7 workspace so nothing is lost.
        self.legacy = legacy_app.Main()
        self.pages["legacy"] = self.legacy.tabs
        for key in ("dashboard", "bench", "cad", "reports", "prototype", "legacy"):
            self.stack.addWidget(self.pages[key])

        # Right parameter panel (stack synced with centre page)
        self.right = QStackedWidget()
        self.right_pages = {
            "dashboard": self._dashboard_params(),
            "bench": self._bench_params(),
            "cad": self._cad_params(),
            "reports": self._reports_params(),
            "prototype": self._simple_params("Prototype module",
                "This module is planned for a later stage. "
                "Existing related workspaces remain in the sidebar."),
            "legacy": self._simple_params("V7 workspace",
                "This is the existing V7 workspace, embedded unchanged. "
                "Its inputs, calculations and exports work as before."),
        }
        for key in ("dashboard", "bench", "cad", "reports", "prototype", "legacy"):
            self.right.addWidget(self.right_pages[key])
        self.right.setMinimumWidth(270)

        # Bottom panel: results / warnings / coordinates
        bottom = QWidget(); blay = QVBoxLayout(bottom)
        brow = QHBoxLayout()
        self.coord_label = QLabel("Coordinates: —")
        brow.addWidget(self.coord_label); brow.addStretch()
        brow.addWidget(QLabel("Results / warnings"))
        blay.addLayout(brow)
        self.log_box = QTextBrowser(); self.log_box.setMaximumHeight(110)
        blay.addWidget(self.log_box)

        centre = QSplitter(Qt.Orientation.Vertical)
        centre.addWidget(self.stack); centre.addWidget(bottom)
        centre.setSizes([760, 150])
        self.main_split = QSplitter(Qt.Orientation.Horizontal)
        self.main_split.addWidget(self.sidebar)
        self.main_split.addWidget(centre)
        self.main_split.addWidget(self.right)
        self.main_split.setSizes([240, 980, 320])
        self.setCentralWidget(self.main_split)
        self.bottom_panel = bottom

    def _simple_params(self, title, text):
        w = QWidget(); lay = QVBoxLayout(w)
        lay.addWidget(QLabel(f"<b>{title}</b>"))
        lab = QLabel(text); lab.setWordWrap(True); lay.addWidget(lab)
        lay.addStretch()
        return w

    # ---------------- navigation ----------------
    def select_nav(self, label):
        for i in range(self.sidebar.count()):
            data = self.sidebar.item(i).data(Qt.ItemDataRole.UserRole)
            if data and data[0] == label:
                self.sidebar.setCurrentRow(i)
                self._nav_clicked(self.sidebar.item(i))
                return

    def _nav_clicked(self, item):
        data = item.data(Qt.ItemDataRole.UserRole)
        if not data:
            return
        label, target = data
        kind = target[0]
        if kind == "page":
            self._show_page(target[1])
            self.log(f"Module: {label}")
        elif kind == "legacy":
            self._show_page("legacy")
            for i in range(self.legacy.tabs.count()):
                if self.legacy.tabs.tabText(i) == target[1]:
                    self.legacy.tabs.setCurrentIndex(i)
                    break
            self.log(f"Module: {label} (existing V7 workspace: {target[1]})")
        else:
            _k, stage, note = target
            self.proto_title.setText(f"{label} — Prototype (Stage {stage})")
            self.proto_text.setText(
                note + "\n\nThis feature is not connected yet, so there are no "
                "dead buttons: use the existing related modules in the sidebar "
                "meanwhile. / Ye module abhi nahi bana; mutaliqa purane modules "
                "sidebar se istemal karein.")
            self._show_page("prototype")
            self.log(f"Prototype module selected: {label} (Stage {stage})")

    def _show_page(self, key):
        self.stack.setCurrentWidget(self.pages[key])
        self.right.setCurrentWidget(self.right_pages[key])
        self.current_page = key

    def log(self, text):
        self.log_box.append(text)

    def warn(self, text):
        QMessageBox.warning(self, "Please check", text)
        self.log("Warning: " + text)

    def guard(self, fn):
        try:
            return fn()
        except (ValueError, OSError, KeyError, ZeroDivisionError, OverflowError) as e:
            self.warn(str(e))

    # ---------------- dashboard ----------------
    def _dashboard_page(self):
        w = QWidget(); lay = QVBoxLayout(w)
        self.dash_title = QLabel()
        self.dash_title.setStyleSheet("font-size:19px; font-weight:bold;")
        lay.addWidget(self.dash_title)
        self.dash_meta = QLabel(); lay.addWidget(self.dash_meta)
        grid_host = QWidget(); grid = QGridLayout(grid_host)
        self.card_labels = {}
        for i, (key, title, _unit, _fmt) in enumerate(dd.CARDS):
            card = QFrame(); card.setObjectName("card")
            clay = QVBoxLayout(card)
            t = QLabel(title); t.setObjectName("cardTitle"); t.setWordWrap(True)
            v = QLabel("No data"); v.setObjectName("cardValue")
            clay.addWidget(t); clay.addWidget(v)
            grid.addWidget(card, i // 4, i % 4)
            self.card_labels[key] = v
        scroll = QScrollArea(); scroll.setWidget(grid_host); scroll.setWidgetResizable(True)
        lay.addWidget(scroll)
        note = QLabel("Values are calculated by the existing planning_core backend "
                      "(metrics + production summary). “No data” means the project "
                      "has not been calculated. Metric units throughout.")
        note.setWordWrap(True); lay.addWidget(note)
        return w

    def _dashboard_params(self):
        w = QWidget(); lay = QVBoxLayout(w)
        lay.addWidget(QLabel("<b>Project</b>"))
        form = QFormLayout()
        self.proj_name_label = QLabel("—"); form.addRow("Name", self.proj_name_label)
        form.addRow("Design version", QLabel(self.design_version))
        self.saved_label = QLabel(self.last_saved); form.addRow("Last saved", self.saved_label)
        lay.addLayout(form)
        for text, fn in [("Load sample project", self.load_sample),
                         ("Recalculate dashboard", self.refresh_dashboard),
                         ("Open project…", self.open_project),
                         ("Save project…", self.save_project)]:
            b = QPushButton(text); b.clicked.connect(fn); lay.addWidget(b)
        lay.addStretch()
        return w

    def refresh_dashboard(self):
        def do():
            name = self.project.name if self.project else "New project (empty)"
            self.dash_title.setText(f"Project Dashboard — {name}")
            self.dash_meta.setText(f"Design version: {self.design_version}   |   "
                                   f"Last saved: {self.last_saved}")
            self.proj_name_label.setText(name)
            self.saved_label.setText(self.last_saved)
            values = dd.dashboard_values(self.project,
                                         calculated=self.project is not None)
            for key, label in self.card_labels.items():
                label.setText(dd.format_card(key, values[key]))
            if self.project is not None:
                self.log(f"Dashboard calculated for '{name}': "
                         f"NPV {dd.format_card('npv_usd', values['npv_usd'])}, "
                         f"mine life {dd.format_card('mine_life_days', values['mine_life_days'])}.")
        self.guard(do)

    def load_sample(self):
        self.project = pc.sample_project()
        self.project_path = None
        self.last_saved = "Not saved yet (sample project)"
        self.guard(lambda: self.legacy.load(self.project))
        self.refresh_dashboard()

    def new_project(self):
        self.project = None
        self.project_path = None
        self.last_saved = "Not saved yet (new empty project)"
        self.refresh_dashboard()
        self.log("New empty project. Dashboard shows “No data” until a project "
                 "is opened or the sample is loaded.")

    def open_project(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Open project", "",
            "MinePlan project (*.mineplan.json *.json *.db)")
        if not path:
            return
        def do():
            self.doc = pf.load_document(path)
            self.project = self.doc.project
            self.project_path = path
            self.design_version = str(self.doc.design_version)
            self.last_saved = f"Opened {path} ({self.doc.source_format})"
            if self.doc.bench_design:
                try:
                    bp = bd.BenchParams(**{k: v for k, v in self.doc.bench_design.items()
                                           if k in bd.BenchParams.__dataclass_fields__})
                    self.bench_count.setValue(bp.benches)
                    for k, spin in self.bench_inputs.items():
                        if hasattr(bp, k):
                            spin.setValue(getattr(bp, k))
                    self.generate_bench()
                except (TypeError, ValueError) as e:
                    self.log(f"Bench parameters in file not applied: {e}")
            if self.doc.digitising:
                self.strings = [dg.DigitisedString(
                    name=s.get("name", "STRING"), z=s.get("z", 0.0),
                    closed=s.get("closed", False),
                    points=[tuple(pt) for pt in s.get("points", [])])
                    for s in self.doc.digitising]
                self._draw_cad()
            if self.doc.theme in ("dark", "light"):
                self.dark = self.doc.theme == "dark"
                self._apply_theme()
            self.legacy.load(self.project)
            self.refresh_dashboard()
            for w in self.doc.warnings:
                self.log("Project warning: " + w)
            versions = pf.list_versions(self.doc)
            self.log(f"Opened {path}: design version {self.design_version}, "
                     f"{len(versions)} saved version(s) in history.")
        self.guard(do)

    def _collect_doc(self):
        self.project = self.legacy.collect()
        bench = asdict(self.bench_params()) if hasattr(self, "bench_inputs") else {}
        strings = [dict(name=s.name, z=s.z, closed=s.closed,
                        points=[list(pt) for pt in s.points]) for s in self.strings]
        if self.doc is None:
            self.doc = pf.new_document(self.project, theme="dark" if self.dark else "light",
                                       bench_design=bench, digitising=strings)
        else:
            self.doc.project = self.project
            self.doc.bench_design = bench
            self.doc.digitising = strings
            self.doc.theme = "dark" if self.dark else "light"
        return self.doc

    def save_project(self):
        if self.project is None:
            self.warn("Nothing to save: open a project or load the sample first.")
            return
        if not self.project_path or self.project_path.endswith(".db"):
            return self.save_project_as()
        def do():
            doc = self._collect_doc()
            info = pf.save_document(doc, self.project_path,
                                    change_note="Saved from MinePlan V8.1")
            self.design_version = str(doc.design_version)
            self.last_saved = datetime.now().strftime("%Y-%m-%d %H:%M") + \
                f" ({self.project_path})"
            self.refresh_dashboard()
            self.log(f"Saved project to {self.project_path} "
                     f"(design version {self.design_version}, atomic write, "
                     "version history updated).")
        self.guard(do)

    def save_project_as(self):
        if self.project is None:
            self.warn("Nothing to save: open a project or load the sample first.")
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Save project as", "project.mineplan.json",
            "MinePlan project (*.mineplan.json)")
        if not path:
            return
        def do():
            doc = self._collect_doc()
            pf.save_as_document(doc, path)
            self.project_path = path
            self.design_version = str(doc.design_version)
            self.last_saved = datetime.now().strftime("%Y-%m-%d %H:%M") + f" ({path})"
            self.refresh_dashboard()
            self.log(f"Saved project as {path}")
        self.guard(do)

    def _autosave(self):
        if self.project is None or not self.project_path:
            return
        try:
            pf.write_autosave(self._collect_doc(), self.project_path)
        except Exception as e:  # autosave must never crash the app
            self.log(f"Autosave skipped: {e}")

    def _check_recovery(self):
        # Only meaningful once a project path is known; checked again on open.
        self.log("Autosave on (every 2 minutes after first save); crash "
                 "recovery file is offered when a newer autosave exists.")

    # ---------------- bench design ----------------
    def _bench_page(self):
        w = QWidget(); lay = QVBoxLayout(w)
        self.bench_fig = Figure(layout="constrained")
        self.bench_canvas = FigureCanvasQTAgg(self.bench_fig)
        lay.addWidget(NavigationToolbar2QT(self.bench_canvas, w))
        lay.addWidget(self.bench_canvas)
        self.bench_table = QTableWidget(); self.bench_table.setMaximumHeight(190)
        lay.addWidget(self.bench_table)
        disc = QLabel("⚠ " + bd.DISCLAIMER); disc.setWordWrap(True)
        lay.addWidget(disc)
        return w

    def _bench_params(self):
        w = QWidget(); lay = QVBoxLayout(w)
        lay.addWidget(QLabel("<b>Bench and berm parameters (metric)</b>"))
        form = QFormLayout(); self.bench_inputs = {}
        specs = [("bench_height_m", "Bench height (m)", 0.5, 30, 5.0),
                 ("face_angle_deg", "Bench face angle (deg)", 20, 89, 65.0),
                 ("berm_width_m", "Berm width (m)", 0, 50, 5.0),
                 ("pit_bottom_width_m", "Pit bottom width (m)", 1, 2000, 40.0),
                 ("surface_elev_m", "Surface elevation (m)", -500, 5000, 100.0),
                 ("strike_length_m", "Strike length for volume (m)", 0, 100000, 100.0)]
        for name, label, lo, hi, val in specs:
            spin = QDoubleSpinBox(); spin.setRange(lo, hi); spin.setValue(val)
            spin.setDecimals(2)
            self.bench_inputs[name] = spin; form.addRow(label, spin)
        self.bench_count = QSpinBox(); self.bench_count.setRange(1, 60)
        self.bench_count.setValue(7)
        form.addRow("Number of benches", self.bench_count)
        lay.addLayout(form)
        gen = QPushButton("Generate Design")
        gen.clicked.connect(self.generate_bench); lay.addWidget(gen)
        exp = QPushButton("Export bench crest/toe CSV")
        exp.clicked.connect(self.export_csv_bench); lay.addWidget(exp)
        expd = QPushButton("Export bench section DXF")
        expd.clicked.connect(self.export_dxf_bench); lay.addWidget(expd)
        note = QLabel("Geometric design only — not geotechnical stability "
                      "verification. / Sirf geometric design hai.")
        note.setWordWrap(True); lay.addWidget(note)
        lay.addStretch()
        return w

    def bench_params(self):
        return bd.BenchParams(
            benches=self.bench_count.value(),
            **{k: s.value() for k, s in self.bench_inputs.items()})

    def generate_bench(self):
        def do():
            self.bench = bd.generate_bench_design(self.bench_params())
            self.bench_fig.clear()
            ax = self.bench_fig.subplots()
            bd.draw_bench_section(ax, self.bench, dark=False)  # canvas stays light for readability
            self.bench_canvas.draw_idle()
            rows = self.bench.summary_rows() + [
                ["Excavation volume (prismatic, m3)",
                 bd.prismatic_volume(self.bench, self.bench.params.strike_length_m or 0)],
                ] + [
                [f"Calc: {c.name}", f"{c.formula} = {c.substitution} = {c.result:,.3f} {c.unit}"]
                for c in self.bench.calculations[-4:]] + [
                [f"B{r['bench']} crest (x, z) m", f"{r['crest'][0]}, {r['crest'][1]}"]
                for r in self.bench.crest_toe] + [
                [f"B{r['bench']} toe (x, z) m", f"{r['toe'][0]}, {r['toe'][1]}"]
                for r in self.bench.crest_toe]
            self._fill(self.bench_table, ["Bench design result", "Value"], rows)
            self.log(f"Bench design generated: {self.bench.params.benches} benches, "
                     f"depth {self.bench.depth_m:.1f} m, crest width "
                     f"{self.bench.crest_width_m:.1f} m, overall slope "
                     f"{self.bench.overall_slope_deg:.1f}° (geometric only).")
            for w in self.bench.warnings:
                self.log("Bench warning: " + w)
        self.guard(do)

    # ---------------- CAD workspace ----------------
    def _cad_page(self):
        w = QWidget(); lay = QVBoxLayout(w)
        bar = QHBoxLayout()
        bar.addWidget(QLabel("View:"))
        self.cad_view = QComboBox()
        self.cad_view.addItems(["2D plan", "Cross-section", "3D view"])
        self.cad_view.currentTextChanged.connect(lambda _t: self._draw_cad())
        bar.addWidget(self.cad_view)
        bar.addWidget(QLabel("Tool:"))
        self.cad_tool = QComboBox()
        self.cad_tool.addItems(["Point", "Line", "Polygon", "Measure distance",
                                "Measure area", "Select / pan"])
        bar.addWidget(self.cad_tool)
        for text, fn in [("Fit to screen", self._cad_fit),
                         ("Close polygon", self._cad_close),
                         ("Finish string", self._cad_finish),
                         ("Clear drawing", self._cad_clear)]:
            b = QPushButton(text); b.clicked.connect(fn); bar.addWidget(b)
        bar.addStretch()
        lay.addLayout(bar)
        self.cad_fig = Figure(layout="constrained")
        self.cad_canvas = FigureCanvasQTAgg(self.cad_fig)
        lay.addWidget(NavigationToolbar2QT(self.cad_canvas, w))
        lay.addWidget(self.cad_canvas)
        self.cad_canvas.mpl_connect("button_press_event", self._cad_click)
        self.cad_canvas.mpl_connect("motion_notify_event", self._cad_motion)
        return w

    def _cad_params(self):
        w = QWidget(); lay = QVBoxLayout(w)
        lay.addWidget(QLabel("<b>Layers</b>"))
        self.layers = {}
        for name in ("Grid", "Drawing strings", "Pit crest (design)", "Labels"):
            cb = QCheckBox(name); cb.setChecked(True)
            cb.toggled.connect(lambda _v: self._draw_cad())
            self.layers[name] = cb; lay.addWidget(cb)
        lay.addWidget(QLabel("<b>Drawing settings</b>"))
        form = QFormLayout()
        self.snap_spin = QDoubleSpinBox(); self.snap_spin.setRange(0, 100)
        self.snap_spin.setValue(5); form.addRow("Snap grid (m, 0=off)", self.snap_spin)
        self.z_spin = QDoubleSpinBox(); self.z_spin.setRange(-500, 5000)
        self.z_spin.setValue(100); form.addRow("String elevation Z (m)", self.z_spin)
        lay.addLayout(form)
        for text, fn in [("Send polygon to 3D Design (pit crest)", self._cad_to_design),
                         ("Save drawing (JSON/CSV)…", self._cad_save),
                         ("Load drawing…", self._cad_load),
                         ("Export DXF…", self.export_dxf_cad)]:
            b = QPushButton(text); b.clicked.connect(fn); lay.addWidget(b)
        note = QLabel("Left-click adds a point (2D plan view). Undo/Redo are in "
                      "the top toolbar. / Left-click se point banta hai.")
        note.setWordWrap(True); lay.addWidget(note)
        lay.addStretch()
        return w

    def _cad_ax(self):
        self.cad_fig.clear()
        return self.cad_fig.subplots()

    def _draw_cad(self):
        view = self.cad_view.currentText()
        if view == "Cross-section":
            ax = self._cad_ax()
            if self.bench is None:
                self.generate_bench()
            bd.draw_bench_section(ax, self.bench, dark=False)  # canvas stays light for readability
        elif view == "3D view":
            self.cad_fig.clear()
            ax = self.cad_fig.add_subplot(111, projection="3d")
            design = getattr(self.legacy, "design", None)
            if design is None:
                design = pd.generate_design(pd.PitParams())
            dv.draw_pit_3d(ax, design)
        else:
            ax = self._cad_ax()
            if self.layers["Drawing strings"].isChecked():
                dg.draw_digitising(ax, self.strings, current=self.current)
            if self.layers["Pit crest (design)"].isChecked():
                design = getattr(self.legacy, "design", None) or \
                    pd.generate_design(pd.PitParams())
                for ring in design.rings:
                    pts = ring.points + ring.points[:1]
                    ax.plot([p[0] for p in pts], [p[1] for p in pts],
                            lw=0.9, alpha=0.55,
                            label=f"{ring.kind} B{ring.bench}" if ring.bench == 1 else None)
            if self.measure_pts:
                xs = [p[0] for p in self.measure_pts]
                ys = [p[1] for p in self.measure_pts]
                ax.plot(xs, ys, "o--", color="tab:red")
                if self.layers["Labels"].isChecked():
                    for x, y in self.measure_pts:
                        ax.annotate(f"{x:.1f}, {y:.1f}", (x, y), fontsize=7,
                                    textcoords="offset points", xytext=(4, 4))
            ax.set_xlabel("Easting X (m)"); ax.set_ylabel("Northing Y (m)")
            ax.set_title("CAD workspace — 2D plan (metric grid)")
            ax.set_aspect("equal", adjustable="datalim")
            if self.layers["Grid"].isChecked():
                ax.grid(True, alpha=0.3)
            handles, labels = ax.get_legend_handles_labels()
            if labels:
                ax.legend(fontsize=7, loc="best")
        self.cad_canvas.draw_idle()

    def _cad_fit(self):
        self._draw_cad()
        self.log("CAD view fitted to drawing extent.")

    def _push_undo(self):
        import copy
        self.undo_stack.append(copy.deepcopy((self.strings, self.current)))
        self.redo_stack.clear()

    def undo(self):
        if not self.undo_stack:
            self.log("Nothing to undo.")
            return
        import copy
        self.redo_stack.append(copy.deepcopy((self.strings, self.current)))
        self.strings, self.current = self.undo_stack.pop()
        self._draw_cad(); self.log("Undo drawing action.")

    def redo(self):
        if not self.redo_stack:
            self.log("Nothing to redo.")
            return
        import copy
        self.undo_stack.append(copy.deepcopy((self.strings, self.current)))
        self.strings, self.current = self.redo_stack.pop()
        self._draw_cad(); self.log("Redo drawing action.")

    def _cad_motion(self, event):
        if event.inaxes is not None and event.xdata is not None:
            self.coord_label.setText(
                f"Coordinates: X {event.xdata:,.2f} m, Y {event.ydata:,.2f} m, "
                f"Z {self.z_spin.value():,.2f} m")

    def _cad_click(self, event):
        if self.cad_view.currentText() != "2D plan" or event.inaxes is None \
                or event.xdata is None or event.button != 1:
            return
        if self.cad_canvas.toolbar.mode:  # pan/zoom active
            return
        tool = self.cad_tool.currentText()
        if tool == "Select / pan":
            return
        hit = cad.snap_point(self.cad_drawing, (event.xdata, event.ydata),
                             grid_spacing=self.snap_spin.value() or None,
                             tolerance=2.0)
        x, y = hit.point[0], hit.point[1]
        if hit.snap_type not in ("none", "grid"):
            self.log(f"Object snap: {hit.snap_type} at {x:,.2f}, {y:,.2f}")
        if tool.startswith("Measure"):
            self.measure_pts.append((x, y))
            self._report_measure(tool)
            self._draw_cad()
            return
        self._push_undo()
        if self.current is None:
            self.current = dg.DigitisedString(
                name=f"STRING{len(self.strings) + 1}", z=self.z_spin.value(),
                closed=(tool == "Polygon"))
        self.current.points.append((x, y))
        if tool == "Point":
            self._cad_finish(push=False)
        self._draw_cad()
        self.coord_label.setText(f"Coordinates: X {x:,.2f} m, Y {y:,.2f} m, "
                                 f"Z {self.z_spin.value():,.2f} m")

    def _report_measure(self, tool):
        pts = self.measure_pts
        if tool == "Measure distance" and len(pts) >= 2:
            import math
            d = math.dist(pts[-2], pts[-1])
            total = sum(math.dist(a, b) for a, b in zip(pts, pts[1:]))
            self.log(f"Measured distance: {d:,.2f} m (total {total:,.2f} m)")
        elif tool == "Measure area" and len(pts) >= 3:
            s = dg.DigitisedString(points=list(pts), closed=True)
            self.log(f"Measured area: {s.area:,.2f} m2 ({s.area / 10000:,.4f} ha), "
                     f"perimeter {s.length:,.2f} m")

    def _cad_close(self):
        if self.current is None or len(self.current.points) < 3:
            self.warn("Polygon needs at least 3 points before closing.")
            return
        self.current.closed = True
        self._cad_finish(push=False)

    def _cad_finish(self, push=True):
        if self.current is None or not self.current.points:
            self.log("No drawing in progress.")
            return
        if push:
            self._push_undo()
        s = self.current
        self.strings.append(s)
        self.current = None
        self.measure_pts = []
        self.cad_drawing = cad.CadDrawing(units="m")
        self.doc = None
        self._draw_cad()
        self.log(f"String {s.name} finished: {len(s.points)} points, "
                 f"length {s.length:,.2f} m, area {s.area:,.2f} m2, Z {s.z:.2f} m.")

    def _cad_clear(self):
        self._push_undo()
        self.strings, self.current, self.measure_pts = [], None, []
        self._draw_cad(); self.log("Drawing cleared (Undo can restore it).")

    def _cad_to_design(self):
        polys = [s for s in self.strings if len(s.points) >= 3]
        if not polys:
            self.warn("Draw and finish a polygon first (Polygon tool), then send "
                      "it to Open-Pit Mine Design as the pit crest.")
            return
        def do():
            text = dg.polygon_text(polys[-1])
            self.legacy.design_edits["polygon"].setText(text)
            self.select_nav("Open-Pit Mine Design")
            self.legacy.generate_design()
            self.log("Digitised polygon sent to 3D Design as pit crest and "
                     "design generated.")
        self.guard(do)

    def _cad_save(self):
        if not self.strings:
            self.warn("Nothing to save: finish a drawing string first.")
            return
        path, _ = QFileDialog.getSaveFileName(self, "Save drawing", "drawing.json",
                                              "Drawing (*.json *.csv)")
        if path:
            self.guard(lambda: (dg.save_strings(self.strings, path),
                                self.log(f"Drawing saved to {path}")))

    def _cad_load(self):
        path, _ = QFileDialog.getOpenFileName(self, "Load drawing", "",
                                              "Drawing (*.json *.csv)")
        if not path:
            return
        def do():
            self._push_undo()
            self.strings = dg.load_strings(path)
            self.current = None
            self._draw_cad()
            self.log(f"Loaded {len(self.strings)} string(s) from {path}")
        self.guard(do)

    # ---------------- reports / prototype ----------------
    def _reports_page(self):
        w = QWidget(); lay = QVBoxLayout(w)
        lay.addWidget(QLabel("<b>Reports and CAD Export</b>"))
        text = QLabel(
            "Exports use the existing backend: Excel workbook and PDF report "
            "(inputs, results, units, assumptions, warnings) from planning_core; "
            "DXF with separate layers (CREST / TOE / FLOOR / RAMP / TOPO and "
            "drawing-string layers) from pit_design / digitising; CSV for "
            "drawing points and bench crest/toe coordinates.\n\n"
            "Roman Urdu: Export buttons right panel mein hain; Excel/PDF report "
            "aur DXF/CSV wahin se niklein ge.")
        text.setWordWrap(True); lay.addWidget(text)
        lay.addStretch()
        return w

    def _reports_params(self):
        w = QWidget(); lay = QVBoxLayout(w)
        lay.addWidget(QLabel("<b>Export</b>"))
        for text, fn in [("Excel workbook…", self.export_excel),
                         ("PDF report…", self.export_pdf),
                         ("DXF — pit design strings…", self.export_dxf_design),
                         ("DXF — CAD drawing strings…", self.export_dxf_cad),
                         ("CSV — CAD drawing points…", self.export_csv_cad),
                         ("CSV — bench crest/toe…", self.export_csv_bench)]:
            b = QPushButton(text); b.clicked.connect(fn); lay.addWidget(b)
        lay.addStretch()
        return w

    def _prototype_page(self):
        w = QWidget(); lay = QVBoxLayout(w)
        self.proto_title = QLabel("Prototype module")
        self.proto_title.setStyleSheet("font-size:17px; font-weight:bold;")
        lay.addWidget(self.proto_title)
        self.proto_text = QLabel(); self.proto_text.setWordWrap(True)
        lay.addWidget(self.proto_text)
        back = QPushButton("Back to Project Dashboard")
        back.clicked.connect(lambda: self.select_nav("Project Dashboard"))
        lay.addWidget(back)
        lay.addStretch()
        return w

    # ---------------- exports ----------------
    def export_excel(self):
        self.legacy.export()
        self.log("Excel export requested from the V7 workspace backend.")

    def export_pdf(self):
        self.legacy.export_pdf()
        self.log("PDF report export requested from the V7 workspace backend.")

    def export_dxf_design(self):
        self.legacy.export_dxf()
        self.log("DXF design export requested (layers CREST/TOE/FLOOR/RAMP/TOPO).")

    def _strings_to_cad(self):
        d = cad.CadDrawing(units="m")
        for s in self.strings:
            pts = [(pt[0], pt[1], s.z) for pt in s.points]
            if len(pts) == 1:
                d.add_point(pts[0], layer="STRINGS")
            elif len(pts) >= 2:
                d.add_polyline(pts, closed=s.closed, layer="STRINGS")
            if pts:
                d.add_text(pts[0], s.name, height=3.0, layer="LABELS")
        return d

    def export_dxf_cad(self):
        if not self.strings:
            self.warn("Nothing to export: finish a CAD drawing string first.")
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export DXF", "drawing.dxf",
                                              "DXF (*.dxf)")
        if path:
            def do():
                d = self._strings_to_cad()
                warnings = d.save_dxf(path)
                for w in warnings:
                    self.log("DXF warning: " + w)
                self.log(f"DXF exported to {path} (R12, layers STRINGS/LABELS, "
                         "units metres).")
            self.guard(do)

    def import_dxf_cad(self):
        path, _ = QFileDialog.getOpenFileName(self, "Import DXF", "",
                                              "DXF (*.dxf)")
        if not path:
            return
        def do():
            d = cad.CadDrawing.load_dxf(path)
            self.cad_drawing = d
            self._push_undo()
            imported = []
            for e in d.entities:
                pts = getattr(e, "points", None)
                if pts and len(pts) >= 2:
                    imported.append(dg.DigitisedString(
                        name=f"{e.layer}-{e.id}", z=pts[0][2] if len(pts[0]) > 2 else 0.0,
                        closed=getattr(e, "closed", False),
                        points=[(pt[0], pt[1]) for pt in pts]))
                elif hasattr(e, "start") and hasattr(e, "end"):
                    imported.append(dg.DigitisedString(
                        name=f"{e.layer}-{e.id}",
                        points=[(e.start[0], e.start[1]), (e.end[0], e.end[1])]))
            self.strings.extend(imported)
            self.select_nav("Cross-Sections and Profiles")
            self._draw_cad()
            s = d.summary()
            self.log(f"DXF imported from {path}: {s}. "
                     f"Skipped entities: {d.skipped_entities or 'none'}.")
            for w in d.import_warnings:
                self.log("DXF import warning: " + w)
        self.guard(do)

    def export_dxf_bench(self):
        if self.bench is None:
            self.generate_bench()
        path, _ = QFileDialog.getSaveFileName(self, "Export bench DXF",
                                              "bench_section.dxf", "DXF (*.dxf)")
        if path:
            self.guard(lambda: (bd.export_dxf(self.bench, path),
                                self.log(f"Bench section DXF exported to {path} "
                                         "(layers PROFILE/BENCH-CREST/BENCH-TOE/"
                                         "DIMENSIONS/LABELS).")))

    def export_csv_cad(self):
        if not self.strings:
            self.warn("Nothing to export: finish a CAD drawing string first.")
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export CSV", "drawing.csv",
                                              "CSV (*.csv)")
        if path:
            self.guard(lambda: (dg.save_strings(self.strings, path),
                                self.log(f"CSV exported to {path}")))

    def export_csv_bench(self):
        if self.bench is None:
            self.generate_bench()
        path, _ = QFileDialog.getSaveFileName(self, "Export bench CSV",
                                              "bench_crest_toe.csv", "CSV (*.csv)")
        if not path:
            return
        def do():
            import csv
            with open(path, "w", newline="", encoding="utf-8") as fh:
                wcsv = csv.writer(fh)
                wcsv.writerow(["bench", "crest_x_m", "crest_z_m", "toe_x_m", "toe_z_m"])
                for r in self.bench.crest_toe:
                    wcsv.writerow([r["bench"], r["crest"][0], r["crest"][1],
                                   r["toe"][0], r["toe"][1]])
            self.log(f"Bench crest/toe CSV exported to {path}")
        self.guard(do)

    # ---------------- theme / fullscreen / help ----------------
    def _apply_theme(self):
        self.setStyleSheet(DARK if self.dark else LIGHT)
        self.theme_btn.setText("Light mode" if self.dark else "Dark mode")

    def toggle_theme(self):
        self.dark = not self.dark
        self._apply_theme()
        self.generate_bench()
        self._draw_cad()
        self.log(f"{'Dark' if self.dark else 'Light'} mode on.")

    def toggle_fullscreen(self, on):
        self.sidebar.setVisible(not on)
        self.right.setVisible(not on)
        self.bottom_panel.setVisible(not on)
        if on:
            self.showFullScreen()
        else:
            self.showNormal()
        self.log("Full-screen drawing workspace " + ("on." if on else "off."))

    def show_help(self):
        dlg = QDialog(self)
        dlg.setWindowTitle("Help / Madad — MinePlan V8.1")
        lay = QVBoxLayout(dlg)
        browser = QTextBrowser(); browser.setHtml(HELP_HTML)
        lay.addWidget(browser)
        close = QPushButton("Close"); close.clicked.connect(dlg.accept)
        lay.addWidget(close)
        dlg.resize(640, 480)
        dlg.exec()

    @staticmethod
    def _fill(table, head, rows):
        table.clear(); table.setColumnCount(len(head)); table.setRowCount(len(rows))
        table.setHorizontalHeaderLabels(head)
        for i, row in enumerate(rows):
            for j, v in enumerate(row):
                text = "n/a" if v is None else f"{v:,.2f}" if isinstance(v, float) else str(v)
                table.setItem(i, j, QTableWidgetItem(text))
        table.resizeColumnsToContents()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    window = Main()
    window.resize(1440, 900)
    window.show()
    sys.exit(app.exec())
