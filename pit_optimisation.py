"""Pit optimisation (v7): Lerchs-Grossmann ultimate pit via max closure.

The ultimate pit is the maximum-weight closure of a directed graph:
each block has a value (ore revenue minus costs, or negative waste
mining cost) and precedence arcs to the blocks above it that must be
removed first (slope constraint). Maximum closure is solved exactly as
a min s-t cut (Dinic max-flow, implemented here). Revenue factors give
nested shells, Whittle-style.

Honest scope: exact LG for the given block values/precedence, but no
ramp/mining-width constraints, no scheduling/NPV optimisation (that is
what Deswik/Whittle add), single slope angle, values are undiscounted.
"""
import math
from collections import deque
from dataclasses import dataclass

import numpy as np

VERSION = "7.0"
TROY_G = 31.1034768


@dataclass
class OptParams:
    price_oz: float = 4000.0
    recovery_pct: float = 85.0
    payability_pct: float = 99.0
    royalty_pct: float = 5.0
    mining_cost_m3: float = 3.0      # USD per bank m3 moved (ore + waste)
    process_cost_m3: float = 4.0     # USD per bank m3 processed (ore only)
    slope_angle_deg: float = 40.0    # overall slope for precedence template
    cutoff_g_m3: float = 0.0         # 0 = derive break-even from costs/price

    def validate(self):
        errs = []
        if self.price_oz <= 0:
            errs.append("Gold price must be > 0")
        if not 0 < self.recovery_pct <= 100:
            errs.append("Recovery must be 0-100%")
        if self.mining_cost_m3 < 0 or self.process_cost_m3 < 0:
            errs.append("Costs cannot be negative")
        if not 5 < self.slope_angle_deg < 85:
            errs.append("Slope angle must be 5-85 degrees")
        return errs

    @property
    def net_price_g(self):
        """USD per gram of gold in ground, after recovery/payability/royalty."""
        return (self.price_oz / TROY_G * self.recovery_pct / 100
                * self.payability_pct / 100 * (1 - self.royalty_pct / 100))

    @property
    def breakeven_cutoff(self):
        if self.cutoff_g_m3 > 0:
            return self.cutoff_g_m3
        if self.net_price_g <= 0:
            return float("inf")
        return (self.mining_cost_m3 + self.process_cost_m3) / self.net_price_g


def block_values(model, params, revenue_factor=1.0):
    """(nx, ny, nz) block values in USD. Unestimated blocks = waste value."""
    vol = model.volume
    grade = np.where(np.isfinite(model.grade), model.grade, 0.0)
    ore_value = vol * (grade * params.net_price_g * revenue_factor
                       - params.mining_cost_m3 - params.process_cost_m3)
    waste_value = -vol * params.mining_cost_m3
    return np.maximum(ore_value, waste_value)


def precedence_offsets(grid, slope_angle_deg):
    """(di, dj) offsets in the layer above that must be mined first.

    Horizontal run per bench = dz / tan(slope). Any block above whose
    footprint intersects the slope cone footprint is a predecessor
    (conservative template, standard for LG).
    """
    run = grid.dz / math.tan(math.radians(slope_angle_deg))
    rx = int(math.ceil(run / grid.dx))
    ry = int(math.ceil(run / grid.dy))
    offsets = []
    for di in range(-rx, rx + 1):
        for dj in range(-ry, ry + 1):
            # predecessor if its footprint intersects this block's footprint
            # expanded by the slope run on every side
            if abs(di * grid.dx) < grid.dx + run and \
               abs(dj * grid.dy) < grid.dy + run:
                offsets.append((di, dj))
    return offsets


class _Dinic:
    def __init__(self, n):
        self.graph = [[] for _ in range(n)]   # edge: [to, cap, rev_index]

    def add_edge(self, u, v, cap):
        self.graph[u].append([v, cap, len(self.graph[v])])
        self.graph[v].append([u, 0, len(self.graph[u]) - 1])

    def _bfs(self, s, t, level):
        q = deque([s])
        for i in range(len(level)):
            level[i] = -1
        level[s] = 0
        while q:
            u = q.popleft()
            for v, cap, _ in self.graph[u]:
                if cap > 0 and level[v] < 0:
                    level[v] = level[u] + 1
                    q.append(v)
        return level[t] >= 0

    def _dfs(self, u, t, f, level, it):
        if u == t:
            return f
        for i in range(it[u], len(self.graph[u])):
            it[u] = i
            v, cap, rev = self.graph[u][i]
            if cap > 0 and level[v] == level[u] + 1:
                pushed = self._dfs(v, t, min(f, cap), level, it)
                if pushed:
                    self.graph[u][i][1] -= pushed
                    self.graph[v][rev][1] += pushed
                    return pushed
        return 0

    def max_flow(self, s, t):
        import sys
        sys.setrecursionlimit(max(10000, len(self.graph) * 4))
        flow, level = 0, [0] * len(self.graph)
        INF = 10 ** 18
        while self._bfs(s, t, level):
            it = [0] * len(self.graph)
            while True:
                pushed = self._dfs(s, t, INF, level, it)
                if not pushed:
                    break
                flow += pushed
        # reachable set from source in residual graph = min-cut side
        seen = [False] * len(self.graph)
        stack = [s]
        seen[s] = True
        while stack:
            u = stack.pop()
            for v, cap, _ in self.graph[u]:
                if cap > 0 and not seen[v]:
                    seen[v] = True
                    stack.append(v)
        return flow, seen


def max_closure(values, precedence):
    """Exact maximum-weight closure.

    values: 1D array of node weights (floats, scaled to integer dollars).
    precedence: list of (node, predecessor) — selecting node requires
    selecting predecessor. Returns boolean mask of the optimal closure.
    """
    values = np.asarray(values, dtype=float)
    n = len(values)
    scale = 1  # integer dollars; block values are >> $1
    weights = np.rint(values * scale).astype(np.int64)
    total_pos = int(weights[weights > 0].sum())
    dinic = _Dinic(n + 2)
    SRC, SNK = n, n + 1
    for i, w in enumerate(weights):
        if w > 0:
            dinic.add_edge(SRC, i, int(w))
        elif w < 0:
            dinic.add_edge(i, SNK, int(-w))
    INF = total_pos + int(-weights[weights < 0].sum()) + 1
    for node, pred in precedence:
        dinic.add_edge(int(node), int(pred), INF)
    _flow, seen = dinic.max_flow(SRC, SNK)
    return np.array(seen[:n], dtype=bool)


def ultimate_pit(model, params, revenue_factor=1.0):
    """LG ultimate pit mask (nx, ny, nz) bool at a revenue factor."""
    errs = params.validate()
    if errs:
        raise ValueError("\n".join(errs))
    g = model.grid
    values = block_values(model, params, revenue_factor)
    offsets = precedence_offsets(g, params.slope_angle_deg)
    nx, ny, nz = values.shape

    def idx(i, j, k):
        return (i * ny + j) * nz + k

    precedence = []
    for i in range(nx):
        for j in range(ny):
            for k in range(1, nz):        # k=0 top layer has no predecessors
                for di, dj in offsets:
                    pi, pj = i + di, j + dj
                    if 0 <= pi < nx and 0 <= pj < ny:
                        precedence.append((idx(i, j, k), idx(pi, pj, k - 1)))
    mask = max_closure(values.reshape(-1), precedence)
    return mask.reshape(nx, ny, nz)


def shell_stats(model, params, mask, revenue_factor=1.0):
    """Ore/waste/grade/value of one shell (values at RF=1 economics)."""
    vol = model.volume
    grade = np.where(np.isfinite(model.grade), model.grade, 0.0)
    cutoff = params.breakeven_cutoff
    ore = mask & (grade >= cutoff)
    waste = mask & ~ore
    values = block_values(model, params, 1.0)
    depth = 0.0
    if mask.any():
        layers = np.where(mask.any(axis=(0, 1)))[0]
        depth = float((layers.max() + 1) * model.grid.dz)
    return dict(revenue_factor=float(revenue_factor),
                blocks=int(mask.sum()),
                ore_m3=float(ore.sum() * vol),
                waste_m3=float(waste.sum() * vol),
                total_m3=float(mask.sum() * vol),
                strip_ratio=float(waste.sum() / ore.sum()) if ore.any() else None,
                ore_grade=float(grade[ore].mean()) if ore.any() else 0.0,
                gold_g=float(grade[ore].sum() * vol) if ore.any() else 0.0,
                gold_oz=float(grade[ore].sum() * vol / TROY_G) if ore.any() else 0.0,
                value_usd=float(values[mask].sum()) if mask.any() else 0.0,
                depth_m=depth, cutoff_g_m3=float(cutoff))


def nested_shells(model, params, revenue_factors=(0.5, 0.6, 0.7, 0.8, 0.9, 1.0)):
    """Whittle-style nested shells: [(rf, mask, stats), ...] ascending RF."""
    out = []
    for rf in sorted(revenue_factors):
        mask = ultimate_pit(model, params, rf)
        out.append((float(rf), mask, shell_stats(model, params, mask, rf)))
    return out


def shell_crest_polygon(model, mask):
    """Convex hull of mined top-layer block corners -> crest polygon text
    points [(x, y), ...] for sending the shell to 3D Design."""
    g = model.grid
    top = mask[:, :, 0]
    pts = []
    for i, j in zip(*np.where(top)):
        x0 = g.origin_x + i * g.dx
        y0 = g.origin_y + j * g.dy
        pts += [(x0, y0), (x0 + g.dx, y0), (x0, y0 + g.dy), (x0 + g.dx, y0 + g.dy)]
    if len(pts) < 3:
        raise ValueError("Shell has no surface blocks — optimisation khaali hai")
    pts = sorted(set(pts))

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower, upper = [], []
    for p in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    for p in reversed(pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    hull = lower[:-1] + upper[:-1]
    if len(hull) < 3:
        raise ValueError("Shell crest hull degenerate hai")
    return hull


# ---------------- drawing ----------------
def draw_shell_slice(ax, model, mask, params, layer=0, title=None):
    """Plan slice: grade colours, shell boundary, ore/waste in shell."""
    g = model.grid
    layer = int(np.clip(layer, 0, g.nz - 1))
    grade = model.grade[:, :, layer].T
    extent = [g.origin_x, g.origin_x + g.nx * g.dx,
              g.origin_y, g.origin_y + g.ny * g.dy]
    vmax = max(float(np.nanmax(model.grade)) if np.isfinite(model.grade).any() else 1.0, 0.01)
    im = ax.imshow(grade, origin="lower", extent=extent, cmap="YlOrRd",
                   vmin=0, vmax=vmax, aspect="equal", alpha=0.9)
    ax.figure.colorbar(im, ax=ax, shrink=0.85).set_label("grade g/m3", fontsize=8)
    xs = g.origin_x + (np.arange(g.nx) + 0.5) * g.dx
    ys = g.origin_y + (np.arange(g.ny) + 0.5) * g.dy
    shell = mask[:, :, layer].T.astype(float)
    if shell.max() > 0:
        ax.contour(xs, ys, shell, levels=[0.5], colors="darkblue", linewidths=2.2)
    z_top = g.top_z - layer * g.dz
    ax.set_title(title or f"Pit shell slice — bench {layer + 1} "
                          f"(z {z_top - g.dz:.0f}–{z_top:.0f} m), blue = shell")
    ax.set_xlabel("x (m)"); ax.set_ylabel("y (m)")
    return ax


def draw_shell_3d(ax, model, mask, params, title=None):
    """3D shell blocks: ore by grade, waste in shell grey. Drag to rotate."""
    import matplotlib.cm as cm
    import matplotlib.colors as mcolors
    g = model.grid
    centres = g.centres()
    grade = np.where(np.isfinite(model.grade), model.grade, 0.0)
    cutoff = params.breakeven_cutoff
    vmax = max(float(grade.max()) if grade.size else 1.0, 0.01)
    norm = mcolors.Normalize(0, vmax)
    cmap = cm.get_cmap("YlOrRd")
    for i, j, k in zip(*np.where(mask)):
        x, y, z = centres[i, j, k]
        if grade[i, j, k] >= cutoff:
            colour, alpha = cmap(norm(grade[i, j, k])), 0.95
        else:
            colour, alpha = "0.75", 0.13
        ax.bar3d(x - g.dx / 2, y - g.dy / 2, z - g.dz / 2, g.dx, g.dy, g.dz,
                 color=colour, alpha=alpha, shade=True, edgecolor="none")
    xr, yr, zr = g.nx * g.dx, g.ny * g.dy, g.nz * g.dz
    ax.set_box_aspect((xr, yr, max(zr, 0.18 * max(xr, yr))))
    ax.set_title(title or "Ultimate pit shell 3D (ore coloured, waste grey) — drag to rotate")
    ax.set_xlabel("x (m)"); ax.set_ylabel("y (m)"); ax.set_zlabel("z (m)")
    ax.set_zticks([g.top_z - i * g.dz for i in range(0, g.nz + 1, 2)])
    return ax


def draw_shells_chart(ax, shells):
    """Nested shells: ore/waste/value vs revenue factor."""
    rf = [s[0] for s in shells]
    stats = [s[2] for s in shells]
    ax.bar([r - 0.02 for r in rf], [s["ore_m3"] / 1000 for s in stats],
           width=0.04, color="tab:green", label="ore 000 m3")
    ax.bar([r + 0.02 for r in rf], [s["waste_m3"] / 1000 for s in stats],
           width=0.04, color="0.7", label="waste 000 m3")
    ax.set_xlabel("revenue factor"); ax.set_ylabel("000 m3")
    ax2 = ax.twinx()
    ax2.plot(rf, [s["value_usd"] / 1e6 for s in stats], marker="o",
             color="tab:red", label="shell value USD m")
    ax2.set_ylabel("value USD million", color="tab:red")
    ax.set_title("Nested pit shells (Lerchs-Grossmann)")
    ax.legend(fontsize=7, loc="upper left")
    ax.grid(alpha=0.3)
    return ax
