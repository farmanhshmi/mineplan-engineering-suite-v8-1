"""Block modelling (v7): regular 3D block grid + grade estimation.

Estimation methods implemented here with numpy:
- IDW (inverse distance weighting, 3D)
- Ordinary kriging with spherical / exponential / Gaussian variogram
  (nugget, sill, range; nearest-neighbour search, simple and honest)

Honest scope: regular (non-sub-blocked) model, isotropic variogram,
vertical drillholes assumed (sample z from depth below surface), no
wireframe/domain constraints, no anisotropy/rotation, no conditional
simulation. Surpac/Leapfrog do all of that; this is the core estimator.
"""
import csv
import math
from dataclasses import dataclass

import numpy as np

VERSION = "7.0"
MODELS = ("spherical", "exponential", "gaussian")


@dataclass
class GridParams:
    origin_x: float = -160.0     # west edge of block (0,0,0)
    origin_y: float = -110.0     # south edge
    top_z: float = 100.0         # top of first (uppermost) bench layer
    dx: float = 20.0
    dy: float = 20.0
    dz: float = 5.0              # bench height
    nx: int = 16
    ny: int = 11
    nz: int = 8                  # layers downward from top_z
    density: float = 1.8         # t/m3

    def validate(self):
        errs = []
        if self.dx <= 0 or self.dy <= 0 or self.dz <= 0:
            errs.append("Block size dx/dy/dz must be > 0")
        if min(self.nx, self.ny, self.nz) < 1:
            errs.append("Block counts nx/ny/nz must be >= 1")
        if self.nx * self.ny * self.nz > 200000:
            errs.append("Block model too large (>200,000 blocks) — barha block size rakhein")
        if self.density <= 0:
            errs.append("Density must be > 0")
        return errs

    @property
    def block_volume(self):
        return self.dx * self.dy * self.dz

    def centres(self):
        """(nx, ny, nz, 3) array of block centre coordinates; k=0 is top layer."""
        xs = self.origin_x + (np.arange(self.nx) + 0.5) * self.dx
        ys = self.origin_y + (np.arange(self.ny) + 0.5) * self.dy
        zs = self.top_z - (np.arange(self.nz) + 0.5) * self.dz
        gx, gy, gz = np.meshgrid(xs, ys, zs, indexing="ij")
        return np.stack([gx, gy, gz], axis=-1)


@dataclass
class Variogram:
    model: str = "spherical"
    nugget: float = 0.01
    sill: float = 0.10           # partial sill (total = nugget + sill)
    range_m: float = 80.0

    def validate(self):
        errs = []
        if str(self.model).lower() not in MODELS:
            errs.append("Variogram model: spherical, exponential or gaussian")
        if self.nugget < 0 or self.sill <= 0 or self.range_m <= 0:
            errs.append("Variogram nugget >= 0, sill > 0, range > 0")
        return errs

    def gamma(self, h):
        """Semivariogram value at lag h (array or scalar)."""
        h = np.asarray(h, dtype=float)
        r = np.clip(h / self.range_m, 0.0, None)
        m = str(self.model).lower()
        if m == "spherical":
            f = np.where(r >= 1.0, 1.0, 1.5 * r - 0.5 * r ** 3)
        elif m == "exponential":
            f = 1.0 - np.exp(-3.0 * r)
        else:  # gaussian
            f = 1.0 - np.exp(-3.0 * r ** 2)
        g = self.nugget + self.sill * f
        return np.where(h <= 0, 0.0, g)

    def covariance(self, h):
        return (self.nugget + self.sill) - self.gamma(h)


def sample_points(samples, surface_elev=100.0):
    """planning_core.Sample list -> (N,3) xyz + (N,) grades.

    Vertical holes: z = surface_elev - interval midpoint depth.
    """
    if not samples:
        raise ValueError("No samples — pehle sample/drillhole CSV import karein")
    xyz = np.array([[s.x, s.y, surface_elev - (s.depth_from + s.depth_to) / 2.0]
                    for s in samples], dtype=float)
    grades = np.array([s.grade_g_m3 for s in samples], dtype=float)
    return xyz, grades


def _nearest(xyz, target, max_samples):
    d = np.linalg.norm(xyz - target, axis=1)
    idx = np.argsort(d)[:max_samples]
    return idx, d[idx]


def idw_estimate(xyz, grades, targets, power=2.0, max_samples=24, max_distance=None):
    """IDW grade at each target (M,3). NaN where nothing within max_distance."""
    xyz = np.asarray(xyz, float); grades = np.asarray(grades, float)
    out = np.full(len(targets), np.nan)
    for i, t in enumerate(targets):
        idx, d = _nearest(xyz, t, max_samples)
        if max_distance is not None:
            keep = d <= max_distance
            idx, d = idx[keep], d[keep]
            if len(idx) == 0:
                continue
        if d[0] < 1e-9:
            out[i] = grades[idx[0]]
            continue
        w = 1.0 / d ** power
        out[i] = float(np.dot(w, grades[idx]) / w.sum())
    return out


def krige_point(xyz, grades, target, variogram, max_samples=24):
    """Ordinary kriging at one point -> (estimate, kriging_variance).

    Exact interpolator when nugget = 0 and target is a sample location.
    """
    idx, _ = _nearest(xyz, target, max_samples)
    pts, vals = xyz[idx], grades[idx]
    n = len(pts)
    dmat = np.linalg.norm(pts[:, None, :] - pts[None, :, :], axis=2)
    K = variogram.covariance(dmat)
    k = variogram.covariance(np.linalg.norm(pts - target, axis=1))
    A = np.zeros((n + 1, n + 1))
    A[:n, :n] = K
    A[:n, n] = 1.0
    A[n, :n] = 1.0
    b = np.concatenate([k, [1.0]])
    try:
        sol = np.linalg.solve(A, b)
    except np.linalg.LinAlgError:
        sol = np.linalg.lstsq(A, b, rcond=None)[0]
    w, mu = sol[:n], sol[n]
    est = float(np.dot(w, vals))
    var = float(variogram.nugget + variogram.sill - np.dot(w, k) - mu)
    return est, max(var, 0.0)


def kriging_estimate(xyz, grades, targets, variogram, max_samples=24,
                     max_distance=None):
    """Ordinary kriging at each target -> (estimates, variances)."""
    xyz = np.asarray(xyz, float); grades = np.asarray(grades, float)
    est = np.full(len(targets), np.nan)
    var = np.full(len(targets), np.nan)
    for i, t in enumerate(targets):
        if max_distance is not None and np.min(np.linalg.norm(xyz - t, axis=1)) > max_distance:
            continue
        est[i], var[i] = krige_point(xyz, grades, t, variogram, max_samples)
    return est, var


@dataclass
class BlockModel:
    grid: GridParams
    grade: object = None         # (nx, ny, nz) g/m3, NaN = unestimated
    variance: object = None      # kriging variance or None (IDW)
    method: str = "kriging"

    @property
    def volume(self):
        return self.grid.block_volume

    def summary(self, cutoff=0.10):
        g = self.grade
        est = np.isfinite(g)
        ore = est & (g >= cutoff)
        vol = self.volume
        return dict(blocks=int(g.size), estimated=int(est.sum()),
                    ore_blocks=int(ore.sum()), waste_blocks=int((est & ~ore).sum()),
                    ore_m3=float(ore.sum() * vol),
                    ore_tonnes=float(ore.sum() * vol * self.grid.density),
                    ore_grade=float(np.nanmean(g[ore])) if ore.any() else 0.0,
                    contained_gold_g=float(np.nansum(g[ore]) * vol) if ore.any() else 0.0,
                    max_grade=float(np.nanmax(g)) if est.any() else 0.0,
                    mean_grade=float(np.nanmean(g)) if est.any() else 0.0)

    def grade_tonnage(self, cutoffs=None):
        """Rows [cutoff, ore_m3, tonnes, grade_g_m3, gold_g] from block model."""
        g = self.grade[np.isfinite(self.grade)]
        if cutoffs is None:
            top = float(g.max()) if g.size else 0.0
            cutoffs = [top * i / 10 for i in range(10)]
        rows = []
        for c in cutoffs:
            sel = g[g >= c]
            rows.append([float(c), float(sel.size * self.volume),
                         float(sel.size * self.volume * self.grid.density),
                         float(sel.mean()) if sel.size else 0.0,
                         float(sel.sum() * self.volume)])
        return rows

    def export_csv(self, path, cutoff=0.10):
        centres = self.grid.centres()
        with open(path, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["i", "j", "k", "x", "y", "z", "dx", "dy", "dz",
                        "grade_g_m3", "kriging_variance", "class"])
            nx, ny, nz = self.grade.shape
            for i in range(nx):
                for j in range(ny):
                    for k in range(nz):
                        g = self.grade[i, j, k]
                        var = "" if self.variance is None else f"{self.variance[i, j, k]:.5f}"
                        cls = ("unestimated" if not np.isfinite(g)
                               else "ore" if g >= cutoff else "waste")
                        w.writerow([i, j, k,
                                    f"{centres[i, j, k, 0]:.2f}", f"{centres[i, j, k, 1]:.2f}",
                                    f"{centres[i, j, k, 2]:.2f}",
                                    self.grid.dx, self.grid.dy, self.grid.dz,
                                    "" if not np.isfinite(g) else f"{g:.4f}", var, cls])


def estimate_model(samples, grid, method="kriging", variogram=None,
                   surface_elev=100.0, idw_power=2.0, max_samples=24,
                   max_distance=None):
    errs = grid.validate()
    if errs:
        raise ValueError("\n".join(errs))
    xyz, grades = sample_points(samples, surface_elev)
    targets = grid.centres().reshape(-1, 3)
    method = str(method).lower()
    if method == "idw":
        est = idw_estimate(xyz, grades, targets, idw_power, max_samples, max_distance)
        var = None
    elif method == "kriging":
        vg = variogram or Variogram()
        errs = vg.validate()
        if errs:
            raise ValueError("\n".join(errs))
        est, var = kriging_estimate(xyz, grades, targets, vg, max_samples, max_distance)
        var = var.reshape(grid.nx, grid.ny, grid.nz)
    else:
        raise ValueError("Method must be 'idw' or 'kriging'")
    return BlockModel(grid=grid, grade=est.reshape(grid.nx, grid.ny, grid.nz),
                      variance=var, method=method)


# ---------------- synthetic sample deposit ----------------
def sample_deposit_samples(seed=7):
    """Synthetic placer channel deposit -> planning_core.Sample list.

    Sinuous pay channel along x, pay from ~10 m to ~28 m depth, waste
    above/below. Deterministic (seeded) so tests and demo agree.
    """
    import planning_core as pc
    rng = np.random.default_rng(seed)
    samples = []
    hole = 0
    for hx in range(-140, 141, 40):
        for hy in range(-80, 81, 40):
            hole += 1
            centre_y = 25.0 * math.sin(hx / 90.0)
            dist = abs(hy - centre_y)
            channel = math.exp(-(dist / 40.0) ** 2)
            for top in range(0, 40, 2):
                mid = top + 1.0
                pay = math.exp(-((mid - 19.0) / 6.0) ** 2)
                grade = 0.01 + 0.55 * channel * pay
                grade *= float(rng.lognormal(mean=0.0, sigma=0.25))
                samples.append(pc.Sample(f"DH{hole:02d}", float(hx), float(hy),
                                         float(top), float(top + 2),
                                         round(float(grade), 4)))
    return samples


def write_sample_csv(path, seed=7):
    samples = sample_deposit_samples(seed)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["hole_id", "x", "y", "depth_from", "depth_to", "grade_g_m3"])
        for s in samples:
            w.writerow([s.hole_id, s.x, s.y, s.depth_from, s.depth_to, s.grade_g_m3])
    return path


# ---------------- drawing ----------------
def draw_slice(ax, model, layer=0, cutoff=0.10, holes=None):
    """Plan slice of one bench layer (k=0 top)."""
    g = model.grid
    layer = int(np.clip(layer, 0, g.nz - 1))
    data = model.grade[:, :, layer].T          # (ny, nx) for imshow
    extent = [g.origin_x, g.origin_x + g.nx * g.dx,
              g.origin_y, g.origin_y + g.ny * g.dy]
    vmax = max(float(np.nanmax(model.grade)) if np.isfinite(model.grade).any() else 1.0, 0.01)
    im = ax.imshow(data, origin="lower", extent=extent, cmap="YlOrRd",
                   vmin=0, vmax=vmax, aspect="equal")
    ax.figure.colorbar(im, ax=ax, shrink=0.85).set_label("grade g/m3", fontsize=8)
    # ore outline at cut-off
    try:
        xs = g.origin_x + (np.arange(g.nx) + 0.5) * g.dx
        ys = g.origin_y + (np.arange(g.ny) + 0.5) * g.dy
        ax.contour(xs, ys, data, levels=[cutoff], colors="darkgreen", linewidths=1.6)
    except Exception:
        pass
    if holes:
        ax.scatter([h[1] for h in holes], [h[2] for h in holes], marker="x",
                   color="k", s=25, label="drillholes")
        ax.legend(fontsize=7)
    z_top = g.top_z - layer * g.dz
    ax.set_title(f"Block model slice — bench {layer + 1} "
                 f"(z {z_top - g.dz:.0f}–{z_top:.0f} m), green = {cutoff:g} g/m3 cut-off")
    ax.set_xlabel("x (m)"); ax.set_ylabel("y (m)")
    return ax


def draw_blocks_3d(ax, model, cutoff=0.10, max_blocks=4000):
    """3D blocks coloured by grade; waste shown faint. Drag to rotate."""
    import matplotlib.cm as cm
    import matplotlib.colors as mcolors
    g = model.grid
    centres = g.centres()
    grade = model.grade
    vmax = max(float(np.nanmax(grade)) if np.isfinite(grade).any() else 1.0, 0.01)
    norm = mcolors.Normalize(0, vmax)
    cmap = cm.get_cmap("YlOrRd")
    idx = np.argwhere(np.isfinite(grade))
    # draw ore fully; thin out waste so the pit shape stays readable
    ore = [tuple(v) for v in idx if grade[tuple(v)] >= cutoff]
    waste = [tuple(v) for v in idx if grade[tuple(v)] < cutoff]
    if len(ore) + len(waste) > max_blocks:
        step = int(math.ceil(len(waste) / max(1, max_blocks - len(ore))))
        waste = waste[::step]
    for i, j, k in waste:
        x, y, z = centres[i, j, k]
        ax.bar3d(x - g.dx / 2, y - g.dy / 2, z - g.dz / 2, g.dx, g.dy, g.dz,
                 color="0.85", alpha=0.05, shade=True, edgecolor="none")
    for i, j, k in ore:
        x, y, z = centres[i, j, k]
        ax.bar3d(x - g.dx / 2, y - g.dy / 2, z - g.dz / 2, g.dx, g.dy, g.dz,
                 color=cmap(norm(grade[i, j, k])), alpha=0.95, shade=True,
                 edgecolor="none")
    xr = g.nx * g.dx; yr = g.ny * g.dy; zr = g.nz * g.dz
    ax.set_box_aspect((xr, yr, max(zr, 0.18 * max(xr, yr))))
    ax.set_title(f"Block model 3D ({model.method}) — ore >= {cutoff:g} g/m3 coloured, "
                 "waste faint — drag to rotate")
    ax.set_xlabel("x (m)"); ax.set_ylabel("y (m)"); ax.set_zlabel("z (m)")
    ax.set_zticks([g.top_z - i * g.dz for i in range(0, g.nz + 1, 2)])
    sm = cm.ScalarMappable(norm=norm, cmap=cmap)
    ax.figure.colorbar(sm, ax=ax, shrink=0.7).set_label("grade g/m3", fontsize=8)
    return ax


def draw_grade_tonnage(ax, model):
    rows = model.grade_tonnage()
    cut = [r[0] for r in rows]
    ax.plot(cut, [r[1] / 1000 for r in rows], marker="o", color="tab:blue",
            label="ore volume (000 m3)")
    ax.set_xlabel("cut-off grade g/m3"); ax.set_ylabel("ore 000 m3", color="tab:blue")
    ax2 = ax.twinx()
    ax2.plot(cut, [r[3] for r in rows], marker="s", color="tab:red", label="grade g/m3")
    ax2.set_ylabel("average grade g/m3", color="tab:red")
    ax.set_title("Grade–tonnage (block model)")
    ax.grid(alpha=0.3)
    return ax
