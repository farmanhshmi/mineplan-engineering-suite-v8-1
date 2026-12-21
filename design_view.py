"""3D pit-design rendering (matplotlib only, no GUI imports).

Fixes the v4 view, where a shallow 200x100x5 m placer pit rendered as a
tall box because the axes had no true aspect ratio and bench faces were
single translucent surfaces.

Key points:
- True X/Y/Z proportions via set_box_aspect, with a vertical-exaggeration
  control (auto by default) so shallow pits still show their benches.
  The exaggeration factor is printed on the plot whenever it is not 1x,
  so nobody mistakes the picture for true scale.
- Every bench face / berm is a shaded surface; colour encodes material:
  overburden brown, PAY horizon gold, below-pay grey. The pit floor and
  the ramp (a ribbon of real width, not a line) have their own colours.
- Topography is drawn as a ground surface around the pit with the pit
  cut into it.
"""
import math

import numpy as np
from matplotlib.patches import Patch
from mpl_toolkits.mplot3d.art3d import Poly3DCollection

import pit_design as pd

# material colours (RGB 0-1)
COLOURS = {
    "ob": (0.66, 0.52, 0.34),       # tan-brown overburden
    "pay": (0.82, 0.68, 0.30),      # golden-olive PAY horizon
    "below": (0.50, 0.58, 0.38),    # green-grey below pay
    "berm_ob": (0.80, 0.68, 0.48),
    "berm_pay": (0.90, 0.78, 0.42),
    "berm_below": (0.55, 0.62, 0.45),
    "floor_pay": (0.52, 0.72, 0.40),  # green floor (reference style)
    "floor": (0.52, 0.72, 0.40),
    "ramp": (0.88, 0.78, 0.55),     # pale ramp road on the wall
    "ground": (0.76, 0.68, 0.50),   # tan hillshaded topography
}
LIGHT = np.array([-0.5, -0.4, 0.75])
LIGHT = LIGHT / np.linalg.norm(LIGHT)


def auto_exaggeration(design):
    """Vertical exaggeration so a shallow pit still reads as a pit.

    Target: displayed depth about 30% of the longer plan dimension,
    clamped to 1x..10x. A 200x100x5 m pit gets ~10x -> 50 m displayed
    depth against 200 m length, benches clearly visible. A deep pit
    (depth already >= 30% of length) gets 1x (true scale).
    """
    crest = design.rings[0].points
    xs = [x for x, _ in crest]
    ys = [y for _, y in crest]
    plan = max(max(xs) - min(xs), max(ys) - min(ys), 1.0)
    depth = max(design.params.depth_m, 0.1)
    return max(1.0, min(10.0, 0.30 * plan / depth))


def _shade(colour, quad):
    """Lambert-style shading of one quad from its normal."""
    p = np.array(quad, dtype=float)
    n = np.cross(p[1] - p[0], p[3] - p[0])
    norm = np.linalg.norm(n)
    if norm == 0:
        return colour
    n = n / norm
    if n[2] < 0:
        n = -n
    f = 0.55 + 0.45 * abs(float(np.dot(n, LIGHT)))
    return tuple(min(1.0, c * f + 0.08) for c in colour)


def _subdivide(points, max_seg=12.0):
    """Insert points along polygon edges (same count logic per ring)."""
    out = []
    n = len(points)
    for i in range(n):
        x1, y1 = points[i]
        x2, y2 = points[(i + 1) % n]
        seg = max(1, int(math.ceil(math.hypot(x2 - x1, y2 - y1) / max_seg)))
        for k in range(seg):
            t = k / seg
            out.append((x1 + t * (x2 - x1), y1 + t * (y2 - y1)))
    return out


def _material(design, z_mid, berm=False):
    p = design.params
    depth = p.surface_elev_m - z_mid
    if depth < p.pay_top_depth_m:
        key = "ob"
    elif depth <= p.pay_top_depth_m + p.pay_thickness_m:
        key = "pay"
    else:
        key = "below"
    return COLOURS[("berm_" + key) if berm else key]


def _wall_quads(design):
    """Shaded quads for bench faces and berms, split at PAY boundaries."""
    p = design.params
    pay_top_z = p.surface_elev_m - p.pay_top_depth_m
    pay_bot_z = pay_top_z - p.pay_thickness_m
    quads, colours = [], []
    rings = design.rings
    for top, bot in zip(rings, rings[1:]):
        tp = _subdivide(top.points)
        bp = _subdivide(bot.points)
        if len(tp) != len(bp):  # different edge lengths -> fall back to raw
            tp, bp = list(top.points), list(bot.points)
        berm = abs(top.z - bot.z) < 1e-9
        # split a bench face where it crosses the PAY horizon boundaries
        cuts = [top.z]
        if not berm:
            for zc in (pay_top_z, pay_bot_z):
                if bot.z < zc < top.z:
                    cuts.append(zc)
        cuts.append(bot.z)
        for z_hi, z_lo in zip(cuts, cuts[1:]):
            if top.z == bot.z:
                t_hi = t_lo = 0.0
                hi_pts, lo_pts = tp, bp
            else:
                t_hi = (top.z - z_hi) / (top.z - bot.z)
                t_lo = (top.z - z_lo) / (top.z - bot.z)
                hi_pts = [(x1 + t_hi * (x2 - x1), y1 + t_hi * (y2 - y1))
                          for (x1, y1), (x2, y2) in zip(tp, bp)]
                lo_pts = [(x1 + t_lo * (x2 - x1), y1 + t_lo * (y2 - y1))
                          for (x1, y1), (x2, y2) in zip(tp, bp)]
            colour = _material(design, (z_hi + z_lo) / 2, berm=berm)
            n = len(hi_pts)
            for i in range(n):
                j = (i + 1) % n
                quad = [(hi_pts[i][0], hi_pts[i][1], z_hi),
                        (hi_pts[j][0], hi_pts[j][1], z_hi),
                        (lo_pts[j][0], lo_pts[j][1], z_lo),
                        (lo_pts[i][0], lo_pts[i][1], z_lo)]
                quads.append(quad)
                colours.append(_shade(colour, quad))
    return quads, colours


def _floor_quads(design):
    ring = design.rings[-1]
    pts = _subdivide(ring.points)
    cx = sum(x for x, _ in pts) / len(pts)
    cy = sum(y for _, y in pts) / len(pts)
    p = design.params
    in_pay = p.pay_top_depth_m <= p.depth_m <= p.pay_top_depth_m + p.pay_thickness_m
    colour = COLOURS["floor_pay" if in_pay else "floor"]
    quads, colours = [], []
    n = len(pts)
    for i in range(n):
        j = (i + 1) % n
        quad = [(cx, cy, ring.z), (pts[i][0], pts[i][1], ring.z),
                (pts[j][0], pts[j][1], ring.z)]
        quads.append(quad)
        colours.append(_shade(colour, quad + [quad[0]]))
    return quads, colours


def _ramp_quads(design):
    """Ramp as a ribbon of real width along the centreline."""
    pts = design.ramp
    if len(pts) < 2:
        return [], []
    half = design.params.ramp_width_m / 2
    quads, colours = [], []
    for (x1, y1, z1), (x2, y2, z2) in zip(pts, pts[1:]):
        dx, dy = x2 - x1, y2 - y1
        length = math.hypot(dx, dy) or 1.0
        nx, ny = -dy / length, dx / length
        lift = 0.08  # sit just above the bench surface
        quad = [(x1 + nx * half, y1 + ny * half, z1 + lift),
                (x1 - nx * half, y1 - ny * half, z1 + lift),
                (x2 - nx * half, y2 - ny * half, z2 + lift),
                (x2 + nx * half, y2 + ny * half, z2 + lift)]
        quads.append(quad)
        colours.append(_shade(COLOURS["ramp"], quad))
    return quads, colours


def _ground_quads(design, topo, margin_frac=0.30, nx=80, ny=58):
    """Topography surface around the pit, with the pit cut out."""
    crest = design.rings[0].points
    xs = [x for x, _ in crest]
    ys = [y for _, y in crest]
    mx = (max(xs) - min(xs)) * margin_frac
    my = (max(ys) - min(ys)) * margin_frac
    x0, x1 = min(xs) - mx, max(xs) + mx
    y0, y1 = min(ys) - my, max(ys) + my
    gx = np.linspace(x0, x1, nx)
    gy = np.linspace(y0, y1, ny)
    if topo:
        tx = np.array([t[0] for t in topo])
        ty = np.array([t[1] for t in topo])
        tz = np.array([t[2] for t in topo])
        def z_at(x, y):  # inverse-distance weighting
            d2 = (tx - x) ** 2 + (ty - y) ** 2
            if d2.min() < 1e-9:
                return float(tz[d2.argmin()])
            w = 1.0 / d2
            return float((w * tz).sum() / w.sum())
    else:
        # gentle undulating ground (hillshade look), flattening to the
        # crest elevation at the pit edge so the pit sits in the terrain
        crest_pts = design.rings[0].points
        amp = max(1.5, 0.06 * design.params.depth_m)
        def z_at(x, y):
            d = pd.distance_to_polygon(x, y, crest_pts)
            blend = min(1.0, d / 60.0)
            hills = (math.sin(x / 55.0) * math.cos(y / 45.0)
                     + 0.6 * math.sin((x + y) / 35.0))
            return design.params.surface_elev_m + amp * blend * hills
    Z = np.array([[z_at(x, y) for x in gx] for y in gy])
    quads, colours = [], []
    for j in range(ny - 1):
        for i in range(nx - 1):
            cx, cy = (gx[i] + gx[i + 1]) / 2, (gy[j] + gy[j + 1]) / 2
            if pd.point_in_polygon(cx, cy, crest):
                continue  # the pit opening
            quad = [(gx[i], gy[j], Z[j, i]), (gx[i + 1], gy[j], Z[j, i + 1]),
                    (gx[i + 1], gy[j + 1], Z[j + 1, i + 1]),
                    (gx[i], gy[j + 1], Z[j + 1, i])]
            quads.append(quad)
            colours.append(_shade(COLOURS["ground"], quad))
    # Solid earth block: side skirts from the surface down to below the
    # pit floor, so the ground occludes the pit wall behind it and the
    # model reads as a pit cut into solid ground.
    z_bot = design.params.surface_elev_m - design.params.depth_m - 0.5
    earth = (0.48, 0.38, 0.26)
    edges = [([(gx[i], gy[0], Z[0, i]) for i in range(nx)]),
             ([(gx[i], gy[-1], Z[-1, i]) for i in range(nx)]),
             ([(gx[0], gy[j], Z[j, 0]) for j in range(ny)]),
             ([(gx[-1], gy[j], Z[j, -1]) for j in range(ny)])]
    for edge in edges:
        for (ax_, ay_, az_), (bx_, by_, bz_) in zip(edge, edge[1:]):
            quad = [(ax_, ay_, az_), (bx_, by_, bz_),
                    (bx_, by_, z_bot), (ax_, ay_, z_bot)]
            quads.append(quad)
            colours.append(_shade(earth, quad))
    return quads, colours, (x0, x1, y0, y1)


def draw_pit_3d(ax, design, topo=None, exaggeration=None):
    """Draw the pit design on a 3D axes. Returns exaggeration used.

    exaggeration=None or 0 -> auto. Otherwise clamped to 1..10.
    """
    p = design.params
    exagg = auto_exaggeration(design) if not exaggeration else \
        max(1.0, min(10.0, float(exaggeration)))

    ground, ground_c, (x0, x1, y0, y1) = _ground_quads(design, topo)
    walls, walls_c = _wall_quads(design)
    floor, floor_c = _floor_quads(design)
    ramp, ramp_c = _ramp_quads(design)
    # ONE collection for everything: matplotlib depth-sorts faces within a
    # collection, so the ground correctly hides the wall behind it and
    # the pit reads as cut into the ground, not a box under a sheet.
    quads = ground + walls + floor + ramp
    colours = ground_c + walls_c + floor_c + ramp_c
    ax.add_collection3d(Poly3DCollection(
        quads, facecolors=colours, edgecolors=(0.15, 0.10, 0.05, 0.35),
        linewidths=0.3, zsort="max"))
    floor_z = p.surface_elev_m - p.depth_m
    z_top = p.surface_elev_m + 0.15 * p.depth_m * exagg / max(exagg, 1) \
        + 0.02 * (x1 - x0) / exagg
    ax.set_xlim(x0, x1)
    ax.set_ylim(y0, y1)
    ax.set_zlim(floor_z - 0.1 * p.depth_m, z_top)
    # true proportions, with vertical exaggeration applied to Z only
    ax.set_box_aspect((x1 - x0, y1 - y0,
                       (z_top - floor_z + 0.1 * p.depth_m) * exagg))
    ax.view_init(elev=28, azim=52)  # from NE: south-wall ramp visible
    ax.set_xlabel("x (m)")
    ax.set_ylabel("y (m)")
    ax.set_zlabel("z (m)")
    ax.set_facecolor("#232323")
    for pane in (ax.xaxis, ax.yaxis, ax.zaxis):
        pane.pane.set_facecolor((0.14, 0.14, 0.14, 1.0))
        pane.pane.set_edgecolor((0.35, 0.35, 0.35, 1.0))
        pane.label.set_color("white")
        pane.set_tick_params(colors="white")
    ax.tick_params(colors="white")
    ax.grid(True, linewidth=0.4, alpha=0.35)

    # north arrow (+y) and a scale bar, on the ground plane
    nx_, ny_ = x1 - 0.04 * (x1 - x0), y1 - 0.16 * (y1 - y0)
    arrow = 0.10 * (y1 - y0)
    ax.plot([nx_, nx_], [ny_, ny_ + arrow], [p.surface_elev_m] * 2,
            color="white", linewidth=1.6)
    ax.text(nx_, ny_ + arrow * 1.15, p.surface_elev_m, "N",
            fontsize=11, fontweight="bold", ha="center", color="white")
    bar = 50.0 if (x1 - x0) > 160 else 20.0
    bx, by = x0 + 0.04 * (x1 - x0), y0 + 0.04 * (y1 - y0)
    ax.plot([bx, bx + bar], [by, by], [p.surface_elev_m] * 2,
            color="white", linewidth=2.5)
    ax.text(bx + bar / 2, by - 0.03 * (y1 - y0), p.surface_elev_m,
            f"{bar:.0f} m", fontsize=8, ha="center", color="white")

    note = "" if exagg <= 1.01 else f"  (vertical exaggeration x{exagg:.1f})"
    ax.set_title(f"3D pit design — {design.benches} benches, "
                 f"{p.depth_m:g} m deep{note}\n(drag to rotate)", fontsize=10)
    ax.legend(handles=[
        Patch(facecolor=COLOURS["ob"], label="Overburden"),
        Patch(facecolor=COLOURS["pay"], label="PAY horizon"),
        Patch(facecolor=COLOURS["below"], label="Below pay"),
        Patch(facecolor=COLOURS["ramp"], label="Ramp"),
        Patch(facecolor=COLOURS["ground"], label="Topography"),
    ], loc="upper left", fontsize=7.5, framealpha=0.9)
    return exagg


def render_design_figure(design, topo=None, exaggeration=None):
    """Full design figure (3D + plan + cross-section), GUI-independent."""
    from matplotlib.figure import Figure
    p = design.params
    fig = Figure(figsize=(13, 8.5), layout="constrained")
    gs = fig.add_gridspec(2, 2, height_ratios=[1.5, 1.0])
    ax3 = fig.add_subplot(gs[0, :], projection="3d")
    exagg = draw_pit_3d(ax3, design, topo=topo, exaggeration=exaggeration)

    axp = fig.add_subplot(gs[1, 0])
    line_colours = {"crest": "#5b3a1e", "toe": "#b07a3f", "floor": "#2e7d32"}
    for ring in design.rings:
        pts = ring.points + ring.points[:1]
        axp.plot([q[0] for q in pts], [q[1] for q in pts],
                 color=line_colours[ring.kind], linewidth=1.1)
        lp = pts[len(pts) // 4]
        axp.text(lp[0], lp[1], f"B{ring.bench} {ring.kind} {ring.z:.1f}",
                 fontsize=6)
    if design.ramp:
        axp.plot([q[0] for q in design.ramp], [q[1] for q in design.ramp],
                 color=COLOURS["ramp"], linewidth=2.5)
    axp.set_title("Plan: bench crest/toe lines")
    axp.set_aspect("equal", adjustable="datalim")
    axp.set_xlabel("x (m)"); axp.set_ylabel("y (m)"); axp.grid(alpha=0.3)

    axs = fig.add_subplot(gs[1, 1])
    profile = pd.cross_section(design)
    axs.plot([q[0] for q in profile], [q[1] for q in profile],
             marker="o", color="#5b3a1e")
    pay_top_z = p.surface_elev_m - p.pay_top_depth_m
    axs.axhspan(pay_top_z - p.pay_thickness_m, pay_top_z,
                color="gold", alpha=0.35, label="PAY horizon")
    axs.set_title("Cross-section (centre)")
    axs.set_xlabel("x (m)"); axs.set_ylabel("z (m)")
    axs.grid(alpha=0.3); axs.legend(fontsize=7)
    return fig, exagg

# ---------------- v6: mine closure landform rendering ----------------

CLOSURE_COLOURS = {
    "reveg": (0.35, 0.62, 0.30),      # green revegetated surface
    "reveg_dry": (0.55, 0.62, 0.35),  # dry grass on flatter ground
    "slope": (0.62, 0.58, 0.38),      # regraded slope, partly vegetated
    "pond": (0.20, 0.45, 0.75),       # blue pit pond
    "ground": COLOURS["ground"],
}


def _closure_ground_quads(design, cp, topo=None, margin_frac=0.30, nx=72, ny=52):
    """Final landform surface: green inside crest, pond blue, tan outside."""
    import closure as cl
    crest = design.rings[0].points
    xs = [x for x, _ in crest]
    ys = [y for _, y in crest]
    mx = (max(xs) - min(xs)) * margin_frac
    my = (max(ys) - min(ys)) * margin_frac
    x0, x1 = min(xs) - mx, max(xs) + mx
    y0, y1 = min(ys) - my, max(ys) + my
    gx = np.linspace(x0, x1, nx)
    gy = np.linspace(y0, y1, ny)
    p = design.params
    q = cl.closure_quantities(design, cp)
    water_z = q["water_level_elev_m"]
    crest_pts = crest
    amp = max(1.5, 0.06 * p.depth_m)
    def z_at(x, y):
        if pd.point_in_polygon(x, y, crest_pts):
            return cl.landform_z(design, cp, x, y)
        d = pd.distance_to_polygon(x, y, crest_pts)
        blend = min(1.0, d / 60.0)
        hills = (math.sin(x / 55.0) * math.cos(y / 45.0)
                 + 0.6 * math.sin((x + y) / 35.0))
        return p.surface_elev_m + amp * blend * hills
    Z = np.array([[z_at(x, y) for x in gx] for y in gy])
    quads, colours = [], []
    for j in range(ny - 1):
        for i in range(nx - 1):
            cx, cy = (gx[i] + gx[i + 1]) / 2, (gy[j] + gy[j + 1]) / 2
            quad = [(gx[i], gy[j], Z[j, i]), (gx[i + 1], gy[j], Z[j, i + 1]),
                    (gx[i + 1], gy[j + 1], Z[j + 1, i + 1]),
                    (gx[i], gy[j + 1], Z[j + 1, i])]
            if pd.point_in_polygon(cx, cy, crest_pts):
                zc = sum(v[2] for v in quad) / 4
                # slope from quad normal
                pv = np.array(quad, dtype=float)
                n = np.cross(pv[1] - pv[0], pv[3] - pv[0])
                steep = abs(n[2]) / (np.linalg.norm(n) or 1.0)
                if water_z is not None and zc < water_z:
                    colour = CLOSURE_COLOURS["pond"]
                    quad = [(vx, vy, water_z) for vx, vy, _ in quad]
                elif steep < 0.80:
                    colour = CLOSURE_COLOURS["slope"]
                else:
                    colour = CLOSURE_COLOURS["reveg"]
            else:
                colour = CLOSURE_COLOURS["ground"]
            quads.append(quad)
            colours.append(_shade(colour, quad))
    z_bot = p.surface_elev_m - p.depth_m - 0.5
    earth = (0.48, 0.38, 0.26)
    edges = [([(gx[i], gy[0], Z[0, i]) for i in range(nx)]),
             ([(gx[i], gy[-1], Z[-1, i]) for i in range(nx)]),
             ([(gx[0], gy[j], Z[j, 0]) for j in range(ny)]),
             ([(gx[-1], gy[j], Z[j, -1]) for j in range(ny)])]
    for edge in edges:
        for (ax_, ay_, az_), (bx_, by_, bz_) in zip(edge, edge[1:]):
            quad = [(ax_, ay_, az_), (bx_, by_, bz_),
                    (bx_, by_, z_bot), (ax_, ay_, z_bot)]
            quads.append(quad)
            colours.append(_shade(earth, quad))
    return quads, colours, (x0, x1, y0, y1)


def draw_closure_3d(ax, design, cp, topo=None, exaggeration=None):
    """Draw the closure final landform. Returns exaggeration used."""
    import closure as cl
    p = design.params
    exagg = auto_exaggeration(design) if not exaggeration else \
        max(1.0, min(10.0, float(exaggeration)))
    quads, colours, (x0, x1, y0, y1) = _closure_ground_quads(design, cp, topo)
    ax.add_collection3d(Poly3DCollection(
        quads, facecolors=colours, edgecolors=(0.15, 0.10, 0.05, 0.25),
        linewidths=0.25, zsort="max"))
    floor_z = p.surface_elev_m - p.depth_m
    z_top = p.surface_elev_m + 0.15 * p.depth_m * exagg / max(exagg, 1) \
        + 0.02 * (x1 - x0) / exagg
    ax.set_xlim(x0, x1); ax.set_ylim(y0, y1)
    ax.set_zlim(floor_z - 0.1 * p.depth_m, z_top)
    ax.set_box_aspect((x1 - x0, y1 - y0,
                       (z_top - floor_z + 0.1 * p.depth_m) * exagg))
    ax.view_init(elev=28, azim=52)
    ax.set_xlabel("x (m)"); ax.set_ylabel("y (m)"); ax.set_zlabel("z (m)")
    ax.set_facecolor("#232323")
    for pane in (ax.xaxis, ax.yaxis, ax.zaxis):
        pane.pane.set_facecolor((0.14, 0.14, 0.14, 1.0))
        pane.pane.set_edgecolor((0.35, 0.35, 0.35, 1.0))
        pane.label.set_color("white")
        pane.set_tick_params(colors="white")
    ax.tick_params(colors="white")
    ax.grid(True, linewidth=0.4, alpha=0.35)
    note = "" if exagg <= 1.01 else f"  (vertical exaggeration x{exagg:.1f})"
    ax.set_title(f"Closure landform — {cl.OPTION_LABELS[cp.option]}{note}\n"
                 f"(drag to rotate)", fontsize=10)
    handles = [Patch(facecolor=CLOSURE_COLOURS["reveg"], label="Revegetated"),
               Patch(facecolor=CLOSURE_COLOURS["slope"], label="Regraded slope"),
               Patch(facecolor=CLOSURE_COLOURS["ground"], label="Topography")]
    if cp.option == "pond":
        handles.insert(1, Patch(facecolor=CLOSURE_COLOURS["pond"], label="Pit pond"))
    ax.legend(handles=handles, loc="upper left", fontsize=7.5, framealpha=0.9)
    return exagg


def render_closure_figure(design, cp, plan=None, topo=None, exaggeration=None, fig=None):
    """Before/after 3D + closure Gantt. GUI-independent."""
    import closure as cl
    from matplotlib.figure import Figure
    plan = plan or cl.closure_plan(design, cp)
    fig = fig or Figure(figsize=(13, 8.5), layout="constrained")
    gs = fig.add_gridspec(2, 2, height_ratios=[1.5, 1.0])
    ax_before = fig.add_subplot(gs[0, 0], projection="3d")
    exagg = draw_pit_3d(ax_before, design, topo=topo, exaggeration=exaggeration)
    ax_before.set_title("BEFORE — mining pit\n(drag to rotate)", fontsize=10)
    ax_after = fig.add_subplot(gs[0, 1], projection="3d")
    draw_closure_3d(ax_after, design, cp, topo=topo, exaggeration=exagg)
    ax_after.set_title(f"AFTER — closure: {cl.OPTION_LABELS[cp.option]}\n"
                       f"(drag to rotate)", fontsize=10)
    axg = fig.add_subplot(gs[1, :])
    acts = plan["schedule"]
    colours = {"progressive": "tab:green", "final": "tab:orange",
               "monitoring": "tab:blue"}
    for i, a in enumerate(acts):
        axg.barh(i, a["duration_months"], left=a["start_month"],
                 color=colours.get(a["phase"], "grey"), alpha=0.8)
    axg.set_yticks(range(len(acts)))
    axg.set_yticklabels([a["activity"] for a in acts], fontsize=7.5)
    axg.invert_yaxis()
    axg.axvline(0, color="red", linestyle="--", linewidth=1)
    axg.text(0, -0.9, "end of mining", color="red", fontsize=7.5, ha="center")
    axg.set_xlabel("Months (negative = during mining)")
    axg.set_title("Closure schedule")
    axg.grid(axis="x", alpha=0.3)
    return fig, exagg
