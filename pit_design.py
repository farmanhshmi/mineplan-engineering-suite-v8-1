"""Parametric 3D open-pit design for placer/alluvial mines. No GUI imports.

The user gives a crest outline (rectangle length x width, or polygon points),
depth, bench height, bench face angle, berm width and ramp parameters.
This module generates bench crest/toe strings (3D polylines), a ramp
centreline, excavation volumes split into OB / PAY / below-pay, a
cross-section profile, topography handling, and DXF / CSV export.

This is parametric design, NOT interactive digitising or solid modelling
like Surpac/Deswik/Vulcan. Polygon offsetting uses a miter method that is
exact for convex outlines and works for simple outlines whose offsets do
not self-intersect.
"""
import csv
import math
from dataclasses import dataclass, field

VERSION = "6.0"


@dataclass
class PitParams:
    shape: str = "oval"              # "oval" (rounded crest) or "rectangle"
    length_m: float = 260.0          # crest length (x), ignored if polygon given
    width_m: float = 170.0           # crest width (y)
    centre_x: float = 0.0
    centre_y: float = 0.0
    polygon: str = ""                # "x,y; x,y; ..." crest outline, overrides shape/length/width
    surface_elev_m: float = 100.0    # crest elevation (flat topography datum)
    depth_m: float = 35.0            # total pit depth below surface
    bench_height_m: float = 5.0
    bench_face_angle_deg: float = 65.0
    berm_width_m: float = 5.0
    overall_slope_deg: float = 0.0   # 0 = derive from bench/berm; >0 = target, berm adjusted
    ramp_width_m: float = 12.0
    ramp_gradient_pct: float = 10.0  # 10% = 1 in 10
    pay_top_depth_m: float = 10.0    # overburden thickness above pay
    pay_thickness_m: float = 18.0

@dataclass
class Ring:
    kind: str        # "crest", "toe" or "floor"
    bench: int       # 1-based bench number (floor = last bench)
    z: float
    points: list     # [(x, y), ...] closed implicitly


@dataclass
class PitDesign:
    params: PitParams
    rings: list = field(default_factory=list)      # list[Ring], top to bottom
    ramp: list = field(default_factory=list)       # [(x, y, z), ...] centreline
    warnings: list = field(default_factory=list)
    overall_slope_deg: float = 0.0
    berm_used_m: float = 0.0
    benches: int = 0
    floor_area_m2: float = 0.0
    crest_area_m2: float = 0.0

    def strings(self):
        """All design strings as (name, layer, [(x, y, z), ...] closed)."""
        out = []
        for r in self.rings:
            name = f"B{r.bench}_{r.kind.upper()}"
            layer = {"crest": "CREST", "toe": "TOE", "floor": "FLOOR"}[r.kind]
            out.append((name, layer, [(x, y, r.z) for x, y in r.points]))
        if self.ramp:
            out.append(("RAMP_CENTRELINE", "RAMP", list(self.ramp)))
        return out


# ---------------- polygon helpers ----------------

def polygon_area(points):
    a = 0.0
    for i, (x1, y1) in enumerate(points):
        x2, y2 = points[(i + 1) % len(points)]
        a += x1 * y2 - x2 * y1
    return a / 2.0


def ensure_ccw(points):
    return points if polygon_area(points) > 0 else list(reversed(points))


def offset_polygon(points, dist):
    """Offset a CCW polygon inward by dist (miter joins).

    Exact for convex polygons. Raises ValueError if the offset collapses.
    """
    pts = ensure_ccw([(float(x), float(y)) for x, y in points])
    n = len(pts)
    lines = []
    for i in range(n):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % n]
        dx, dy = x2 - x1, y2 - y1
        length = math.hypot(dx, dy)
        if length == 0:
            raise ValueError("Polygon has a repeated point")
        # inward normal for CCW polygon is left of edge direction
        nx, ny = -dy / length, dx / length
        lines.append((x1 + nx * dist, y1 + ny * dist, dx / length, dy / length))
    out = []
    for i in range(n):
        ax, ay, adx, ady = lines[i - 1]
        bx, by, bdx, bdy = lines[i]
        det = adx * bdy - ady * bdx
        if abs(det) < 1e-12:
            out.append((bx, by))
            continue
        t = ((bx - ax) * bdy - (by - ay) * bdx) / det
        out.append((ax + adx * t, ay + ady * t))
    if polygon_area(out) <= 0:
        raise ValueError(
            "Pit floor has collapsed: depth/slope inset is too large for the "
            "crest outline. Reduce depth, steepen slopes, or enlarge the pit.")
    return out


def point_in_polygon(x, y, points):
    inside = False
    n = len(points)
    for i in range(n):
        x1, y1 = points[i]
        x2, y2 = points[(i + 1) % n]
        if (y1 > y) != (y2 > y):
            xin = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
            if x < xin:
                inside = not inside
    return inside


def distance_to_polygon(x, y, points):
    """Minimum distance from point to polygon boundary."""
    best = float("inf")
    n = len(points)
    for i in range(n):
        x1, y1 = points[i]
        x2, y2 = points[(i + 1) % n]
        dx, dy = x2 - x1, y2 - y1
        seg2 = dx * dx + dy * dy
        t = 0.0 if seg2 == 0 else max(0.0, min(1.0, ((x - x1) * dx + (y - y1) * dy) / seg2))
        best = min(best, math.hypot(x - (x1 + t * dx), y - (y1 + t * dy)))
    return best


def parse_polygon(text):
    pts = []
    for chunk in str(text).replace("\n", ";").split(";"):
        chunk = chunk.strip()
        if not chunk:
            continue
        parts = [p.strip() for p in chunk.replace(" ", ",").split(",") if p.strip()]
        if len(parts) != 2:
            raise ValueError(f"Polygon point '{chunk}' must be 'x,y'")
        try:
            pts.append((float(parts[0]), float(parts[1])))
        except ValueError:
            raise ValueError(f"Polygon point '{chunk}' is not numeric")
    if len(pts) < 3:
        raise ValueError("Polygon needs at least 3 points, e.g. 0,0; 200,0; 200,100; 0,100")
    return ensure_ccw(pts)


def crest_outline(p):
    if p.polygon and str(p.polygon).strip():
        return parse_polygon(p.polygon)
    if p.length_m <= 0 or p.width_m <= 0:
        raise ValueError("Pit length and width must be > 0")
    hl, hw = p.length_m / 2, p.width_m / 2
    cx, cy = p.centre_x, p.centre_y
    shape = str(p.shape or "oval").strip().lower()
    if shape in ("oval", "ellipse", "round", "rounded"):
        # smooth rounded crest, like a real open-pit shell outline
        return [(cx + hl * math.cos(2 * math.pi * i / 72),
                 cy + hw * math.sin(2 * math.pi * i / 72)) for i in range(72)]
    if shape in ("rectangle", "rect", "box"):
        return [(cx - hl, cy - hw), (cx + hl, cy - hw),
                (cx + hl, cy + hw), (cx - hl, cy + hw)]
    raise ValueError("Shape must be 'oval' or 'rectangle' (or give polygon points)")


# ---------------- design generation ----------------

def validate_params(p):
    errs = []
    if str(p.shape or "").strip().lower() not in ("oval", "ellipse", "round",
            "rounded", "rectangle", "rect", "box"):
        errs.append("Shape must be 'oval' or 'rectangle'")
    if p.depth_m <= 0:
        errs.append("Depth must be > 0")
    if p.bench_height_m <= 0:
        errs.append("Bench height must be > 0")
    if not 5 < p.bench_face_angle_deg < 90:
        errs.append("Bench face angle must be between 5 and 90 degrees")
    if p.berm_width_m < 0:
        errs.append("Berm width cannot be negative")
    if p.overall_slope_deg and not 5 < p.overall_slope_deg < 90:
        errs.append("Overall slope must be between 5 and 90 degrees (or 0 to derive)")
    if p.ramp_width_m <= 0 or p.ramp_gradient_pct <= 0:
        errs.append("Ramp width and gradient must be > 0")
    if p.pay_top_depth_m < 0 or p.pay_thickness_m < 0:
        errs.append("Pay top depth / thickness cannot be negative")
    return errs


def generate_design(p):
    """Build bench crest/toe rings + ramp centreline from parameters."""
    errs = validate_params(p)
    if errs:
        raise ValueError("\n".join(errs))
    crest = crest_outline(p)
    face_run_per_m = 1.0 / math.tan(math.radians(p.bench_face_angle_deg))
    berm = p.berm_width_m
    warnings = []
    benches_est = max(1, math.ceil(p.depth_m / p.bench_height_m - 1e-9))
    if p.overall_slope_deg and benches_est > 1:
        # total inset = depth*face_run + (benches-1)*berm (no berm below floor)
        target_inset = p.depth_m / math.tan(math.radians(p.overall_slope_deg))
        berm = (target_inset - p.depth_m * face_run_per_m) / (benches_est - 1)
        if berm < 0:
            warnings.append(
                f"Overall slope {p.overall_slope_deg} deg is steeper than the bench "
                f"face allows with a berm; berm set to 0 and overall slope will be flatter.")
            berm = 0.0
    benches = max(1, math.ceil(p.depth_m / p.bench_height_m - 1e-9))
    rings = []
    inset = 0.0
    depth_done = 0.0
    for b in range(1, benches + 1):
        h = min(p.bench_height_m, p.depth_m - depth_done)
        z_top = p.surface_elev_m - depth_done
        rings.append(Ring("crest", b, z_top, offset_polygon(crest, inset) if inset else list(crest)))
        inset += h * face_run_per_m
        depth_done += h
        z_bot = p.surface_elev_m - depth_done
        kind = "floor" if b == benches else "toe"
        rings.append(Ring(kind, b, z_bot, offset_polygon(crest, inset)))
        if b < benches:
            inset += berm
    total_inset = inset
    overall = math.degrees(math.atan2(p.depth_m, total_inset)) if total_inset > 0 else 90.0
    design = PitDesign(params=p, rings=rings, warnings=warnings,
                       overall_slope_deg=overall, berm_used_m=berm, benches=benches,
                       floor_area_m2=abs(polygon_area(rings[-1].points)),
                       crest_area_m2=abs(polygon_area(crest)))
    design.ramp = _ramp_centreline(p, crest, total_inset)
    if p.pay_top_depth_m + p.pay_thickness_m > p.depth_m:
        design.warnings.append("Pay horizon extends below pit floor; PAY volume is clipped at floor.")
    return design


def _ramp_centreline(p, crest, total_inset):
    """Ramp centreline spiralling down along the pit wall.

    The ramp follows the crest outline (oval, rectangle or polygon),
    inset further as it descends so it stays on the wall, dropping at
    the design gradient. Approximate alignment for visualisation and
    export; not a surveyed ramp design, and its cut volume is reported
    separately, NOT added to bench volumes.
    """
    gradient = p.ramp_gradient_pct / 100.0
    total_length = p.depth_m / gradient
    steps = max(24, int(total_length / 5))
    # start at the southernmost crest point, travel counter-clockwise
    start_i = min(range(len(crest)), key=lambda i: crest[i][1])
    pts = []
    travelled = 0.0
    prev = None
    for k in range(steps + 1):
        frac = k / steps
        depth_done = p.depth_m * frac
        inset = p.ramp_width_m / 2 + total_inset * frac
        try:
            ring = offset_polygon(crest, inset)
        except ValueError:
            ring = offset_polygon(crest, max(0.0, total_inset - 1.0))
        # perimeter position: advance by arc length along this ring
        seg = []
        per = 0.0
        for i in range(len(ring)):
            a, b = ring[i], ring[(i + 1) % len(ring)]
            seg.append(math.dist(a, b))
            per += seg[-1]
        # start offset = perimeter distance to southernmost point
        start_s = sum(seg[:start_i]) if start_i < len(seg) else 0.0
        s = (start_s + total_length * frac) % per
        acc = 0.0
        x = y = None
        for i, length in enumerate(seg):
            if acc + length >= s:
                t = 0.0 if length == 0 else (s - acc) / length
                a, b = ring[i], ring[(i + 1) % len(ring)]
                x, y = a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])
                break
            acc += length
        if x is None:
            x, y = ring[0]
        z = p.surface_elev_m - depth_done
        pts.append((x, y, z))
    return pts

def ramp_summary(design):
    p = design.params
    length = sum(math.dist(a, b) for a, b in zip(design.ramp, design.ramp[1:]))
    return {
        "ramp_length_m": length,
        "ramp_width_m": p.ramp_width_m,
        "ramp_gradient_pct": p.ramp_gradient_pct,
        "switchbacks": int(length // max(1.0, 2 * (p.length_m + p.width_m))),  # full loops around wall
        # rough triangular-prism approximation of extra ramp cut
        "ramp_cut_approx_m3": 0.5 * p.ramp_width_m * p.depth_m * length / max(1, design.benches) / 2,
    }


# ---------------- volumes ----------------

def _area_at_depth(design, depth):
    """Excavation cross-section area (plan area of pit void) at a depth."""
    p = design.params
    if depth <= 0:
        return design.crest_area_m2
    if depth >= p.depth_m:
        return design.floor_area_m2
    # find the ring segment containing this depth; area varies linearly
    # with inset, and inset varies linearly with depth on a bench face.
    # Berms are horizontal: area jumps from toe ring to next crest ring.
    rings = design.rings
    for i in range(len(rings) - 1):
        top, bot = rings[i], rings[i + 1]
        d_top = p.surface_elev_m - top.z
        d_bot = p.surface_elev_m - bot.z
        if d_top <= depth <= d_bot:
            if d_bot == d_top:
                return abs(polygon_area(bot.points))
            t = (depth - d_top) / (d_bot - d_top)
            # interpolate polygon points vertex-wise (same vertex count)
            pts = [(x1 + t * (x2 - x1), y1 + t * (y2 - y1))
                   for (x1, y1), (x2, y2) in zip(top.points, bot.points)]
            return abs(polygon_area(pts))
    return design.floor_area_m2


def volume_between_depths(design, d_from, d_to, steps=400):
    """Excavation volume between two depths below surface (Simpson)."""
    d_from = max(0.0, min(d_from, design.params.depth_m))
    d_to = max(0.0, min(d_to, design.params.depth_m))
    if d_to <= d_from:
        return 0.0
    if steps % 2:
        steps += 1
    h = (d_to - d_from) / steps
    total = _area_at_depth(design, d_from) + _area_at_depth(design, d_to)
    for i in range(1, steps):
        total += (4 if i % 2 else 2) * _area_at_depth(design, d_from + i * h)
    return total * h / 3.0


def design_volumes(design):
    p = design.params
    total = volume_between_depths(design, 0, p.depth_m)
    ob = volume_between_depths(design, 0, p.pay_top_depth_m)
    pay = volume_between_depths(design, p.pay_top_depth_m,
                                 p.pay_top_depth_m + p.pay_thickness_m)
    below = volume_between_depths(design, p.pay_top_depth_m + p.pay_thickness_m, p.depth_m)
    total = ob + pay + below
    return {
        "total_excavation_m3": total,
        "ob_m3": ob,
        "pay_m3": pay,
        "below_pay_m3": below,
        "strip_ratio": (ob / pay) if pay else None,
        "crest_area_m2": design.crest_area_m2,
        "floor_area_m2": design.floor_area_m2,
        "benches": design.benches,
        "overall_slope_deg": design.overall_slope_deg,
        "berm_used_m": design.berm_used_m,
        **ramp_summary(design),
    }


def compare_with_blocks(design, project):
    """Compare design OB/PAY volumes with planning block volumes."""
    vol = design_volumes(design)
    block_ob = sum(b.bank for b in project.blocks if b.stage == "OB")
    block_pay = sum(b.bank for b in project.blocks if b.stage == "PAY")
    def diff(design_v, block_v):
        return None if not block_v else (design_v - block_v) / block_v * 100.0
    return {
        "design_ob_m3": vol["ob_m3"], "block_ob_m3": block_ob,
        "ob_diff_pct": diff(vol["ob_m3"], block_ob),
        "design_pay_m3": vol["pay_m3"], "block_pay_m3": block_pay,
        "pay_diff_pct": diff(vol["pay_m3"], block_pay),
        "design_strip_ratio": vol["strip_ratio"],
        "block_strip_ratio": (block_ob / block_pay) if block_pay else None,
    }


# ---------------- cross-section ----------------

def cross_section(design, y=None):
    """Profile along a horizontal line y = const (default: pit centre).

    Returns [(x, z), ...] from left crest, down the wall, across the
    floor, and up the right wall.
    """
    crest = design.rings[0].points
    if y is None:
        ys = [pt[1] for pt in crest]
        y = (min(ys) + max(ys)) / 2
    left, right = [], []
    for ring in design.rings:
        xs = []
        pts = ring.points
        for i in range(len(pts)):
            x1, y1 = pts[i]
            x2, y2 = pts[(i + 1) % len(pts)]
            if (y1 - y) * (y2 - y) < 0:
                xs.append(x1 + (y - y1) * (x2 - x1) / (y2 - y1))
            elif y1 == y:
                xs.append(x1)
        if len(xs) >= 2:
            left.append((min(xs), ring.z))
            right.append((max(xs), ring.z))
    if not left:
        raise ValueError("Section line does not cross the pit; check section Y")
    return left + list(reversed(right))


# ---------------- topography ----------------

def import_topography(path):
    """CSV grid with header x,y,z. Returns list of (x, y, z)."""
    with open(path, newline="", encoding="utf-8-sig") as fh:
        rows = list(csv.reader(fh))
    if not rows:
        raise ValueError("Topography file is empty")
    head = [h.strip().lower() for h in rows[0]]
    if not {"x", "y", "z"} <= set(head):
        raise ValueError("Topography CSV header must contain x,y,z")
    ix, iy, iz = head.index("x"), head.index("y"), head.index("z")
    pts = []
    for r in rows[1:]:
        if not any(v.strip() for v in r):
            continue
        try:
            pts.append((float(r[ix]), float(r[iy]), float(r[iz])))
        except (ValueError, IndexError):
            raise ValueError(f"Bad topography row: {r}")
    if len(pts) < 4:
        raise ValueError("Topography needs at least 4 points")
    return pts


def sample_topography(p, nx=25, ny=25, margin=40.0):
    """Flat sample grid around the pit at surface elevation."""
    crest = crest_outline(p)
    xs = [x for x, _ in crest]
    ys = [y for _, y in crest]
    x0, x1 = min(xs) - margin, max(xs) + margin
    y0, y1 = min(ys) - margin, max(ys) + margin
    return [(x0 + (x1 - x0) * i / (nx - 1), y0 + (y1 - y0) * j / (ny - 1),
             p.surface_elev_m) for j in range(ny) for i in range(nx)]


def cut_topography(design, topo):
    """Lower topography points inside the pit to the design surface.

    Approximation: inside the crest, design elevation falls linearly
    with distance from the crest edge at the overall slope, clipped at
    the pit floor. Good for visualisation; bench strings remain exact.
    """
    p = design.params
    crest = design.rings[0].points
    slope = math.tan(math.radians(design.overall_slope_deg))
    floor_z = p.surface_elev_m - p.depth_m
    out = []
    for x, y, z in topo:
        if point_in_polygon(x, y, crest):
            d = distance_to_polygon(x, y, crest)
            design_z = max(floor_z, p.surface_elev_m - d * slope)
            z = min(z, design_z)
        out.append((x, y, z))
    return out


# ---------------- export ----------------

def export_csv_points(design, path):
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["string", "layer", "point", "x", "y", "z"])
        for name, layer, pts in design.strings():
            for i, (x, y, z) in enumerate(pts, 1):
                w.writerow([name, layer, i, f"{x:.3f}", f"{y:.3f}", f"{z:.3f}"])


def _dxf_polyline(layer, pts, closed):
    lines = ["0", "POLYLINE", "8", layer, "66", "1",
             "70", str(8 | (1 if closed else 0)),  # 3D polyline (+closed)
             "10", "0.0", "20", "0.0", "30", "0.0"]
    for x, y, z in pts:
        lines += ["0", "VERTEX", "8", layer, "70", "32",
                  "10", f"{x:.3f}", "20", f"{y:.3f}", "30", f"{z:.3f}"]
    lines += ["0", "SEQEND", "8", layer]
    return lines


def export_dxf(design, path, topo=None):
    """Write a simple ASCII DXF (R12 style) with 3D polylines.

    Layers: CREST, TOE, FLOOR, RAMP, and TOPO points if given.
    Opens in AutoCAD; Surpac can import DXF strings.
    """
    out = ["0", "SECTION", "2", "HEADER", "9", "$ACADVER", "1", "AC1009",
           "0", "ENDSEC", "0", "SECTION", "2", "ENTITIES"]
    for _name, layer, pts in design.strings():
        out += _dxf_polyline(layer, pts, closed=(layer != "RAMP"))
    if topo:
        for x, y, z in topo:
            out += ["0", "POINT", "8", "TOPO",
                    "10", f"{x:.3f}", "20", f"{y:.3f}", "30", f"{z:.3f}"]
    out += ["0", "ENDSEC", "0", "EOF"]
    with open(path, "w", encoding="ascii") as fh:
        fh.write("\n".join(out) + "\n")
