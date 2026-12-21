"""Bench & berm geometric design for MinePlan Engineering Suite V8.1.

Pure geometry, no GUI imports (matplotlib only inside the draw helper).

Conventions
-----------
* Benches are numbered B1 (top, at surface) downwards: B1, B2, ..., Bn.
* The cross-section is centred on x = 0; x is horizontal offset (m),
  z is elevation (m). Both walls are mirror images (symmetric section).
* A bench face runs from its toe (bottom of face) up/outward to its crest
  (top of face). The berm (catch bench) listed for bench Bi is the flat
  width at the toe elevation of Bi, i.e. between the toe of Bi and the
  crest of B(i+1). The bottom bench has no berm below it (pit floor), so
  a berm value supplied for the last bench is ignored (with a warning).
* Individual bench heights / berm widths / face angles may be given as
  lists (top bench first); otherwise the scalar values apply to all.

IMPORTANT (shown in the UI as well): this is GEOMETRIC slope design only.
It is NOT a geotechnical stability verification — slope stability, factor of
safety, groundwater and rock-mass checks need a qualified geotechnical study.
"""
import csv
import math
from dataclasses import dataclass, field

VERSION = "8.1"

DISCLAIMER = ("Geometric slope design only — NOT geotechnical stability "
              "verification. Factor of safety, groundwater and rock-mass "
              "checks require a qualified geotechnical study. / "
              "Ye sirf geometric design hai, geotechnical stability ki "
              "tasdeeq nahi — asal project se pehle geotechnical study zaroor karwayein.")

# Engineering-guidance thresholds (warnings only, never errors). Placer /
# alluvial pits are dug in unconsolidated gravel/sand, so steep faces and
# steep overall slopes that are routine in hard rock are unrealistic here.
FACE_ANGLE_WARN_DEG = 70.0
OVERALL_SLOPE_WARN_DEG = 45.0
BERM_MIN_FRACTION = 1.0 / 3.0
BENCH_HEIGHT_WARN_M = 15.0


@dataclass
class CalcStep:
    """One structured calculation explanation for the GUI to display."""
    name: str
    formula: str
    substitution: str
    result: float
    unit: str
    note: str = ""

    def as_row(self):
        return [self.name, self.formula, self.substitution,
                round(self.result, 4), self.unit, self.note]


@dataclass
class BenchSpec:
    """One bench: height, face angle, and berm width below its toe."""
    height_m: float = 5.0
    face_angle_deg: float = 65.0
    berm_width_m: float = 5.0


@dataclass
class BenchParams:
    # Scalar (uniform) design — original V8 interface, unchanged.
    bench_height_m: float = 5.0
    face_angle_deg: float = 65.0
    berm_width_m: float = 5.0
    benches: int = 7
    pit_bottom_width_m: float = 40.0     # pit floor width
    surface_elev_m: float = 100.0        # top (crest) elevation control
    # V8.1 additions (all optional).
    bench_heights_m: list = None         # per bench, B1 (top) first
    berm_widths_m: list = None           # per bench (berm below toe), B1 first
    face_angles_deg: list = None         # per bench, B1 first
    floor_elev_m: float = None           # bottom elevation control
    strike_length_m: float = None        # if given, prismatic volume computed

    def bench_count(self):
        if self.bench_heights_m is not None:
            return len(self.bench_heights_m)
        return int(self.benches)

    def heights(self):
        n = self.bench_count()
        if self.bench_heights_m is not None:
            return [float(h) for h in self.bench_heights_m]
        return [float(self.bench_height_m)] * n

    def face_angles(self):
        n = self.bench_count()
        if self.face_angles_deg is not None:
            return [float(a) for a in self.face_angles_deg]
        return [float(self.face_angle_deg)] * n

    def berms(self):
        """Berm below each bench toe, top first; last entry always 0."""
        n = self.bench_count()
        if self.berm_widths_m is not None:
            vals = [float(b) for b in self.berm_widths_m]
            if len(vals) == n - 1:
                vals = vals + [0.0]
            elif len(vals) == n:
                vals = vals[:-1] + [0.0]
            return vals
        return [float(self.berm_width_m)] * max(0, n - 1) + [0.0]

    def validate(self):
        """Hard errors (empty = valid). Guidance warnings are separate."""
        errs = []
        n = self.bench_count()
        if n < 1 or n > 60:
            return [f"Number of benches must be 1-60 (got {n})"]
        if self.bench_heights_m is not None and int(self.benches) != n \
                and int(self.benches) != 7:
            errs.append(f"benches={self.benches} does not match "
                        f"{n} bench heights given")
        if self.face_angles_deg is not None and len(self.face_angles_deg) != n:
            errs.append(f"face_angles_deg has {len(self.face_angles_deg)} values "
                        f"but there are {n} benches")
        if self.berm_widths_m is not None and len(self.berm_widths_m) not in (n, n - 1):
            errs.append(f"berm_widths_m must have {n} or {n - 1} values "
                        f"(got {len(self.berm_widths_m)})")
        if errs:
            return errs
        for i, h in enumerate(self.heights(), 1):
            if not math.isfinite(h) or h <= 0:
                errs.append(f"B{i} bench height must be > 0 m (got {h})")
        for i, a in enumerate(self.face_angles(), 1):
            if not math.isfinite(a) or not (0 < a < 90):
                errs.append(f"B{i} face angle must be between 0 and 90 degrees "
                            f"exclusive (got {a}); 90 deg is a vertical face "
                            f"with zero horizontal run and is not allowed")
        for i, b in enumerate(self.berms(), 1):
            if not math.isfinite(b) or b < 0:
                errs.append(f"B{i} berm width cannot be negative (got {b} m)")
        if not math.isfinite(self.pit_bottom_width_m) or self.pit_bottom_width_m <= 0:
            errs.append(f"Pit floor (bottom) width must be > 0 m "
                        f"(got {self.pit_bottom_width_m})")
        if not math.isfinite(self.surface_elev_m):
            errs.append("Surface elevation must be a number")
        if self.floor_elev_m is not None:
            if self.floor_elev_m >= self.surface_elev_m:
                errs.append(f"Floor elevation ({self.floor_elev_m} m) must be "
                            f"below surface elevation ({self.surface_elev_m} m)")
            else:
                implied = self.surface_elev_m - sum(self.heights())
                if abs(implied - self.floor_elev_m) > 0.01:
                    errs.append(
                        f"Elevations inconsistent: surface {self.surface_elev_m} m "
                        f"minus bench heights {sum(self.heights()):.2f} m gives floor "
                        f"{implied:.2f} m, not {self.floor_elev_m} m. Adjust bench "
                        f"heights or the floor elevation.")
        if self.strike_length_m is not None and self.strike_length_m <= 0:
            errs.append(f"Strike length must be > 0 m (got {self.strike_length_m})")
        return errs

    def warnings(self):
        """Engineering-guidance warnings (design still generates)."""
        warns = []
        if self.validate():
            return warns
        heights, angles, berms = self.heights(), self.face_angles(), self.berms()
        for i, (h, a, b) in enumerate(zip(heights, angles, berms), 1):
            if a > FACE_ANGLE_WARN_DEG:
                warns.append(
                    f"B{i} face angle {a:.0f} deg > {FACE_ANGLE_WARN_DEG:.0f} deg: "
                    f"unrealistic for placer/alluvial material — expect slumping "
                    f"unless a geotechnical study supports it.")
            if h > BENCH_HEIGHT_WARN_M:
                warns.append(
                    f"B{i} bench height {h:.1f} m is tall for placer excavation; "
                    f"check excavator reach and face stability.")
            if i < len(heights):
                if b == 0:
                    warns.append(
                        f"B{i} has no catch berm (0 m): material from the B{i} face "
                        f"falls straight onto the bench below.")
                elif b < h * BERM_MIN_FRACTION:
                    warns.append(
                        f"B{i} berm {b:.2f} m is less than bench height/3 "
                        f"({h / 3:.2f} m) — practical catch-berm guidance for "
                        f"ravel retention; consider widening.")
        if self.berm_widths_m is not None \
                and len(self.berm_widths_m) == len(heights) \
                and self.berm_widths_m[-1]:
            warns.append("Berm below the bottom bench is ignored — the pit floor "
                         "is at the bottom bench toe.")
        return warns

    @classmethod
    def from_specs(cls, specs, pit_bottom_width_m=40.0, surface_elev_m=100.0,
                   strike_length_m=None):
        """Build params from a list of BenchSpec (B1 top first)."""
        specs = list(specs)
        return cls(benches=len(specs),
                   bench_heights_m=[s.height_m for s in specs],
                   face_angles_deg=[s.face_angle_deg for s in specs],
                   berm_widths_m=[s.berm_width_m for s in specs],
                   pit_bottom_width_m=pit_bottom_width_m,
                   surface_elev_m=surface_elev_m,
                   strike_length_m=strike_length_m)

    @classmethod
    def from_elevations(cls, surface_elev_m, floor_elev_m, benches,
                        face_angle_deg=65.0, berm_width_m=5.0,
                        pit_bottom_width_m=40.0, strike_length_m=None):
        """Uniform benches filling exactly from floor to surface elevation."""
        if floor_elev_m >= surface_elev_m:
            raise ValueError(f"Floor elevation ({floor_elev_m} m) must be below "
                             f"surface elevation ({surface_elev_m} m)")
        if int(benches) < 1:
            raise ValueError("Number of benches must be at least 1")
        depth = surface_elev_m - floor_elev_m
        return cls(bench_height_m=depth / int(benches), benches=int(benches),
                   face_angle_deg=face_angle_deg, berm_width_m=berm_width_m,
                   pit_bottom_width_m=pit_bottom_width_m,
                   surface_elev_m=surface_elev_m, floor_elev_m=floor_elev_m,
                   strike_length_m=strike_length_m)


def shoelace_area(points):
    """Exact polygon area by the shoelace formula. points: [(x, z), ...]."""
    a = 0.0
    for i, (x1, z1) in enumerate(points):
        x2, z2 = points[(i + 1) % len(points)]
        a += x1 * z2 - x2 * z1
    return abs(a) / 2.0


@dataclass
class BenchDesign:
    params: BenchParams
    depth_m: float = 0.0
    floor_elev_m: float = 0.0
    crest_width_m: float = 0.0
    wall_run_m: float = 0.0
    overall_slope_deg: float = 0.0
    inter_ramp_deg: float = 0.0
    bench_run_m: float = 0.0            # face run of B1 (legacy field)
    floor_width_m: float = 0.0
    section_area_m2: float = 0.0        # excavation void cross-section area
    volume_m3: float = None             # prismatic, if strike length given
    points: list = field(default_factory=list)    # [(x, z, label)] L crest->R crest
    crest_toe: list = field(default_factory=list) # per-bench rows, B1 first
    dimensions: list = field(default_factory=list)
    calculations: list = field(default_factory=list)  # list[CalcStep]
    warnings: list = field(default_factory=list)

    def summary_rows(self):
        p = self.params
        rows = [
            ["Benches", p.bench_count()],
            ["Bench heights B1..Bn (m)", ", ".join(f"{h:g}" for h in p.heights())],
            ["Bench face angles B1..Bn (deg)",
             ", ".join(f"{a:g}" for a in p.face_angles())],
            ["Berm widths below B1..B(n-1) (m)",
             ", ".join(f"{b:g}" for b in p.berms()[:-1]) or "—"],
            ["Pit depth (m)", round(self.depth_m, 2)],
            ["Surface elevation (m)", p.surface_elev_m],
            ["Floor elevation (m)", round(self.floor_elev_m, 2)],
            ["Pit floor width (m)", round(self.floor_width_m, 2)],
            ["Crest width at surface (m)", round(self.crest_width_m, 2)],
            ["Wall horizontal run, one side (m)", round(self.wall_run_m, 2)],
            ["Inter-ramp angle (deg)", round(self.inter_ramp_deg, 2)],
            ["Overall slope angle (deg)", round(self.overall_slope_deg, 2)],
            ["Cross-section area (m2)", round(self.section_area_m2, 2)],
        ]
        if self.volume_m3 is not None:
            rows.append([f"Excavation volume, prismatic x {p.strike_length_m:g} m (m3)",
                         round(self.volume_m3, 1)])
        return rows

    def calculation_rows(self):
        return [c.as_row() for c in self.calculations]


def generate_bench_design(params):
    """Stepped cross-section, centred on x=0. Raises ValueError on bad input."""
    errs = params.validate()
    if errs:
        raise ValueError("\n".join(errs))
    p = params
    heights, angles, berms = p.heights(), p.face_angles(), p.berms()
    n = len(heights)
    face_runs = [h / math.tan(math.radians(a)) for h, a in zip(heights, angles)]
    depth = sum(heights)
    floor_z = p.surface_elev_m - depth
    # One wall from the floor edge outward/upward. Work bottom bench first:
    # toe of Bn is the floor edge; crest of Bi, then berm below B(i-1) toe...
    # Offset of each bench toe from the floor edge (right wall):
    toe_offset = [0.0] * n
    x = 0.0
    for i in range(n - 1, -1, -1):
        toe_offset[i] = x
        x += face_runs[i]
        if i > 0:
            x += berms[i - 1]      # berm below toe of bench above
    wall_run = x
    half_floor = p.pit_bottom_width_m / 2.0
    crest_width = p.pit_bottom_width_m + 2 * wall_run
    overall = math.degrees(math.atan2(depth, wall_run)) if wall_run > 0 else 90.0
    # Inter-ramp angle: slope of the bench stack itself (crest of B1 to toe
    # of Bn). With no ramp cut into this section it equals the overall slope;
    # they differ only when a ramp width is included in the overall wall.
    inter_ramp = overall

    rows = []
    z_crest = p.surface_elev_m
    for i in range(n):
        z_toe = z_crest - heights[i]
        crest_x = half_floor + toe_offset[i] + face_runs[i]
        toe_x = half_floor + toe_offset[i]
        # Bench-stack (berm-to-berm) angle for this bench + its catch berm.
        stack_run = face_runs[i] + (berms[i] if i < n - 1 else 0.0)
        rows.append(dict(
            bench=i + 1, label=f"B{i + 1}",
            height_m=heights[i], face_angle_deg=angles[i],
            face_run_m=face_runs[i], berm_below_m=berms[i],
            crest=(round(crest_x, 3), round(z_crest, 3)),
            toe=(round(toe_x, 3), round(z_toe, 3)),
            crest_left=(round(-crest_x, 3), round(z_crest, 3)),
            toe_left=(round(-toe_x, 3), round(z_toe, 3)),
            crest_elev_m=z_crest, toe_elev_m=z_toe,
            stack_angle_deg=math.degrees(math.atan2(heights[i], stack_run)),
        ))
        z_crest = z_toe

    # Full stepped profile: left crest -> down left wall -> floor -> right crest.
    right = [(half_floor, floor_z, "floor edge R")]
    z = floor_z
    for i in range(n - 1, -1, -1):
        z += heights[i]
        right.append((half_floor + toe_offset[i] + face_runs[i], z,
                      f"B{i + 1} crest"))
        if i > 0:
            # berm at toe elevation of bench above, ending at that toe
            right.append((half_floor + toe_offset[i - 1], z, f"B{i} toe"))
    left = [(-px, pz, label.replace(" R", " L")) for px, pz, label in reversed(right)]
    points = left + right

    # Excavation void area: polygon closed across the surface between crests.
    void = [(px, pz) for px, pz, _ in points]
    area = shoelace_area(void)

    warnings = list(p.warnings())
    if overall > OVERALL_SLOPE_WARN_DEG:
        warnings.append(
            f"Overall slope {overall:.1f} deg > {OVERALL_SLOPE_WARN_DEG:.0f} deg: "
            f"steep for a placer/alluvial pit — flatten with wider berms or a "
            f"flatter face angle unless a geotechnical study supports it.")

    design = BenchDesign(
        params=p, depth_m=depth, floor_elev_m=floor_z,
        crest_width_m=crest_width, wall_run_m=wall_run,
        overall_slope_deg=overall, inter_ramp_deg=inter_ramp,
        bench_run_m=face_runs[0], floor_width_m=p.pit_bottom_width_m,
        section_area_m2=area, points=points, crest_toe=rows,
        warnings=warnings)
    if p.strike_length_m:
        design.volume_m3 = area * p.strike_length_m
    design.dimensions = _dimensions(design)
    design.calculations = _calculations(design)
    return design


def _dimensions(d):
    """Dimensioned-section data a GUI can draw: kind, label, value, endpoints."""
    p, dims = d.params, []
    top_z, floor_z = p.surface_elev_m, d.floor_elev_m
    half_crest = d.crest_width_m / 2.0
    half_floor = d.floor_width_m / 2.0
    dims.append(dict(kind="horizontal", label="Crest width", value=d.crest_width_m,
                     unit="m", start=(-half_crest, top_z), end=(half_crest, top_z),
                     text=f"Crest width {d.crest_width_m:.2f} m"))
    dims.append(dict(kind="horizontal", label="Pit floor width",
                     value=d.floor_width_m, unit="m",
                     start=(-half_floor, floor_z), end=(half_floor, floor_z),
                     text=f"Floor width {d.floor_width_m:.2f} m"))
    dims.append(dict(kind="vertical", label="Pit depth", value=d.depth_m, unit="m",
                     start=(half_crest, floor_z), end=(half_crest, top_z),
                     text=f"Depth {d.depth_m:.2f} m"))
    for r in d.crest_toe:
        dims.append(dict(kind="vertical", label=f"{r['label']} height",
                         value=r["height_m"], unit="m",
                         start=r["toe"], end=(r["toe"][0], r["crest_elev_m"]),
                         text=f"{r['label']} h={r['height_m']:.2f} m"))
        dims.append(dict(kind="angle", label=f"{r['label']} face angle",
                         value=r["face_angle_deg"], unit="deg",
                         start=r["toe"], end=r["crest"],
                         text=f"{r['label']} face {r['face_angle_deg']:.0f} deg"))
        if r["berm_below_m"] or r["bench"] < len(d.crest_toe):
            nxt = d.crest_toe[r["bench"]] if r["bench"] < len(d.crest_toe) else None
            if nxt is not None:
                dims.append(dict(kind="horizontal",
                                 label=f"{r['label']} catch berm",
                                 value=r["berm_below_m"], unit="m",
                                 start=nxt["crest"], end=r["toe"],
                                 text=f"Berm {r['berm_below_m']:.2f} m"))
    dims.append(dict(kind="angle", label="Overall slope", value=d.overall_slope_deg,
                     unit="deg", start=(half_floor, floor_z),
                     end=(half_crest, top_z),
                     text=f"Overall slope {d.overall_slope_deg:.1f} deg"))
    dims.append(dict(kind="angle", label="Inter-ramp angle",
                     value=d.inter_ramp_deg, unit="deg",
                     start=(half_floor, floor_z), end=(half_crest, top_z),
                     text=f"Inter-ramp {d.inter_ramp_deg:.1f} deg"))
    return dims


def _calculations(d):
    """Structured formula / substitution / result steps for display."""
    p = d.params
    heights, angles, berms = p.heights(), p.face_angles(), p.berms()
    steps = []
    for r in d.crest_toe:
        steps.append(CalcStep(
            f"{r['label']} face run", "run = h / tan(face angle)",
            f"{r['height_m']:g} / tan({r['face_angle_deg']:g} deg)",
            r["face_run_m"], "m"))
    run_terms = " + ".join(
        [f"{r['face_run_m']:.3f}" for r in d.crest_toe] +
        [f"{b:g}" for b in berms[:-1]])
    steps.append(CalcStep(
        "Wall run (one side)", "sum(face runs) + sum(berms)", run_terms,
        d.wall_run_m, "m", "No berm below the bottom bench."))
    steps.append(CalcStep(
        "Pit depth", "depth = sum(bench heights)",
        " + ".join(f"{h:g}" for h in heights), d.depth_m, "m"))
    steps.append(CalcStep(
        "Floor elevation", "floor = surface - depth",
        f"{p.surface_elev_m:g} - {d.depth_m:g}", d.floor_elev_m, "m"))
    steps.append(CalcStep(
        "Crest width", "floor width + 2 x wall run",
        f"{d.floor_width_m:g} + 2 x {d.wall_run_m:.3f}", d.crest_width_m, "m",
        "Symmetric section: both walls identical."))
    steps.append(CalcStep(
        "Overall slope angle", "atan(depth / wall run)",
        f"atan({d.depth_m:g} / {d.wall_run_m:.3f})", d.overall_slope_deg, "deg",
        "Floor edge to surface crest."))
    steps.append(CalcStep(
        "Inter-ramp angle", "atan(depth / wall run) for the bench stack",
        f"atan({d.depth_m:g} / {d.wall_run_m:.3f})", d.inter_ramp_deg, "deg",
        "Equals overall slope here because no ramp is cut into this section."))
    steps.append(CalcStep(
        "Cross-section area", "shoelace over stepped void polygon",
        f"{len(d.points)} profile points closed across the surface",
        d.section_area_m2, "m2", "Exact for the stepped profile."))
    if d.volume_m3 is not None:
        steps.append(CalcStep(
            "Excavation volume (prismatic)", "area x strike length",
            f"{d.section_area_m2:.2f} x {p.strike_length_m:g}",
            d.volume_m3, "m3",
            "Assumes the section is constant along strike; use average-end-area "
            "when the two end sections differ."))
    return steps


# ---------------- volumes ----------------

def prismatic_volume(design, strike_length_m):
    """Volume assuming one constant section along strike: V = A x L."""
    if strike_length_m <= 0:
        raise ValueError(f"Strike length must be > 0 m (got {strike_length_m})")
    return design.section_area_m2 * strike_length_m


def average_end_area_volume(area1_m2, area2_m2, distance_m):
    """V = (A1 + A2)/2 x L — standard when end sections differ."""
    if area1_m2 < 0 or area2_m2 < 0:
        raise ValueError("Section areas cannot be negative")
    if distance_m <= 0:
        raise ValueError(f"Distance between sections must be > 0 m (got {distance_m})")
    return (area1_m2 + area2_m2) / 2.0 * distance_m


def prismoidal_volume(area1_m2, area_mid_m2, area2_m2, distance_m):
    """V = L/6 x (A1 + 4 Am + A2); more accurate if a mid-section is known."""
    if min(area1_m2, area_mid_m2, area2_m2) < 0:
        raise ValueError("Section areas cannot be negative")
    if distance_m <= 0:
        raise ValueError(f"Distance between sections must be > 0 m (got {distance_m})")
    return distance_m / 6.0 * (area1_m2 + 4 * area_mid_m2 + area2_m2)


def volume_between_sections(design_a, design_b, distance_m):
    """Average-end-area volume between two bench-design sections."""
    return average_end_area_volume(design_a.section_area_m2,
                                   design_b.section_area_m2, distance_m)


# ---------------- export ----------------

def export_csv(design, path):
    """Bench table CSV: one row per bench, B1 (top) first."""
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["bench", "height_m", "face_angle_deg", "face_run_m",
                    "berm_below_m", "crest_x_right_m", "crest_elev_m",
                    "toe_x_right_m", "toe_elev_m",
                    "crest_x_left_m", "toe_x_left_m", "stack_angle_deg"])
        for r in design.crest_toe:
            w.writerow([r["label"], f"{r['height_m']:.3f}",
                        f"{r['face_angle_deg']:.2f}", f"{r['face_run_m']:.3f}",
                        f"{r['berm_below_m']:.3f}", f"{r['crest'][0]:.3f}",
                        f"{r['crest_elev_m']:.3f}", f"{r['toe'][0]:.3f}",
                        f"{r['toe_elev_m']:.3f}", f"{r['crest_left'][0]:.3f}",
                        f"{r['toe_left'][0]:.3f}", f"{r['stack_angle_deg']:.2f}"])
        w.writerow([])
        w.writerow(["summary", "value", "unit"])
        for label, value in design.summary_rows():
            w.writerow([label, value, ""])
        w.writerow(["disclaimer", DISCLAIMER, ""])
    return path


def export_points_csv(design, path):
    """Section profile points CSV (left crest -> floor -> right crest)."""
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["point", "x_m", "z_elev_m", "label"])
        for i, (x, z, label) in enumerate(design.points, 1):
            w.writerow([i, f"{x:.3f}", f"{z:.3f}", label])
    return path


def _dxf_line(layer, p1, p2):
    return ["0", "LINE", "8", layer,
            "10", f"{p1[0]:.3f}", "20", f"{p1[1]:.3f}", "30", "0.0",
            "11", f"{p2[0]:.3f}", "21", f"{p2[1]:.3f}", "31", "0.0"]


def _dxf_polyline(layer, pts):
    lines = ["0", "POLYLINE", "8", layer, "66", "1", "70", "0",
             "10", "0.0", "20", "0.0", "30", "0.0"]
    for x, z in pts:
        lines += ["0", "VERTEX", "8", layer,
                  "10", f"{x:.3f}", "20", f"{z:.3f}", "30", "0.0"]
    lines += ["0", "SEQEND", "8", layer]
    return lines


def _dxf_text(layer, point, text, height=1.0):
    return ["0", "TEXT", "8", layer,
            "10", f"{point[0]:.3f}", "20", f"{point[1]:.3f}", "30", "0.0",
            "40", f"{height:.3f}", "1", str(text)]


def export_dxf(design, path):
    """Simple ASCII DXF (R12 style) of the dimensioned bench section.

    Coordinates: X = offset from pit centre (m), Y = elevation (m), Z = 0.
    Layers: PROFILE (stepped section), BENCH-CREST (crest strings + face
    lines), BENCH-TOE (toe strings), DIMENSIONS, LABELS.
    Minimal writer — integration may merge with a shared CAD module.
    """
    d = design
    out = ["0", "SECTION", "2", "HEADER", "9", "$ACADVER", "1", "AC1009",
           "0", "ENDSEC", "0", "SECTION", "2", "ENTITIES"]
    profile = [(x, z) for x, z, _ in d.points]
    out += _dxf_polyline("PROFILE", profile)
    for side in ("crest", "crest_left"):
        out += _dxf_polyline("BENCH-CREST", [r[side] for r in d.crest_toe])
    for side in ("toe", "toe_left"):
        out += _dxf_polyline("BENCH-TOE", [r[side] for r in d.crest_toe])
    for r in d.crest_toe:      # face lines, both walls
        out += _dxf_line("BENCH-CREST", r["toe"], r["crest"])
        out += _dxf_line("BENCH-CREST", r["toe_left"], r["crest_left"])
    text_h = max(0.5, d.depth_m * 0.03)
    for dim in d.dimensions:
        if dim["kind"] in ("horizontal", "vertical"):
            out += _dxf_line("DIMENSIONS", dim["start"], dim["end"])
            mid = ((dim["start"][0] + dim["end"][0]) / 2,
                   (dim["start"][1] + dim["end"][1]) / 2)
            out += _dxf_text("LABELS", mid, dim["text"], text_h)
    for r in d.crest_toe:
        out += _dxf_text("LABELS", r["crest"],
                         f"{r['label']} crest {r['crest_elev_m']:.1f} m", text_h)
        out += _dxf_text("LABELS", r["toe"],
                         f"{r['label']} toe {r['toe_elev_m']:.1f} m", text_h)
    out += _dxf_text("LABELS", (-d.crest_width_m / 2, d.floor_elev_m - text_h * 2),
                     "Geometric design only - not geotechnical verification",
                     text_h)
    out += ["0", "ENDSEC", "0", "EOF"]
    with open(path, "w", encoding="ascii") as fh:
        fh.write("\n".join(out) + "\n")
    return path


# ---------------- drawing ----------------

def draw_bench_section(ax, design, dark=False):
    """Draw the stepped cross-section with crest/toe markers, elevation and
    dimension labels on a matplotlib Axes. Returns the axes."""
    pts = design.points
    xs = [p[0] for p in pts]
    zs = [p[1] for p in pts]
    face = "#e8b34b" if dark else "#b7791f"
    berm = "#7fb069" if dark else "#4c956c"
    ground = "#9aa5b1" if dark else "#6c757d"
    span = max(xs) - min(xs)
    ext = span * 0.18
    ax.plot([min(xs) - ext, min(xs)], [zs[0], zs[0]], color=ground, lw=2)
    ax.plot([max(xs), max(xs) + ext], [zs[-1], zs[-1]], color=ground, lw=2)
    for (x1, z1, _), (x2, z2, _) in zip(pts, pts[1:]):
        colour = berm if abs(z2 - z1) < 1e-9 else face
        ax.plot([x1, x2], [z1, z2], color=colour, lw=2.2)
    ax.fill_between(xs, zs, min(zs) - design.depth_m * 0.06,
                    color=face, alpha=0.10, step=None)
    for row in design.crest_toe:
        cx, cz = row["crest"]
        tx, tz = row["toe"]
        ax.plot([cx], [cz], "o", ms=4, color="#d64545")
        ax.plot([tx], [tz], "s", ms=4, color="#2f6fb2")
        ax.annotate(f"{row['label']} crest {cz:.1f} m", (cx, cz),
                    textcoords="offset points", xytext=(6, 4), fontsize=7)
        if row["berm_below_m"]:
            ax.annotate(f"berm {row['berm_below_m']:.1f} m", (tx, tz),
                        textcoords="offset points", xytext=(6, -10), fontsize=7)
    top_z = max(zs)
    y_dim = top_z + design.depth_m * 0.10
    ax.annotate("", xy=(min(xs), y_dim), xytext=(max(xs), y_dim),
                arrowprops=dict(arrowstyle="<->", lw=1))
    ax.text(0, y_dim + design.depth_m * 0.02,
            f"Crest width {design.crest_width_m:.1f} m", ha="center", fontsize=8)
    x_dim = max(xs) + ext * 0.55
    ax.annotate("", xy=(x_dim, design.floor_elev_m), xytext=(x_dim, top_z),
                arrowprops=dict(arrowstyle="<->", lw=1))
    ax.text(x_dim + span * 0.015, (top_z + design.floor_elev_m) / 2,
            f"Depth {design.depth_m:.1f} m", va="center", fontsize=8, rotation=90)
    ax.set_xlabel("Offset from pit centre (m)")
    ax.set_ylabel("Elevation (m)")
    ax.set_title(f"Bench design cross-section — overall slope "
                 f"{design.overall_slope_deg:.1f}° (geometric design only)")
    ax.grid(True, alpha=0.3)
    ax.set_aspect("equal", adjustable="datalim")
    return ax
