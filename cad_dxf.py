"""CAD drawing model + DXF R12 (AC1009) import/export for MinePlan V8.1.

Pure standard library, no GUI imports.  This is the backend the GUI CAD
canvas sits on: layers, entities, selection, object editing, undo/redo,
snapping, measurement, and AutoCAD-compatible DXF read/write.

DXF dialect written
-------------------
ASCII DXF, ``$ACADVER`` = ``AC1009`` (R12), the most widely readable
dialect: AutoCAD, Surpac, Deswik, QGIS, LibreCAD all import it.  Entities
written: POINT, LINE, POLYLINE/VERTEX (3D, so Z survives; LWPOLYLINE does
not exist in R12), TEXT, CIRCLE, ARC.  A TABLES section carries the LAYER
table (colour, off = negative colour, frozen/locked = group-70 flag bits),
LTYPE and STYLE tables; the HEADER carries ``$EXTMIN``/``$EXTMAX`` and
``$LIMMIN``/``$LIMMAX``.

Units: R12 has no ``$INSUNITS`` (that arrived in later releases), so the
drawing units are written as a ``999`` comment in the HEADER
(``MinePlan units: m``), which this module's reader picks up again.  When
*reading* newer DXF files, ``$INSUNITS`` is honoured if present.

Honest scope: opening the output in real AutoCAD cannot be verified on
this Linux VM.  The evidence offered is strict R12 structure plus an
exact write -> read round-trip through the independent parser below.
Not supported: blocks/INSERT expansion, hatch, spline, dimension entities,
bulge (arc) segments in polylines (imported as straight segments with a
warning), paper space, OCS transforms (non-default extrusion warns and
coordinates are taken as world coordinates).
"""
import copy
import math
import re
from contextlib import contextmanager
from dataclasses import dataclass, field

VERSION = "8.1"
DXF_VERSION = "AC1009"          # AutoCAD R12

__all__ = [
    "VERSION", "DXF_VERSION", "STANDARD_LAYERS", "ACI_RGB", "aci_to_rgb",
    "DxfError", "DxfParseError", "DxfValidationError", "ValidationResult",
    "CadLayer", "CadEntity", "CadPoint", "CadLine", "CadPolyline",
    "CadText", "CadCircle", "CadArc", "CadDrawing", "SnapResult",
    "write_dxf", "dxf_string", "read_dxf", "parse_dxf",
    "snap_to_grid", "object_snap", "snap_point", "pick_entity",
    "entity_distance", "distance", "distance_2d", "polyline_length",
    "polygon_area", "polygon_area_abs", "polygon_perimeter",
    "polygon_centroid", "angle_between_deg", "line_angle_deg",
    "azimuth_deg", "entity_length", "entity_area",
]


# ------------------------------------------------------------------ errors
class DxfError(Exception):
    """Base class for DXF read/write failures."""


class DxfParseError(DxfError):
    """The file is not a readable ASCII DXF (message says why/where)."""


class DxfValidationError(DxfError):
    """The drawing cannot be exported (e.g. non-finite coordinates)."""

    def __init__(self, errors):
        self.errors = list(errors)
        super().__init__("DXF export validation failed: " + "; ".join(self.errors))


@dataclass
class ValidationResult:
    errors: list = field(default_factory=list)
    warnings: list = field(default_factory=list)

    @property
    def ok(self):
        return not self.errors


# ------------------------------------------------------------------ layers
# name -> (ACI colour, description).  ACI: 1 red 2 yellow 3 green 4 cyan
# 5 blue 6 magenta 7 white/black 30 orange 34 brownish 150 light blue.
STANDARD_LAYERS = {
    "SURVEY-POINTS": (2, "Survey / drillhole collar points"),
    "CONTOURS": (34, "Topographic contours"),
    "PIT-CREST": (1, "Pit crest / surface outline"),
    "PIT-TOE": (5, "Bench toes"),
    "BENCHES": (4, "Bench crests and berms"),
    "HAUL-ROAD": (6, "Haul roads and ramps"),
    "DRAINAGE": (150, "Drains, sumps and water management"),
    "DIMENSIONS": (7, "Dimension lines and leaders"),
    "LABELS": (7, "Text labels"),
    "TOPOGRAPHY": (3, "Topography points and breaklines"),
    "STRINGS": (30, "Digitised strings"),
}

ACI_RGB = {
    1: (255, 0, 0), 2: (255, 255, 0), 3: (0, 255, 0), 4: (0, 255, 255),
    5: (0, 0, 255), 6: (255, 0, 255), 7: (255, 255, 255),
    8: (128, 128, 128), 9: (192, 192, 192), 30: (255, 127, 0),
    34: (165, 82, 0), 150: (0, 191, 255),
    250: (51, 51, 51), 251: (80, 80, 80), 252: (105, 105, 105),
    253: (130, 130, 130), 254: (190, 190, 190), 255: (255, 255, 255),
}


def aci_to_rgb(colour):
    """Approximate RGB (0-255) for an AutoCAD Colour Index, for GUI use.

    Exact for the standard 1-9 palette and the greys; other indices use a
    hue-wheel approximation and are only meant for on-screen display.
    """
    c = abs(int(colour))
    if c in ACI_RGB:
        return ACI_RGB[c]
    if 10 <= c <= 249:                       # hue bands of 10 in the ACI wheel
        import colorsys
        hue = ((c - 10) // 10) / 24.0
        step = (c - 10) % 10
        sat = 1.0 if step < 5 else 0.65
        val = 1.0 - 0.12 * (step % 5)
        r, g, b = colorsys.hsv_to_rgb(hue, sat, val)
        return (round(r * 255), round(g * 255), round(b * 255))
    return (192, 192, 192)


_LAYER_BAD = set('<>/\\":;?*|=`,')
MAX_R12_LAYER_NAME = 31       # R12 symbol names are limited to 31 chars


def validate_layer_name(name):
    """Return the cleaned layer name or raise ValueError."""
    if name is None:
        raise ValueError("Layer name is required")
    name = str(name).strip()
    if not name:
        raise ValueError("Layer name must not be empty")
    bad = sorted(set(name) & _LAYER_BAD)
    if bad:
        raise ValueError(
            f"Layer name {name!r} contains characters AutoCAD forbids: "
            + " ".join(bad))
    return name


@dataclass
class CadLayer:
    name: str
    color: int = 7                  # ACI 1-255
    visible: bool = True            # off  -> negative colour in DXF
    frozen: bool = False            # DXF layer flag bit 1 (group 70)
    locked: bool = False            # DXF layer flag bit 4 (group 70)
    linetype: str = "CONTINUOUS"
    description: str = ""

    @property
    def colour(self):               # British-spelling alias for the GUI
        return self.color

    @property
    def dxf_flags(self):
        return (1 if self.frozen else 0) | (4 if self.locked else 0)

    @property
    def rgb(self):
        return aci_to_rgb(self.color)


# ---------------------------------------------------------------- entities
def _p3(p):
    """Normalise a 2- or 3-sequence to an (x, y, z) float tuple."""
    p = tuple(p)
    if len(p) == 2:
        return (float(p[0]), float(p[1]), 0.0)
    if len(p) >= 3:
        return (float(p[0]), float(p[1]), float(p[2]))
    raise ValueError(f"Point needs 2 or 3 coordinates, got {p!r}")


class CadEntity:
    """Mixin: common behaviour.  Concrete entities are dataclasses whose
    first fields are their geometry, then layer/color/linetype/id."""

    kind = "ENTITY"
    id = 0
    layer = "0"
    color = None                    # None = BYLAYER
    linetype = None                 # None = BYLAYER

    def editable_points(self):
        raise NotImplementedError

    def set_point(self, index, point):
        raise NotImplementedError

    def translate(self, dx, dy, dz=0.0):
        for i, (x, y, z) in enumerate(self.editable_points()):
            self.set_point(i, (x + dx, y + dy, z + dz))
        return self

    def bounds(self):
        """(minx, miny, minz, maxx, maxy, maxz) or None if no points."""
        pts = self.editable_points()
        if not pts:
            return None
        xs = [p[0] for p in pts]; ys = [p[1] for p in pts]; zs = [p[2] for p in pts]
        return (min(xs), min(ys), min(zs), max(xs), max(ys), max(zs))

    def all_coordinates(self):
        return list(self.editable_points())


@dataclass
class CadPoint(CadEntity):
    position: tuple = (0.0, 0.0, 0.0)
    layer: str = "SURVEY-POINTS"
    color: int = None
    linetype: str = None
    id: int = 0
    kind = "POINT"

    def __post_init__(self):
        self.position = _p3(self.position)

    def editable_points(self):
        return [self.position]

    def set_point(self, index, point):
        if index != 0:
            raise IndexError(f"POINT has one editable point, not index {index}")
        self.position = _p3(point)


@dataclass
class CadLine(CadEntity):
    start: tuple = (0.0, 0.0, 0.0)
    end: tuple = (1.0, 0.0, 0.0)
    layer: str = "STRINGS"
    color: int = None
    linetype: str = None
    id: int = 0
    kind = "LINE"

    def __post_init__(self):
        self.start = _p3(self.start)
        self.end = _p3(self.end)

    def editable_points(self):
        return [self.start, self.end]

    def set_point(self, index, point):
        if index == 0:
            self.start = _p3(point)
        elif index == 1:
            self.end = _p3(point)
        else:
            raise IndexError(f"LINE editable points are 0 and 1, not {index}")

    @property
    def length(self):
        return distance(self.start, self.end)


@dataclass
class CadPolyline(CadEntity):
    points: list = field(default_factory=list)   # [(x, y, z), ...]
    closed: bool = False
    layer: str = "STRINGS"
    color: int = None
    linetype: str = None
    id: int = 0
    kind = "POLYLINE"

    def __post_init__(self):
        self.points = [_p3(p) for p in self.points]
        self.closed = bool(self.closed)

    def editable_points(self):
        return list(self.points)

    def set_point(self, index, point):
        self.points[index] = _p3(point)          # IndexError if out of range

    def segments(self):
        pts = self.points
        segs = list(zip(pts, pts[1:]))
        if self.closed and len(pts) > 2:
            segs.append((pts[-1], pts[0]))
        return segs

    @property
    def length(self):
        return polyline_length(self.points, closed=self.closed)

    @property
    def area(self):
        """Absolute plan area (0 for open polylines)."""
        if not self.closed:
            return 0.0
        return polygon_area_abs(self.points)


@dataclass
class CadText(CadEntity):
    position: tuple = (0.0, 0.0, 0.0)
    text: str = ""
    height: float = 2.5
    rotation: float = 0.0           # degrees, counter-clockwise
    layer: str = "LABELS"
    color: int = None
    linetype: str = None
    id: int = 0
    kind = "TEXT"

    def __post_init__(self):
        self.position = _p3(self.position)
        self.text = "" if self.text is None else str(self.text)
        self.height = float(self.height)
        self.rotation = float(self.rotation)

    def editable_points(self):
        return [self.position]

    def set_point(self, index, point):
        if index != 0:
            raise IndexError(f"TEXT has one editable point, not index {index}")
        self.position = _p3(point)

    def bounds(self):
        # Approximate: width ~0.6*height per character, rotation applied.
        x, y, z = self.position
        w = 0.6 * abs(self.height) * max(len(self.text), 1)
        h = abs(self.height)
        a = math.radians(self.rotation)
        corners = [(x + dx * math.cos(a) - dy * math.sin(a),
                    y + dx * math.sin(a) + dy * math.cos(a))
                   for dx, dy in ((0, 0), (w, 0), (w, h), (0, h))]
        xs = [c[0] for c in corners]; ys = [c[1] for c in corners]
        return (min(xs), min(ys), z, max(xs), max(ys), z)


@dataclass
class CadCircle(CadEntity):
    center: tuple = (0.0, 0.0, 0.0)
    radius: float = 1.0
    layer: str = "STRINGS"
    color: int = None
    linetype: str = None
    id: int = 0
    kind = "CIRCLE"

    def __post_init__(self):
        self.center = _p3(self.center)
        self.radius = float(self.radius)

    def editable_points(self):
        return [self.center]

    def set_point(self, index, point):
        if index != 0:
            raise IndexError(f"CIRCLE editable point is its centre (0), not {index}")
        self.center = _p3(point)

    def bounds(self):
        x, y, z = self.center
        r = abs(self.radius)
        return (x - r, y - r, z, x + r, y + r, z)


@dataclass
class CadArc(CadEntity):
    center: tuple = (0.0, 0.0, 0.0)
    radius: float = 1.0
    start_angle: float = 0.0        # degrees, counter-clockwise from +X
    end_angle: float = 90.0
    layer: str = "STRINGS"
    color: int = None
    linetype: str = None
    id: int = 0
    kind = "ARC"

    def __post_init__(self):
        self.center = _p3(self.center)
        self.radius = float(self.radius)
        self.start_angle = float(self.start_angle)
        self.end_angle = float(self.end_angle)

    def editable_points(self):
        return [self.center]

    def set_point(self, index, point):
        if index != 0:
            raise IndexError(f"ARC editable point is its centre (0), not {index}")
        self.center = _p3(point)

    def endpoint(self, angle_deg):
        a = math.radians(angle_deg)
        x, y, z = self.center
        return (x + self.radius * math.cos(a), y + self.radius * math.sin(a), z)

    def start_point(self):
        return self.endpoint(self.start_angle)

    def end_point(self):
        return self.endpoint(self.end_angle)

    def sweep_deg(self):
        s = (self.end_angle - self.start_angle) % 360.0
        return s if s else 360.0

    def bounds(self):
        pts = [self.start_point(), self.end_point()]
        for cardinal in (0.0, 90.0, 180.0, 270.0):
            if (cardinal - self.start_angle) % 360.0 <= self.sweep_deg():
                pts.append(self.endpoint(cardinal))
        xs = [p[0] for p in pts]; ys = [p[1] for p in pts]
        z = self.center[2]
        return (min(xs), min(ys), z, max(xs), max(ys), z)


ENTITY_TYPES = {c.kind: c for c in
                (CadPoint, CadLine, CadPolyline, CadText, CadCircle, CadArc)}


# ------------------------------------------------------------- measurement
def distance(a, b):
    """3D distance between two points (2-tuples are treated as z=0)."""
    a, b = _p3(a), _p3(b)
    return math.dist(a, b)


def distance_2d(a, b):
    return math.hypot(float(b[0]) - float(a[0]), float(b[1]) - float(a[1]))


def polyline_length(points, closed=False):
    """3D length along the points (closing segment included if closed)."""
    pts = [_p3(p) for p in points]
    if closed and len(pts) > 2:
        pts = pts + pts[:1]
    return sum(math.dist(a, b) for a, b in zip(pts, pts[1:]))


def polygon_area(points):
    """Signed plan (XY) area by shoelace: positive = counter-clockwise."""
    pts = [(float(p[0]), float(p[1])) for p in points]
    if len(pts) < 3:
        return 0.0
    return sum(x1 * y2 - x2 * y1
               for (x1, y1), (x2, y2) in zip(pts, pts[1:] + pts[:1])) / 2.0


def polygon_area_abs(points):
    return abs(polygon_area(points))


def polygon_perimeter(points):
    return polyline_length(points, closed=True)


def polygon_centroid(points):
    """Plan centroid (x, y); falls back to the vertex average if degenerate."""
    pts = [(float(p[0]), float(p[1])) for p in points]
    if not pts:
        raise ValueError("Centroid needs at least one point")
    a = polygon_area(pts)
    if abs(a) < 1e-12:
        return (sum(p[0] for p in pts) / len(pts),
                sum(p[1] for p in pts) / len(pts))
    cx = cy = 0.0
    for (x1, y1), (x2, y2) in zip(pts, pts[1:] + pts[:1]):
        cross = x1 * y2 - x2 * y1
        cx += (x1 + x2) * cross
        cy += (y1 + y2) * cross
    return (cx / (6 * a), cy / (6 * a))


def angle_between_deg(a, vertex, c):
    """Smaller angle (0-180 degrees) at *vertex* between points a and c."""
    a, v, c = _p3(a), _p3(vertex), _p3(c)
    va = tuple(a[i] - v[i] for i in range(3))
    vc = tuple(c[i] - v[i] for i in range(3))
    na, nc = math.sqrt(sum(t * t for t in va)), math.sqrt(sum(t * t for t in vc))
    if na == 0 or nc == 0:
        raise ValueError("Angle is undefined when a point equals the vertex")
    cosang = max(-1.0, min(1.0, sum(va[i] * vc[i] for i in range(3)) / (na * nc)))
    return math.degrees(math.acos(cosang))


def line_angle_deg(a, b):
    """Plan angle of a->b in degrees CCW from +X, in (-180, 180]."""
    return math.degrees(math.atan2(float(b[1]) - float(a[1]),
                                   float(b[0]) - float(a[0])))


def azimuth_deg(a, b):
    """Mining/survey azimuth of a->b: degrees clockwise from north (+Y),
    in [0, 360)."""
    return (90.0 - line_angle_deg(a, b)) % 360.0


def entity_length(entity):
    if isinstance(entity, CadLine):
        return entity.length
    if isinstance(entity, CadPolyline):
        return entity.length
    if isinstance(entity, CadCircle):
        return 2 * math.pi * abs(entity.radius)
    if isinstance(entity, CadArc):
        return math.radians(entity.sweep_deg()) * abs(entity.radius)
    return 0.0


def entity_area(entity):
    if isinstance(entity, CadPolyline):
        return entity.area
    if isinstance(entity, CadCircle):
        return math.pi * entity.radius ** 2
    return 0.0


# ----------------------------------------------------------------- drawing
_UNIT_ALIASES = {
    "m": "m", "metre": "m", "metres": "m", "meter": "m", "meters": "m",
    "mm": "mm", "millimetre": "mm", "millimetres": "mm",
    "millimeter": "mm", "millimeters": "mm",
    "cm": "cm", "centimetre": "cm", "centimetres": "cm",
    "ft": "ft", "foot": "ft", "feet": "ft",
    "in": "in", "inch": "in", "inches": "in",
    "km": "km", "unitless": "unitless", "": "unitless",
}
KNOWN_UNITS = {"m", "mm", "cm", "km", "ft", "in", "unitless"}


def _normalise_units(units):
    u = str(units).strip().lower()
    return _UNIT_ALIASES.get(u, u)


class CadDrawing:
    """A CAD drawing: layers + entities + selection + undo/redo history.

    Every document-changing method (add/delete/edit entity, layer changes)
    records one undo step; wrap several calls in ``with drawing.transaction():``
    to make them a single undo step.  Selection changes are not undoable
    (matching AutoCAD).  Coordinates are in ``units`` (default metres).
    """

    def __init__(self, units="m", standard_layers=True, name="",
                 history_limit=100):
        self.name = str(name)
        self._units = _normalise_units(units)
        self.layers = {}            # name -> CadLayer, insertion ordered
        self.entities = []          # [CadEntity]
        self.selection = set()      # entity ids
        self.import_warnings = []   # filled by the DXF reader
        self.skipped_entities = {}  # entity type -> count, from DXF reader
        self.history_limit = max(int(history_limit), 1)
        self._next_id = 1
        self._undo = []             # [(label, snapshot)]
        self._redo = []
        self._txn_depth = 0
        self._txn_snapshot = None   # pre-transaction state
        self._txn_label = None
        self._txn_pushed = False
        self.layers["0"] = CadLayer("0", 7, description="Default layer")
        if standard_layers:
            for lname, (colour, desc) in STANDARD_LAYERS.items():
                self.layers[lname] = CadLayer(lname, colour, description=desc)

    # -- basic properties -------------------------------------------------
    @property
    def units(self):
        return self._units

    @units.setter
    def units(self, value):
        self._units = _normalise_units(value)

    def __len__(self):
        return len(self.entities)

    def __iter__(self):
        return iter(self.entities)

    def layer_names(self):
        return list(self.layers)

    def get_layer(self, name):
        try:
            return self.layers[name]
        except KeyError:
            raise KeyError(f"No layer named {name!r}") from None

    def ensure_layer(self, name, color=None):
        """Return the layer, creating it (standard colour if known) if absent.
        Does not record its own undo step; callers record before calling."""
        name = validate_layer_name(name)
        layer = self.layers.get(name)
        if layer is None:
            if color is None:
                color = STANDARD_LAYERS.get(name, (7, ""))[0]
            layer = CadLayer(name, int(color),
                             description=STANDARD_LAYERS.get(name, (7, ""))[1])
            self.layers[name] = layer
        return layer

    # -- undo/redo ---------------------------------------------------------
    def _snapshot(self):
        return (copy.deepcopy(self.layers), copy.deepcopy(self.entities),
                self._next_id, self._units, set(self.selection), self.name)

    def _restore(self, snap):
        layers, entities, next_id, units, selection, name = snap
        self.layers = copy.deepcopy(layers)
        self.entities = copy.deepcopy(entities)
        self._next_id = next_id
        self._units = units
        self.selection = set(selection)
        self.name = name

    def _record(self, label):
        """Push the pre-change state.  Call after validation, before mutating."""
        if self._txn_depth > 0:
            if not self._txn_pushed:
                self._undo.append((self._txn_label or label, self._txn_snapshot))
                self._txn_pushed = True
                self._trim_history()
            return
        self._undo.append((label, self._snapshot()))
        self._redo.clear()
        self._trim_history()

    def _trim_history(self):
        if len(self._undo) > self.history_limit:
            del self._undo[:len(self._undo) - self.history_limit]

    @contextmanager
    def transaction(self, label="Edit"):
        """Group mutations into one undo step; rolls back on exception."""
        outermost = self._txn_depth == 0
        if outermost:
            self._txn_snapshot = self._snapshot()
            self._txn_label = label
            self._txn_pushed = False
            self._redo.clear()
        self._txn_depth += 1
        try:
            yield self
        except BaseException:
            self._txn_depth -= 1
            if outermost:
                if self._txn_pushed and self._undo:
                    self._undo.pop()       # drop the step _record pushed
                self._restore(self._txn_snapshot)
                self._txn_snapshot = self._txn_label = None
                self._txn_pushed = False
            raise
        self._txn_depth -= 1
        if outermost:
            self._txn_snapshot = self._txn_label = None
            self._txn_pushed = False

    @property
    def can_undo(self):
        return bool(self._undo)

    @property
    def can_redo(self):
        return bool(self._redo)

    @property
    def undo_label(self):
        return self._undo[-1][0] if self._undo else None

    @property
    def redo_label(self):
        return self._redo[-1][0] if self._redo else None

    def undo(self):
        if not self._undo:
            return False
        label, snap = self._undo.pop()
        self._redo.append((label, self._snapshot()))
        self._restore(snap)
        return True

    def redo(self):
        if not self._redo:
            return False
        label, snap = self._redo.pop()
        self._undo.append((label, self._snapshot()))
        self._restore(snap)
        return True

    def clear_history(self):
        self._undo.clear()
        self._redo.clear()

    # -- layer management ---------------------------------------------------
    def add_layer(self, name, color=7, visible=True, frozen=False,
                  locked=False, linetype="CONTINUOUS", description="",
                  overwrite=False):
        name = validate_layer_name(name)
        if name in self.layers and not overwrite:
            raise ValueError(f"Layer {name!r} already exists")
        if not 1 <= int(color) <= 255:
            raise ValueError(f"Layer colour must be ACI 1-255, got {color}")
        self._record(f"Add layer {name}")
        layer = CadLayer(name, int(color), bool(visible), bool(frozen),
                         bool(locked), str(linetype).upper(), str(description))
        self.layers[name] = layer
        return layer

    def set_visibility(self, name, visible):
        layer = self.get_layer(name)
        self._record(f"{'Show' if visible else 'Hide'} layer {name}")
        layer.visible = bool(visible)
        return layer

    def set_frozen(self, name, frozen):
        layer = self.get_layer(name)
        self._record(f"{'Freeze' if frozen else 'Thaw'} layer {name}")
        layer.frozen = bool(frozen)
        return layer

    def set_locked(self, name, locked):
        layer = self.get_layer(name)
        self._record(f"{'Lock' if locked else 'Unlock'} layer {name}")
        layer.locked = bool(locked)
        return layer

    def set_layer_color(self, name, color):
        layer = self.get_layer(name)
        if not 1 <= int(color) <= 255:
            raise ValueError(f"Layer colour must be ACI 1-255, got {color}")
        self._record(f"Colour layer {name}")
        layer.color = int(color)
        return layer

    def rename_layer(self, old, new):
        layer = self.get_layer(old)
        new = validate_layer_name(new)
        if old == "0":
            raise ValueError("Layer '0' cannot be renamed (AutoCAD rule)")
        if new != old and new in self.layers:
            raise ValueError(f"Layer {new!r} already exists")
        self._record(f"Rename layer {old} to {new}")
        # Rebuild dict to keep the layer in its original position.
        self.layers = {(new if k == old else k): v
                       for k, v in self.layers.items()}
        layer.name = new
        for e in self.entities:
            if e.layer == old:
                e.layer = new
        return layer

    def remove_layer(self, name, delete_entities=False):
        self.get_layer(name)
        if name == "0":
            raise ValueError("Layer '0' cannot be removed (AutoCAD rule)")
        on_layer = [e for e in self.entities if e.layer == name]
        if on_layer and not delete_entities:
            raise ValueError(
                f"Layer {name!r} has {len(on_layer)} entities; pass "
                "delete_entities=True to remove them with the layer")
        self._record(f"Remove layer {name}")
        if on_layer:
            ids = {e.id for e in on_layer}
            self.entities = [e for e in self.entities if e.id not in ids]
            self.selection -= ids
        del self.layers[name]

    def entities_by_layer(self, name):
        return [e for e in self.entities if e.layer == name]

    def is_layer_drawable(self, name):
        layer = self.layers.get(name)
        return bool(layer and layer.visible and not layer.frozen)

    def visible_entities(self):
        return [e for e in self.entities if self.is_layer_drawable(e.layer)]

    # -- entities ------------------------------------------------------------
    def get_entity(self, entity_id):
        for e in self.entities:
            if e.id == entity_id:
                return e
        raise KeyError(f"No entity with id {entity_id}")

    def add_entity(self, entity):
        if not isinstance(entity, CadEntity):
            raise TypeError(f"Expected a CadEntity, got {type(entity).__name__}")
        layer_name = validate_layer_name(entity.layer or "0")
        self._record(f"Add {entity.kind}")
        self.ensure_layer(layer_name)
        entity.layer = layer_name
        if not entity.id or any(e.id == entity.id for e in self.entities):
            entity.id = self._next_id
        self._next_id = max(self._next_id, entity.id + 1)
        self.entities.append(entity)
        return entity

    def _add_entity_no_record(self, entity):
        """Reader path: no undo step, ids assigned in file order.
        Imported layer names are preserved even if not AutoCAD-legal
        (validate() flags them before any re-export)."""
        name = (entity.layer or "0").strip() or "0"
        entity.layer = name
        if name not in self.layers:
            self.layers[name] = CadLayer(
                name, STANDARD_LAYERS.get(name, (7, ""))[0],
                description=STANDARD_LAYERS.get(name, (7, ""))[1])
        entity.id = self._next_id
        self._next_id += 1
        self.entities.append(entity)
        return entity

    def add_point(self, position, layer="SURVEY-POINTS", color=None):
        return self.add_entity(CadPoint(position, layer=layer, color=color))

    def add_line(self, start, end, layer="STRINGS", color=None):
        return self.add_entity(CadLine(start, end, layer=layer, color=color))

    def add_polyline(self, points, closed=False, layer="STRINGS", color=None):
        pts = list(points)
        if len(pts) < 2:
            raise ValueError("A polyline needs at least 2 points")
        return self.add_entity(CadPolyline(pts, closed=closed, layer=layer,
                                           color=color))

    def add_string(self, points, closed=False, layer="STRINGS", color=None):
        """Digitising-friendly alias: a string is a (3D) polyline."""
        return self.add_polyline(points, closed=closed, layer=layer, color=color)

    def add_text(self, position, text, height=2.5, rotation=0.0,
                 layer="LABELS", color=None):
        return self.add_entity(CadText(position, text, height=height,
                                       rotation=rotation, layer=layer,
                                       color=color))

    def add_circle(self, center, radius, layer="STRINGS", color=None):
        if not float(radius) > 0:
            raise ValueError(f"Circle radius must be positive, got {radius}")
        return self.add_entity(CadCircle(center, radius, layer=layer,
                                         color=color))

    def add_arc(self, center, radius, start_angle, end_angle,
                layer="STRINGS", color=None):
        if not float(radius) > 0:
            raise ValueError(f"Arc radius must be positive, got {radius}")
        return self.add_entity(CadArc(center, radius, start_angle, end_angle,
                                      layer=layer, color=color))

    def delete_entity(self, entity_id):
        entity = self.get_entity(entity_id)
        self._record(f"Delete {entity.kind}")
        self.entities = [e for e in self.entities if e.id != entity_id]
        self.selection.discard(entity_id)
        return entity

    def delete_entities(self, entity_ids):
        ids = list(dict.fromkeys(entity_ids))
        for i in ids:
            self.get_entity(i)                  # validate all first
        if not ids:
            return []
        self._record(f"Delete {len(ids)} entities")
        removed = [e for e in self.entities if e.id in set(ids)]
        self.entities = [e for e in self.entities if e.id not in set(ids)]
        self.selection -= set(ids)
        return removed

    def delete_selected(self):
        return self.delete_entities(sorted(self.selection))

    def clear_entities(self):
        if not self.entities:
            return
        self._record("Clear entities")
        self.entities = []
        self.selection.clear()

    # -- object editing -------------------------------------------------------
    def move_entity(self, entity_id, dx, dy, dz=0.0):
        entity = self.get_entity(entity_id)
        self._record(f"Move {entity.kind}")
        entity.translate(float(dx), float(dy), float(dz))
        return entity

    def move_entities(self, entity_ids, dx, dy, dz=0.0):
        ids = list(dict.fromkeys(entity_ids))
        entities = [self.get_entity(i) for i in ids]
        if not entities:
            return []
        self._record(f"Move {len(entities)} entities")
        for e in entities:
            e.translate(float(dx), float(dy), float(dz))
        return entities

    def move_selected(self, dx, dy, dz=0.0):
        return self.move_entities(sorted(self.selection), dx, dy, dz)

    def edit_entity_point(self, entity_id, point_index, new_point):
        """Move one grip/vertex of an entity (object-editing backend)."""
        entity = self.get_entity(entity_id)
        pts = entity.editable_points()
        if not -len(pts) <= point_index < len(pts):
            raise IndexError(
                f"{entity.kind} id={entity_id} has {len(pts)} editable "
                f"points; index {point_index} is out of range")
        new_point = _p3(new_point)
        self._record(f"Edit {entity.kind} point")
        entity.set_point(point_index, new_point)
        return entity

    def insert_polyline_point(self, entity_id, index, point):
        entity = self.get_entity(entity_id)
        if not isinstance(entity, CadPolyline):
            raise TypeError(f"Entity {entity_id} is a {entity.kind}, not POLYLINE")
        if not 0 <= index <= len(entity.points):
            raise IndexError(f"Insert index {index} out of range")
        point = _p3(point)
        self._record("Insert polyline point")
        entity.points.insert(index, point)
        return entity

    def delete_polyline_point(self, entity_id, index):
        entity = self.get_entity(entity_id)
        if not isinstance(entity, CadPolyline):
            raise TypeError(f"Entity {entity_id} is a {entity.kind}, not POLYLINE")
        if len(entity.points) <= 2:
            raise ValueError("A polyline must keep at least 2 points")
        entity.points[index]                    # IndexError if bad
        self._record("Delete polyline point")
        del entity.points[index]
        return entity

    def set_entity_layer(self, entity_id, layer):
        entity = self.get_entity(entity_id)
        layer = validate_layer_name(layer)
        self._record("Change entity layer")
        self.ensure_layer(layer)
        entity.layer = layer
        return entity

    def set_entity_color(self, entity_id, color):
        entity = self.get_entity(entity_id)
        if color is not None and not 1 <= int(color) <= 255:
            raise ValueError(f"Entity colour must be ACI 1-255 or None, got {color}")
        self._record("Change entity colour")
        entity.color = None if color is None else int(color)
        return entity

    # -- selection --------------------------------------------------------------
    def select(self, entity_ids, additive=False):
        ids = list(entity_ids)
        for i in ids:
            self.get_entity(i)
        if not additive:
            self.selection = set(ids)
        else:
            self.selection |= set(ids)
        return self.selected_entities()

    def select_by_id(self, entity_id, additive=False):
        return self.select([entity_id], additive=additive)

    def deselect(self, entity_ids):
        self.selection -= set(entity_ids)

    def clear_selection(self):
        self.selection.clear()

    def selected_entities(self):
        return [e for e in self.entities if e.id in self.selection]

    def select_by_layer(self, name, additive=False):
        return self.select([e.id for e in self.entities_by_layer(name)],
                           additive=additive)

    def select_by_box(self, min_x, min_y, max_x, max_y, mode="intersect",
                      only_visible=False, additive=False):
        """Box selection.  mode='intersect' (crossing) or 'contain' (window)."""
        if mode not in ("intersect", "contain"):
            raise ValueError("mode must be 'intersect' or 'contain'")
        x0, x1 = sorted((float(min_x), float(max_x)))
        y0, y1 = sorted((float(min_y), float(max_y)))
        pool = self.visible_entities() if only_visible else self.entities
        picked = []
        for e in pool:
            b = e.bounds()
            if b is None:
                continue
            if mode == "intersect":
                hit = not (b[3] < x0 or b[0] > x1 or b[4] < y0 or b[1] > y1)
            else:
                hit = b[0] >= x0 and b[3] <= x1 and b[1] >= y0 and b[4] <= y1
            if hit:
                picked.append(e.id)
        return self.select(picked, additive=additive)

    # -- extents / validation / summary -----------------------------------------
    def bounds(self, only_visible=False):
        pool = self.visible_entities() if only_visible else self.entities
        boxes = [e.bounds() for e in pool]
        boxes = [b for b in boxes if b is not None]
        if not boxes:
            return None
        return (min(b[0] for b in boxes), min(b[1] for b in boxes),
                min(b[2] for b in boxes), max(b[3] for b in boxes),
                max(b[4] for b in boxes), max(b[5] for b in boxes))

    @property
    def extents(self):
        return self.bounds()

    def validate(self):
        """Export pre-check: errors block writing, warnings do not."""
        result = ValidationResult()
        if not self.entities:
            result.warnings.append("Drawing has no entities (empty DXF)")
        if self._units not in KNOWN_UNITS:
            result.warnings.append(
                f"Unrecognised units {self._units!r}; written as a comment only")
        for layer in self.layers.values():
            bad = sorted(set(layer.name) & _LAYER_BAD)
            if bad or not layer.name.strip():
                result.errors.append(
                    f"Layer name {layer.name!r} is not AutoCAD-legal "
                    f"(forbidden characters: {' '.join(bad) or 'empty name'})")
            if len(layer.name) > MAX_R12_LAYER_NAME:
                result.warnings.append(
                    f"Layer name {layer.name!r} is {len(layer.name)} chars; "
                    f"R12 AutoCAD truncates names over {MAX_R12_LAYER_NAME}")
            if not 1 <= int(layer.color) <= 255:
                result.errors.append(
                    f"Layer {layer.name!r} colour {layer.color} is not ACI 1-255")
        for e in self.entities:
            where = f"{e.kind} id={e.id} layer={e.layer!r}"
            if e.layer not in self.layers:
                result.errors.append(f"{where}: layer does not exist")
            if e.color is not None and not 1 <= int(e.color) <= 255:
                result.errors.append(f"{where}: colour {e.color} is not ACI 1-255")
            for p in e.all_coordinates():
                if not all(math.isfinite(c) for c in p):
                    result.errors.append(f"{where}: non-finite coordinate {p}")
                    break
            if isinstance(e, CadPolyline) and len(e.points) < 2:
                result.errors.append(f"{where}: polyline has fewer than 2 points")
            if isinstance(e, (CadCircle, CadArc)):
                if not math.isfinite(e.radius) or e.radius <= 0:
                    result.errors.append(f"{where}: radius must be positive")
            if isinstance(e, CadArc) and not (
                    math.isfinite(e.start_angle) and math.isfinite(e.end_angle)):
                result.errors.append(f"{where}: non-finite arc angle")
            if isinstance(e, CadText):
                if not e.text.strip():
                    result.warnings.append(f"{where}: empty text")
                if not math.isfinite(e.height) or e.height <= 0:
                    result.errors.append(f"{where}: text height must be positive")
                if not math.isfinite(e.rotation):
                    result.errors.append(f"{where}: non-finite text rotation")
        return result

    def summary(self):
        by_type, by_layer = {}, {}
        for e in self.entities:
            by_type[e.kind] = by_type.get(e.kind, 0) + 1
            by_layer[e.layer] = by_layer.get(e.layer, 0) + 1
        return {"name": self.name, "units": self._units,
                "layers": len(self.layers), "entities": len(self.entities),
                "by_type": by_type, "by_layer": by_layer,
                "bounds": self.bounds(), "selected": len(self.selection)}

    # -- DXF convenience ----------------------------------------------------------
    def to_dxf_string(self):
        return dxf_string(self)

    def save_dxf(self, path):
        """Write DXF; returns the list of validation warnings."""
        return write_dxf(self, path)

    @classmethod
    def load_dxf(cls, path):
        return read_dxf(path)

    @classmethod
    def from_dxf_string(cls, text):
        return parse_dxf(text)


# --------------------------------------------------------------- DXF writer
def _fmt(value):
    """Shortest representation that parses back to the exact same double."""
    v = float(value)
    if v == 0:
        return "0.0"
    return repr(v)


_LINETYPES = [
    # name, description, pattern (dash lengths; negative = gap)
    ("CONTINUOUS", "Solid line", []),
    ("DASHED", "Dashed __ __ __", [0.5, -0.25]),
    ("CENTER", "Center ____ _ ____", [1.25, -0.25, 0.25, -0.25]),
    ("HIDDEN", "Hidden __ __ __", [0.25, -0.125]),
]


def dxf_string(drawing):
    """Serialise to ASCII DXF R12 text.  Raises DxfValidationError if the
    drawing has export-blocking errors (see CadDrawing.validate)."""
    result = drawing.validate()
    if result.errors:
        raise DxfValidationError(result.errors)
    out = []

    def pair(code, value):
        out.append(str(code))
        out.append(str(value))

    def point(code_x, p):
        pair(code_x, _fmt(p[0])); pair(code_x + 10, _fmt(p[1]))
        pair(code_x + 20, _fmt(p[2]))

    # HEADER -------------------------------------------------------------
    pair(0, "SECTION"); pair(2, "HEADER")
    pair(999, f"MinePlan V{VERSION} CAD export")
    # R12 has no $INSUNITS; a 999 comment is the R12-legal units note and
    # this module's reader understands it.
    pair(999, f"MinePlan units: {drawing.units}")
    pair(9, "$ACADVER"); pair(1, DXF_VERSION)
    bounds = drawing.bounds()
    if bounds is not None:
        pair(9, "$EXTMIN"); point(10, bounds[0:3])
        pair(9, "$EXTMAX"); point(10, bounds[3:6])
        pair(9, "$LIMMIN"); pair(10, _fmt(bounds[0])); pair(20, _fmt(bounds[1]))
        pair(9, "$LIMMAX"); pair(10, _fmt(bounds[3])); pair(20, _fmt(bounds[4]))
    pair(9, "$LTSCALE"); pair(40, "1.0")
    pair(9, "$PDMODE"); pair(70, 2)          # survey points drawn as '+'
    pair(9, "$TEXTSIZE"); pair(40, "2.5")
    pair(0, "ENDSEC")

    # TABLES ---------------------------------------------------------------
    pair(0, "SECTION"); pair(2, "TABLES")
    pair(0, "TABLE"); pair(2, "LTYPE"); pair(70, len(_LINETYPES))
    for name, desc, pattern in _LINETYPES:
        pair(0, "LTYPE"); pair(2, name); pair(70, 0); pair(3, desc)
        pair(72, 65); pair(73, len(pattern))
        pair(40, _fmt(sum(abs(v) for v in pattern)))
        for v in pattern:
            pair(49, _fmt(v))
    pair(0, "ENDTAB")

    pair(0, "TABLE"); pair(2, "LAYER"); pair(70, len(drawing.layers))
    for layer in drawing.layers.values():
        pair(0, "LAYER"); pair(2, layer.name)
        pair(70, layer.dxf_flags)            # 1 = frozen, 4 = locked
        # Layer OFF is encoded as a negative colour in DXF (all releases).
        pair(62, layer.color if layer.visible else -layer.color)
        pair(6, layer.linetype or "CONTINUOUS")
    pair(0, "ENDTAB")

    pair(0, "TABLE"); pair(2, "STYLE"); pair(70, 1)
    pair(0, "STYLE"); pair(2, "STANDARD"); pair(70, 0)
    pair(40, "0.0"); pair(41, "1.0"); pair(50, "0.0"); pair(71, 0)
    pair(42, "2.5"); pair(3, "txt"); pair(4, "")
    pair(0, "ENDTAB")
    pair(0, "ENDSEC")

    pair(0, "SECTION"); pair(2, "BLOCKS"); pair(0, "ENDSEC")

    # ENTITIES -------------------------------------------------------------
    pair(0, "SECTION"); pair(2, "ENTITIES")
    for e in drawing.entities:
        _write_entity(pair, point, e)
    pair(0, "ENDSEC")
    pair(0, "EOF")
    return "\n".join(out) + "\n"


def _write_entity(pair, point, e):
    def common():
        pair(8, e.layer)
        if e.linetype and e.linetype.upper() != "CONTINUOUS":
            pair(6, e.linetype.upper())
        if e.color is not None:
            pair(62, int(e.color))

    if isinstance(e, CadPoint):
        pair(0, "POINT"); common(); point(10, e.position)
    elif isinstance(e, CadLine):
        pair(0, "LINE"); common(); point(10, e.start); point(11, e.end)
    elif isinstance(e, CadPolyline):
        pair(0, "POLYLINE"); common()
        pair(66, 1)                                   # vertices follow
        pair(70, 8 | (1 if e.closed else 0))          # 8 = 3D polyline
        point(10, (0.0, 0.0, 0.0))                    # dummy origin (R12)
        for p in e.points:
            pair(0, "VERTEX"); pair(8, e.layer)
            point(10, p); pair(70, 32)                # 32 = 3D vertex
        pair(0, "SEQEND"); pair(8, e.layer)
    elif isinstance(e, CadText):
        pair(0, "TEXT"); common(); point(10, e.position)
        pair(40, _fmt(e.height))
        # DXF text is a single line; newlines cannot be represented in R12.
        pair(1, e.text.replace("\r", " ").replace("\n", " "))
        if e.rotation:
            pair(50, _fmt(e.rotation))
        pair(7, "STANDARD")
    elif isinstance(e, CadCircle):
        pair(0, "CIRCLE"); common(); point(10, e.center)
        pair(40, _fmt(e.radius))
    elif isinstance(e, CadArc):
        pair(0, "ARC"); common(); point(10, e.center)
        pair(40, _fmt(e.radius))
        pair(50, _fmt(e.start_angle)); pair(51, _fmt(e.end_angle))
    else:                                             # pragma: no cover
        raise DxfError(f"Cannot write entity type {type(e).__name__}")


def write_dxf(drawing, path):
    """Validate, then write DXF R12 to *path*.  Returns validation warnings.
    On validation errors nothing is written (existing file untouched)."""
    result = drawing.validate()
    if result.errors:
        raise DxfValidationError(result.errors)
    text = dxf_string(drawing)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    return result.warnings


# --------------------------------------------------------------- DXF reader
_INSUNITS = {0: "unitless", 1: "in", 2: "ft", 4: "mm", 5: "cm", 6: "m",
             7: "km"}


def _tokenise(text):
    """Split DXF text into (group_code, value, line_number) triples."""
    if text.startswith("AutoCAD Binary DXF"):
        raise DxfParseError(
            "This is a binary DXF file; only ASCII DXF can be imported. "
            "Re-save it as ASCII DXF in AutoCAD (DXFOUT / SAVEAS).")
    lines = text.splitlines()
    # Drop trailing blank lines; interior blanks are malformed.
    while lines and not lines[-1].strip():
        lines.pop()
    if not lines:
        raise DxfParseError("File is empty; not a DXF file")
    if len(lines) % 2:
        raise DxfParseError(
            f"Truncated DXF: odd number of lines ({len(lines)}); DXF is "
            "made of group-code/value line pairs")
    pairs = []
    for i in range(0, len(lines), 2):
        raw_code = lines[i].strip()
        try:
            code = int(raw_code)
        except ValueError:
            raise DxfParseError(
                f"Not a DXF file: line {i + 1} should be a numeric group "
                f"code, found {lines[i]!r}") from None
        value = lines[i + 1]
        if code not in (1, 3):        # text values may carry real spaces
            value = value.strip()
        else:
            value = value.rstrip("\r")
        pairs.append((code, value, i + 1))
    return pairs


def _split_sections(pairs):
    """Return ({section_name: [pairs]}, comments, saw_eof)."""
    sections, comments = {}, []
    current = None
    i = 0
    saw_eof = False
    while i < len(pairs):
        code, value, _line = pairs[i]
        if code == 999:
            comments.append(value.strip())
            i += 1
            continue
        if code == 0 and value == "SECTION":
            if i + 1 >= len(pairs) or pairs[i + 1][0] != 2:
                raise DxfParseError("SECTION marker without a section name")
            current = pairs[i + 1][1].strip().upper()
            sections.setdefault(current, [])
            i += 2
            continue
        if code == 0 and value == "ENDSEC":
            current = None
            i += 1
            continue
        if code == 0 and value == "EOF":
            saw_eof = True
            break
        if current is not None:
            sections[current].append(pairs[i])
        i += 1
    if not sections:
        raise DxfParseError(
            "Not a DXF file: no SECTION found (expected HEADER/TABLES/ENTITIES)")
    return sections, comments, saw_eof


def _group_values(pairs):
    """{code: [values in order]} for one entity/table entry."""
    groups = {}
    for code, value, _line in pairs:
        groups.setdefault(code, []).append(value)
    return groups


def _f(groups, code, default=None):
    values = groups.get(code)
    if not values:
        return default
    return float(values[0])


def _i(groups, code, default=None):
    values = groups.get(code)
    if not values:
        return default
    return int(float(values[0]))


def _entity_point(groups, code_x=10):
    x = _f(groups, code_x)
    y = _f(groups, code_x + 10)
    if x is None or y is None:
        return None
    return (x, y, _f(groups, code_x + 20, 0.0))


def parse_dxf(text):
    """Parse ASCII DXF text into a CadDrawing.

    Layers (colour/visibility/frozen/locked) are preserved.  Supported
    entities: POINT, LINE, POLYLINE/VERTEX, LWPOLYLINE, TEXT, MTEXT
    (formatting stripped), CIRCLE, ARC.  Anything else is skipped and
    counted in ``drawing.skipped_entities`` with notes in
    ``drawing.import_warnings``.  Structurally invalid input raises
    DxfParseError with a plain-language reason.
    """
    if isinstance(text, bytes):
        text = text.decode("utf-8-sig", errors="replace")
    pairs = _tokenise(text)
    sections, comments, saw_eof = _split_sections(pairs)

    drawing = CadDrawing(standard_layers=False)
    warnings = drawing.import_warnings
    if not saw_eof:
        warnings.append("No EOF marker found; file may be truncated")

    # HEADER: units -------------------------------------------------------
    header = _group_values(sections.get("HEADER", []))
    units = None
    for comment in comments:
        m = re.match(r"MinePlan units:\s*(\S+)", comment)
        if m:
            units = m.group(1)
    # $INSUNITS (R2000+) appears as: 9 $INSUNITS / 70 <int>
    hpairs = sections.get("HEADER", [])
    for idx, (code, value, _l) in enumerate(hpairs):
        if code == 9 and value.strip() == "$INSUNITS" and idx + 1 < len(hpairs):
            try:
                code_int = int(float(hpairs[idx + 1][1]))
            except ValueError:
                continue
            if code_int in _INSUNITS:
                units = _INSUNITS[code_int]
            else:
                warnings.append(f"Unknown $INSUNITS value {code_int}; units "
                                "left as metres")
    if units:
        drawing.units = units

    # TABLES: layers ---------------------------------------------------------
    _parse_layer_table(sections.get("TABLES", []), drawing)

    # ENTITIES ---------------------------------------------------------------
    if "ENTITIES" not in sections:
        warnings.append("DXF has no ENTITIES section; drawing is empty")
    else:
        _parse_entities(sections["ENTITIES"], drawing)

    drawing.clear_history()
    return drawing


def _parse_layer_table(pairs, drawing):
    i = 0
    while i < len(pairs):
        code, value, _l = pairs[i]
        if code == 0 and value == "LAYER":
            j = i + 1
            entry = []
            while j < len(pairs) and pairs[j][0] != 0:
                entry.append(pairs[j]); j += 1
            groups = _group_values(entry)
            name = (groups.get(2, ["0"])[0] or "0").strip() or "0"
            try:
                name = validate_layer_name(name)
            except ValueError:
                drawing.import_warnings.append(
                    f"Layer name {name!r} is not AutoCAD-legal; kept as-is "
                    "may fail on re-export")
            colour = _i(groups, 62, 7)
            flags = _i(groups, 70, 0)
            linetype = (groups.get(6, ["CONTINUOUS"])[0] or "CONTINUOUS").strip()
            layer = CadLayer(
                name=name,
                color=abs(colour) if colour else 7,
                visible=colour >= 0,          # negative colour = layer off
                frozen=bool(flags & 1),
                locked=bool(flags & 4),
                linetype=linetype.upper() or "CONTINUOUS",
                description=STANDARD_LAYERS.get(name, (7, ""))[1])
            drawing.layers[name] = layer
            i = j
        else:
            i += 1


def _common_entity_fields(groups, drawing, kind):
    layer = (groups.get(8, ["0"])[0] or "0").strip() or "0"
    colour = _i(groups, 62, None)
    if colour in (0, 256):                    # BYBLOCK / BYLAYER
        colour = None
    linetype = (groups.get(6, [None])[0] or None)
    if linetype:
        linetype = linetype.strip().upper() or None
        if linetype == "BYLAYER":
            linetype = None
    extrusion = (_f(groups, 210, 0.0), _f(groups, 220, 0.0),
                 _f(groups, 230, 1.0))
    if extrusion != (0.0, 0.0, 1.0):
        drawing.import_warnings.append(
            f"{kind} on layer {layer!r} has a non-default extrusion "
            f"{extrusion}; coordinates taken as world coordinates (OCS "
            "transform not applied)")
    return layer, colour, linetype


def _skip(drawing, kind):
    drawing.skipped_entities[kind] = drawing.skipped_entities.get(kind, 0) + 1


def _parse_entities(pairs, drawing):
    i = 0
    while i < len(pairs):
        code, value, _l = pairs[i]
        if code != 0:
            i += 1
            continue
        kind = value.strip().upper()
        # Gather this entity's pairs up to the next code-0 marker.
        j = i + 1
        body = []
        while j < len(pairs) and pairs[j][0] != 0:
            body.append(pairs[j]); j += 1

        if kind == "POLYLINE":
            vertices, closed_extra, j = _parse_polyline_vertices(pairs, j, drawing)
            _finish_polyline(drawing, body, vertices, closed_extra)
            i = j
            continue
        if kind in ("VERTEX", "SEQEND"):
            i = j                              # stray; handled with POLYLINE
            continue
        _parse_simple_entity(drawing, kind, body)
        i = j


def _parse_polyline_vertices(pairs, i, drawing):
    vertices = []
    bulge_warned = False
    while i < len(pairs):
        code, value, _l = pairs[i]
        if code != 0:
            i += 1
            continue
        kind = value.strip().upper()
        j = i + 1
        body = []
        while j < len(pairs) and pairs[j][0] != 0:
            body.append(pairs[j]); j += 1
        if kind == "VERTEX":
            groups = _group_values(body)
            pt = _entity_point(groups)
            if pt is not None:
                vertices.append(pt)
            if _f(groups, 42, 0.0) and not bulge_warned:
                drawing.import_warnings.append(
                    "Polyline bulge (arc segment) found; imported as a "
                    "straight segment")
                bulge_warned = True
            i = j
        elif kind == "SEQEND":
            return vertices, None, j
        else:
            # Missing SEQEND: hand this entity back to the main loop.
            drawing.import_warnings.append(
                "POLYLINE without SEQEND; vertices imported anyway")
            return vertices, None, i
    drawing.import_warnings.append("POLYLINE runs to end of ENTITIES section")
    return vertices, None, i


def _finish_polyline(drawing, body, vertices, _extra):
    groups = _group_values(body)
    layer, colour, linetype = _common_entity_fields(groups, drawing, "POLYLINE")
    if len(vertices) < 2:
        drawing.import_warnings.append(
            f"POLYLINE on layer {layer!r} has fewer than 2 vertices; skipped")
        _skip(drawing, "POLYLINE")
        return
    flags = _i(groups, 70, 0)
    drawing._add_entity_no_record(CadPolyline(
        vertices, closed=bool(flags & 1), layer=layer, color=colour,
        linetype=linetype))


def _parse_simple_entity(drawing, kind, body):
    groups = _group_values(body)
    try:
        if kind == "POINT":
            layer, colour, linetype = _common_entity_fields(groups, drawing, kind)
            pt = _entity_point(groups)
            if pt is None:
                raise ValueError("missing coordinates")
            drawing._add_entity_no_record(
                CadPoint(pt, layer=layer, color=colour, linetype=linetype))
        elif kind == "LINE":
            layer, colour, linetype = _common_entity_fields(groups, drawing, kind)
            start, end = _entity_point(groups, 10), _entity_point(groups, 11)
            if start is None or end is None:
                raise ValueError("missing start/end point")
            drawing._add_entity_no_record(
                CadLine(start, end, layer=layer, color=colour, linetype=linetype))
        elif kind == "LWPOLYLINE":
            layer, colour, linetype = _common_entity_fields(groups, drawing, kind)
            elevation = _f(groups, 38, 0.0)
            points, pending_x, bulge = [], None, False
            for code, value, _l in body:
                if code == 10:
                    pending_x = float(value)
                elif code == 20 and pending_x is not None:
                    points.append((pending_x, float(value), elevation))
                    pending_x = None
                elif code == 42 and float(value) != 0.0:
                    bulge = True
            if bulge:
                drawing.import_warnings.append(
                    "LWPOLYLINE bulge (arc segment) found; imported as a "
                    "straight segment")
            if len(points) < 2:
                raise ValueError("fewer than 2 vertices")
            flags = _i(groups, 70, 0)
            drawing._add_entity_no_record(CadPolyline(
                points, closed=bool(flags & 1), layer=layer, color=colour,
                linetype=linetype))
        elif kind in ("TEXT", "MTEXT"):
            layer, colour, linetype = _common_entity_fields(groups, drawing, kind)
            pt = _entity_point(groups) or (0.0, 0.0, 0.0)
            if kind == "TEXT":
                text = groups.get(1, [""])[0]
            else:
                text = "".join(groups.get(3, [])) + groups.get(1, [""])[0]
                text = _strip_mtext(text)
            drawing._add_entity_no_record(CadText(
                pt, text, height=_f(groups, 40, 2.5),
                rotation=_f(groups, 50, 0.0), layer=layer, color=colour,
                linetype=linetype))
        elif kind == "CIRCLE":
            layer, colour, linetype = _common_entity_fields(groups, drawing, kind)
            centre, radius = _entity_point(groups), _f(groups, 40)
            if centre is None or not radius or radius <= 0:
                raise ValueError("missing centre or non-positive radius")
            drawing._add_entity_no_record(CadCircle(
                centre, radius, layer=layer, color=colour, linetype=linetype))
        elif kind == "ARC":
            layer, colour, linetype = _common_entity_fields(groups, drawing, kind)
            centre, radius = _entity_point(groups), _f(groups, 40)
            if centre is None or not radius or radius <= 0:
                raise ValueError("missing centre or non-positive radius")
            drawing._add_entity_no_record(CadArc(
                centre, radius, _f(groups, 50, 0.0), _f(groups, 51, 0.0),
                layer=layer, color=colour, linetype=linetype))
        else:
            _skip(drawing, kind)
    except (ValueError, TypeError) as exc:
        drawing.import_warnings.append(f"Skipped malformed {kind}: {exc}")
        _skip(drawing, kind)


def _strip_mtext(text):
    text = text.replace("\\P", " ").replace("\\~", " ")
    text = re.sub(r"\\[A-Za-z][^;{}]*;", "", text)     # \f...; \H...; etc.
    return text.replace("{", "").replace("}", "").strip()


def read_dxf(path):
    """Read an ASCII DXF file.  Raises DxfParseError for invalid content;
    FileNotFoundError propagates unchanged for a missing file."""
    with open(path, "rb") as fh:
        raw = fh.read()
    if raw.startswith(b"AutoCAD Binary DXF"):
        raise DxfParseError(
            "This is a binary DXF file; only ASCII DXF can be imported. "
            "Re-save it as ASCII DXF in AutoCAD (DXFOUT / SAVEAS).")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("latin-1")       # older AutoCAD codepages
    return parse_dxf(text)


# ----------------------------------------------------------------- snapping
@dataclass
class SnapResult:
    point: tuple                    # snapped (x, y, z)
    snap_type: str                  # endpoint|midpoint|centre|grid|none
    entity_id: int = None
    distance: float = 0.0           # plan distance from the raw point


def snap_to_grid(point, spacing, origin=(0.0, 0.0)):
    """Snap XY to a grid (spacing scalar or (sx, sy)); Z is unchanged.
    spacing None/0 returns the point unchanged."""
    p = _p3(point)
    if spacing is None:
        return p
    if isinstance(spacing, (tuple, list)):
        sx, sy = float(spacing[0]), float(spacing[1])
    else:
        sx = sy = float(spacing)
    if sx < 0 or sy < 0:
        raise ValueError(f"Grid spacing must not be negative, got {spacing}")
    if sx == 0 and sy == 0:
        return p
    ox, oy = float(origin[0]), float(origin[1])
    x = ox + round((p[0] - ox) / sx) * sx if sx else p[0]
    y = oy + round((p[1] - oy) / sy) * sy if sy else p[1]
    return (x, y, p[2])


def _snap_candidates(entity, modes):
    out = []                        # (snap_type, point)
    if isinstance(entity, CadPoint):
        if "endpoint" in modes:
            out.append(("endpoint", entity.position))
    elif isinstance(entity, CadText):
        if "endpoint" in modes:
            out.append(("endpoint", entity.position))
    elif isinstance(entity, CadLine):
        if "endpoint" in modes:
            out += [("endpoint", entity.start), ("endpoint", entity.end)]
        if "midpoint" in modes:
            out.append(("midpoint", tuple(
                (entity.start[i] + entity.end[i]) / 2 for i in range(3))))
    elif isinstance(entity, CadPolyline):
        if "endpoint" in modes:
            out += [("endpoint", p) for p in entity.points]
        if "midpoint" in modes:
            out += [("midpoint", tuple((a[i] + b[i]) / 2 for i in range(3)))
                    for a, b in entity.segments()]
    elif isinstance(entity, (CadCircle, CadArc)):
        if "centre" in modes or "center" in modes:
            out.append(("centre", entity.center))
        if isinstance(entity, CadArc) and "endpoint" in modes:
            out += [("endpoint", entity.start_point()),
                    ("endpoint", entity.end_point())]
    return out


_SNAP_PRIORITY = {"endpoint": 0, "centre": 1, "midpoint": 2}


def object_snap(drawing, point, tolerance, modes=("endpoint", "midpoint",
                                                   "centre"),
                only_visible=True):
    """Nearest endpoint/midpoint/centre within *tolerance* (plan distance),
    or None.  Ties prefer endpoint, then centre, then midpoint."""
    if tolerance is None or float(tolerance) < 0:
        raise ValueError(f"Snap tolerance must be >= 0, got {tolerance}")
    p = _p3(point)
    modes = {str(m).lower() for m in modes}
    pool = drawing.visible_entities() if only_visible else drawing.entities
    best = None                     # (distance, priority, SnapResult)
    for e in pool:
        for snap_type, cand in _snap_candidates(e, modes):
            d = distance_2d(p, cand)
            if d <= float(tolerance):
                key = (d, _SNAP_PRIORITY[snap_type])
                if best is None or key < best[0]:
                    best = (key, SnapResult(cand, snap_type, e.id, d))
    return best[1] if best else None


def snap_point(drawing, point, grid_spacing=None, tolerance=0.0,
               modes=("endpoint", "midpoint", "centre"), only_visible=True,
               grid_origin=(0.0, 0.0)):
    """Combined snap for the GUI: object snap wins over grid snap
    (AutoCAD behaviour).  Always returns a SnapResult; snap_type 'none'
    means the raw point is returned unchanged."""
    p = _p3(point)
    if drawing is not None and tolerance and float(tolerance) > 0:
        hit = object_snap(drawing, p, tolerance, modes=modes,
                          only_visible=only_visible)
        if hit is not None:
            return hit
    if grid_spacing:
        snapped = snap_to_grid(p, grid_spacing, origin=grid_origin)
        return SnapResult(snapped, "grid", None, distance_2d(p, snapped))
    return SnapResult(p, "none", None, 0.0)


# ------------------------------------------------------------------- picking
def _point_segment_distance_2d(p, a, b):
    ax, ay, bx, by = a[0], a[1], b[0], b[1]
    dx, dy = bx - ax, by - ay
    length_sq = dx * dx + dy * dy
    if length_sq == 0:
        return distance_2d(p, a)
    t = max(0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / length_sq))
    return math.hypot(p[0] - (ax + t * dx), p[1] - (ay + t * dy))


def entity_distance(entity, point):
    """Plan distance from *point* to the entity's drawn geometry."""
    p = _p3(point)
    if isinstance(entity, (CadPoint, CadText)):
        return distance_2d(p, entity.position)
    if isinstance(entity, CadLine):
        return _point_segment_distance_2d(p, entity.start, entity.end)
    if isinstance(entity, CadPolyline):
        if not entity.points:
            return math.inf
        if len(entity.points) == 1:
            return distance_2d(p, entity.points[0])
        return min(_point_segment_distance_2d(p, a, b)
                   for a, b in entity.segments())
    if isinstance(entity, CadCircle):
        return abs(distance_2d(p, entity.center) - abs(entity.radius))
    if isinstance(entity, CadArc):
        angle = math.degrees(math.atan2(p[1] - entity.center[1],
                                        p[0] - entity.center[0])) % 360.0
        if (angle - entity.start_angle) % 360.0 <= entity.sweep_deg():
            return abs(distance_2d(p, entity.center) - abs(entity.radius))
        return min(distance_2d(p, entity.start_point()),
                   distance_2d(p, entity.end_point()))
    return math.inf


def pick_entity(drawing, point, tolerance, only_visible=True):
    """Nearest entity within *tolerance* of a click, as (entity, distance),
    or None.  For GUI click-selection."""
    pool = drawing.visible_entities() if only_visible else drawing.entities
    best = None
    for e in pool:
        d = entity_distance(e, point)
        if d <= float(tolerance) and (best is None or d < best[1]):
            best = (e, d)
    return best
