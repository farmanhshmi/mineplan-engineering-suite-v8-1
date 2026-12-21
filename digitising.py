"""Interactive string digitising (v7) — Surpac-style point-by-point strings.

The GUI canvas collects mouse clicks; this module holds the data model
(strings of XYZ points), snap/area helpers, save/load (JSON + CSV), DXF
export and the matplotlib drawing. No GUI imports.

Honest scope: this is 2D plan digitising with a constant Z per string (or
per-point Z if set). It is NOT Surpac's full 3D digitising with DTM
draping, string editing tools (insert/move/delete segment), or solid
creation from strings.
"""
import csv
import json
import math
from dataclasses import dataclass, field, asdict

VERSION = "7.0"


@dataclass
class DigitisedString:
    name: str = "STRING1"
    z: float = 100.0                 # elevation for points without their own z
    closed: bool = False
    points: list = field(default_factory=list)   # [(x, y), ...] or [(x, y, z), ...]

    def xyz(self):
        out = []
        for p in self.points:
            if len(p) >= 3:
                out.append((float(p[0]), float(p[1]), float(p[2])))
            else:
                out.append((float(p[0]), float(p[1]), float(self.z)))
        return out

    def xy(self):
        return [(float(p[0]), float(p[1])) for p in self.points]

    @property
    def length(self):
        pts = self.xyz()
        if self.closed and len(pts) > 2:
            pts = pts + pts[:1]
        return sum(math.dist(a, b) for a, b in zip(pts, pts[1:]))

    @property
    def area(self):
        """Plan area (shoelace); 0 for open strings with < 3 points."""
        pts = self.xy()
        if len(pts) < 3:
            return 0.0
        a = 0.0
        for (x1, y1), (x2, y2) in zip(pts, pts[1:] + pts[:1]):
            a += x1 * y2 - x2 * y1
        return abs(a) / 2.0


def snap(value, grid):
    """Snap a coordinate to the nearest grid multiple (grid <= 0 = no snap)."""
    if not grid or grid <= 0:
        return float(value)
    return round(float(value) / grid) * grid


def snap_point(x, y, grid):
    return snap(x, grid), snap(y, grid)


def polygon_text(s):
    """'x,y; x,y; ...' text for pit_design.PitParams.polygon (pit crest)."""
    if len(s.points) < 3:
        raise ValueError("Crest polygon needs at least 3 digitised points")
    return "; ".join(f"{x:.2f},{y:.2f}" for x, y in s.xy())


def save_strings(strings, path):
    """JSON (full fidelity) or CSV (string,point,x,y,z,closed) by extension."""
    if str(path).lower().endswith(".csv"):
        with open(path, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["string", "point", "x", "y", "z", "closed"])
            for s in strings:
                for i, (x, y, z) in enumerate(s.xyz(), 1):
                    w.writerow([s.name, i, f"{x:.3f}", f"{y:.3f}", f"{z:.3f}",
                                int(bool(s.closed))])
    else:
        data = [dict(asdict(s), points=[list(p) for p in s.points]) for s in strings]
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(dict(version=VERSION, strings=data), fh, indent=1)


def load_strings(path):
    if str(path).lower().endswith(".csv"):
        with open(path, newline="", encoding="utf-8-sig") as fh:
            rows = [r for r in csv.DictReader(fh) if r.get("string")]
        if not rows:
            raise ValueError("No strings in CSV file")
        by_name = {}
        for r in rows:
            s = by_name.setdefault(r["string"].strip(),
                                   DigitisedString(name=r["string"].strip()))
            s.points.append((float(r["x"]), float(r["y"]), float(r["z"])))
            s.closed = str(r.get("closed", "0")).strip() in ("1", "true", "True")
            s.z = float(r["z"])
        return list(by_name.values())
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    out = []
    for d in data.get("strings", []):
        out.append(DigitisedString(name=d.get("name", "STRING"),
                                   z=float(d.get("z", 0.0)),
                                   closed=bool(d.get("closed", False)),
                                   points=[tuple(p) for p in d.get("points", [])]))
    if not out:
        raise ValueError("No strings in file")
    return out


def export_dxf(strings, path):
    """ASCII DXF (R12) 3D polylines, one layer per string. AutoCAD/Surpac."""
    out = ["0", "SECTION", "2", "HEADER", "9", "$ACADVER", "1", "AC1009",
           "0", "ENDSEC", "0", "SECTION", "2", "ENTITIES"]
    for s in strings:
        layer = "".join(c if c.isalnum() or c in "_-" else "_" for c in s.name)[:31] or "STRING"
        pts = s.xyz()
        if len(pts) < 2:
            continue
        out += ["0", "POLYLINE", "8", layer, "66", "1",
                "70", str(8 | (1 if s.closed else 0)),
                "10", "0.0", "20", "0.0", "30", "0.0"]
        for x, y, z in pts:
            out += ["0", "VERTEX", "8", layer, "70", "32",
                    "10", f"{x:.3f}", "20", f"{y:.3f}", "30", f"{z:.3f}"]
        out += ["0", "SEQEND", "8", layer]
    out += ["0", "ENDSEC", "0", "EOF"]
    with open(path, "w", encoding="ascii") as fh:
        fh.write("\n".join(out) + "\n")


COLOURS = ["tab:red", "tab:blue", "tab:green", "tab:purple", "tab:orange",
           "tab:brown", "tab:pink", "tab:cyan"]


def draw_digitising(ax, strings, current=None, holes=None, crest=None,
                    grid=0.0, extent=(-190, 190, -140, 140)):
    """Plan canvas: background drillholes + crest outline + strings.

    holes: [(hole_id, x, y, grade)] composited points.
    crest: [(x, y), ...] faint reference outline.
    current: index of the string being digitised (drawn thicker, with nodes).
    """
    ax.clear()
    if grid and grid > 0:
        x0, x1, y0, y1 = extent
        gx = [x0 + i * grid for i in range(int((x1 - x0) / grid) + 1)]
        gy = [y0 + i * grid for i in range(int((y1 - y0) / grid) + 1)]
        for x in gx:
            ax.axvline(x, color="0.9", linewidth=0.5, zorder=0)
        for y in gy:
            ax.axhline(y, color="0.9", linewidth=0.5, zorder=0)
    if crest:
        pts = list(crest) + list(crest)[:1]
        ax.plot([p[0] for p in pts], [p[1] for p in pts], color="0.6",
                linestyle="--", linewidth=1.0, label="pit crest (design)")
    if holes:
        xs = [h[1] for h in holes]; ys = [h[2] for h in holes]
        gs = [h[3] for h in holes]
        sc = ax.scatter(xs, ys, c=gs, cmap="YlOrRd", s=45, edgecolors="k",
                        linewidths=0.4, zorder=3)
        for h in holes:
            ax.annotate(str(h[0]), (h[1], h[2]), fontsize=6,
                        xytext=(3, 3), textcoords="offset points")
        cb = ax.figure.colorbar(sc, ax=ax, shrink=0.8)
        cb.set_label("hole grade g/m3", fontsize=8)
    for i, s in enumerate(strings):
        pts = s.xy()
        if not pts:
            continue
        colour = COLOURS[i % len(COLOURS)]
        line = pts + pts[:1] if s.closed and len(pts) > 2 else pts
        active = (i == current)
        ax.plot([p[0] for p in line], [p[1] for p in line], color=colour,
                linewidth=2.4 if active else 1.4,
                marker="o", markersize=5 if active else 3,
                label=f"{s.name} z={s.z:g}" + (" (closed)" if s.closed else ""))
        for j, (x, y) in enumerate(pts, 1):
            ax.annotate(str(j), (x, y), fontsize=7, color=colour,
                        xytext=(4, 4), textcoords="offset points")
    ax.set_title("Digitising — left-click add point, right-click undo")
    ax.set_xlabel("x (m)"); ax.set_ylabel("y (m)")
    ax.set_aspect("equal", adjustable="box")
    ax.set_xlim(extent[0], extent[1]); ax.set_ylim(extent[2], extent[3])
    ax.grid(alpha=0.25)
    if strings or crest:
        ax.legend(fontsize=7, loc="best")
    return ax
