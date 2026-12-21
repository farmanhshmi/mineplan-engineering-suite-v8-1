"""MinePlan project-file engine (V8.1) — save / load / version / recovery.

No GUI imports. This is the backend the GUI's New / Open / Save / Save As,
version-history and crash-recovery dialogs call.

File format (``.mineplan.json``, plain ``.json`` also accepted)::

    {
      "format": "mineplan-project",
      "format_version": 1,
      "metadata": {project_name, created, modified, app_version,
                   design_version, author, autosave?},
      "planning":   {... planning_core.Project asdict ...},
      "bench_design": {... BenchParams dict or {} ...},
      "pit_design":   {... PitParams dict or {} ...},
      "digitising":   [{name, z, closed, points:[[x,y]|[x,y,z], ...]}, ...],
      "cad":          {layers:{name:bool}, entities:[...], snap_grid_m,
                       string_z_m, view, tool},
      "dashboard":    {... free-form dashboard settings ...},
      "theme": "dark" | "light",
      "history": [ {design_version, timestamp, change_note, author,
                    snapshot: {planning, bench_design, pit_design,
                               digitising, cad, dashboard, theme}}, ... ]
    }

Design decisions (kept simple and reliable on purpose):

* Version history lives *inside* the project file as full snapshots, one per
  save. A snapshot is roughly the size of the project data itself, so the
  file grows by about one project copy per save. To keep that bounded,
  history is pruned on every save to ``MAX_SNAPSHOTS`` entries and
  ``MAX_HISTORY_BYTES`` of snapshot JSON (oldest dropped first, the newest
  entry is always kept). For a very large block model, lower
  ``max_snapshots`` when saving.
* Every write is atomic: text goes to a temp file in the same directory,
  is fsynced, then ``os.replace`` swaps it over the target. A crash can
  leave a stray ``*.tmp`` file, never a half-written project file.
* Legacy V7/V8 files (planning_core JSON, and SQLite ``.db`` with the
  ``project_v3``/``project_v2`` table) load transparently and can be
  migrated to the new format without touching the original file.
* Loading never crashes on bad input: structural problems raise
  :class:`ProjectFileError` with a readable message; recoverable problems
  (missing fields, unknown fields, out-of-range numbers) load with
  defaults and are reported in ``document.warnings``.
"""
import copy
import json
import os
import sqlite3
import tempfile
from dataclasses import asdict, dataclass, field, fields, is_dataclass
from datetime import datetime, timezone

import planning_core as pc

FORMAT = "mineplan-project"
FORMAT_VERSION = 1
APP_VERSION = "8.1"
FILE_EXTENSION = ".mineplan.json"
MAX_SNAPSHOTS = 20
MAX_HISTORY_BYTES = 25 * 1024 * 1024   # ~25 MB of embedded snapshots
THEMES = ("dark", "light")

_TOP_KEYS = {"format", "format_version", "metadata", "planning", "bench_design",
             "pit_design", "digitising", "cad", "dashboard", "theme", "history"}
_METADATA_KEYS = {"project_name", "created", "modified", "app_version",
                  "design_version", "author", "autosave", "migrated_from"}
_SNAPSHOT_KEYS = ("planning", "bench_design", "pit_design", "digitising",
                  "cad", "dashboard", "theme")


class ProjectFileError(ValueError):
    """Readable project-file problem (corrupt, wrong format, unreadable).

    Subclasses ValueError so existing GUI ``except ValueError`` handlers
    keep working.
    """


def _now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _parse_iso(text):
    try:
        return datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return None


def _plain(value):
    """Dataclass / tuple / nested structure -> plain JSON-able data."""
    if is_dataclass(value) and not isinstance(value, type):
        return _plain(asdict(value))
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    return value


# ---------------------------------------------------------------- document
@dataclass
class ProjectDocument:
    """Everything one MinePlan project file holds, in memory."""
    project: object = None                       # planning_core.Project
    metadata: dict = field(default_factory=dict)
    bench_design: dict = field(default_factory=dict)
    pit_design: dict = field(default_factory=dict)
    digitising: list = field(default_factory=list)   # list of string dicts
    cad: dict = field(default_factory=dict)
    dashboard: dict = field(default_factory=dict)
    theme: str = "dark"
    history: list = field(default_factory=list)      # entries incl. snapshots
    warnings: list = field(default_factory=list)     # from the last load
    source_format: str = "new"   # mineplan | legacy_json | legacy_sqlite | new
    path: str = None
    extra: dict = field(default_factory=dict)  # unknown top-level keys, kept

    @property
    def design_version(self):
        try:
            return int(self.metadata.get("design_version") or 0)
        except (TypeError, ValueError):
            return 0

    def snapshot(self):
        """The restorable state (everything except metadata/history)."""
        return {
            "planning": asdict(self.project) if self.project is not None else {},
            "bench_design": _plain(self.bench_design),
            "pit_design": _plain(self.pit_design),
            "digitising": _plain(self.digitising),
            "cad": _plain(self.cad),
            "dashboard": _plain(self.dashboard),
            "theme": self.theme,
        }

    def to_dict(self):
        data = dict(self.extra)
        data.update({
            "format": FORMAT,
            "format_version": FORMAT_VERSION,
            "metadata": dict(self.metadata),
            "history": copy.deepcopy(self.history),
        })
        data.update(self.snapshot())
        return data


def new_document(project=None, author="", theme="dark", bench_design=None,
                 pit_design=None, digitising=None, cad=None, dashboard=None):
    """Fresh document (GUI 'New'). ``project=None`` -> empty planning project."""
    if project is None:
        project = pc.Project()
    now = _now_iso()
    doc = ProjectDocument(
        project=project,
        metadata={"project_name": project.name, "created": now, "modified": now,
                  "app_version": APP_VERSION, "design_version": 0,
                  "author": author or ""},
        bench_design=_plain(bench_design or {}),
        pit_design=_plain(pit_design or {}),
        digitising=normalise_digitising(digitising or []),
        cad=_plain(cad or {}),
        dashboard=_plain(dashboard or {}),
        theme=theme if theme in THEMES else "dark",
    )
    return doc


def normalise_digitising(strings):
    """Accept DigitisedString-like objects or dicts -> list of plain dicts."""
    out = []
    for s in strings or []:
        if isinstance(s, dict):
            d = s
        else:  # dataclass or object with name/z/closed/points attributes
            d = {"name": getattr(s, "name", "STRING"),
                 "z": getattr(s, "z", 0.0),
                 "closed": getattr(s, "closed", False),
                 "points": getattr(s, "points", [])}
        out.append({
            "name": str(d.get("name", "STRING")),
            "z": float(d.get("z", 0.0) or 0.0),
            "closed": bool(d.get("closed", False)),
            "points": [[float(c) for c in p] for p in d.get("points", [])],
        })
    return out


def cad_summary(doc):
    """Layer/entity counts for a CAD summary line in the GUI."""
    cad = doc.cad or {}
    entities = cad.get("entities") or []
    per_layer = {}
    for e in entities:
        if isinstance(e, dict):
            per_layer[e.get("layer", "?")] = per_layer.get(e.get("layer", "?"), 0) + 1
    return {"layers": dict(cad.get("layers") or {}),
            "entity_count": len(entities),
            "entities_per_layer": per_layer,
            "digitising_strings": len(doc.digitising),
            "digitising_points": sum(len(s.get("points", [])) for s in doc.digitising)}


# ------------------------------------------------------------- atomic write
def _atomic_write_text(path, text):
    """Write via temp file + os.replace; the target is never half-written."""
    path = str(path)
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=os.path.basename(path) + ".",
                               suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    try:  # best-effort directory fsync (not available on Windows)
        dfd = os.open(folder, os.O_RDONLY)
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)
    except OSError:
        pass
    return path


def _dump(data, path):
    try:
        return json.dumps(data, indent=1, ensure_ascii=False)
    except (TypeError, ValueError) as exc:
        raise ProjectFileError(
            f"Project data for '{path}' is not JSON-serialisable: {exc}") from exc


# -------------------------------------------------------------------- save
def _prune_history(history, max_snapshots, max_bytes):
    """Drop oldest snapshots beyond the count/size caps. Returns pruned count."""
    pruned = 0
    while len(history) > max(1, max_snapshots):
        history.pop(0)
        pruned += 1
    while len(history) > 1:
        size = sum(len(json.dumps(e.get("snapshot", {}))) for e in history)
        if size <= max_bytes:
            break
        history.pop(0)
        pruned += 1
    return pruned


def _existing_history(path):
    """History + created stamp of an existing MinePlan file, else ([], None)."""
    try:
        if os.path.exists(path) and not _is_sqlite(path):
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
            if isinstance(data, dict) and data.get("format") == FORMAT:
                meta = data.get("metadata") or {}
                return list(data.get("history") or []), meta.get("created")
    except (OSError, ValueError):
        pass
    return [], None


def save_document(doc, path, change_note="", increment_design_version=False,
                  max_snapshots=MAX_SNAPSHOTS, max_history_bytes=MAX_HISTORY_BYTES,
                  timestamp=None, _autosave=False):
    """Save ``doc`` to ``path`` atomically and append a history snapshot.

    Returns an info dict: path, design_version, history_entries, pruned.
    A normal save also clears any autosave/recovery file for ``path``.
    ``timestamp`` (ISO string) exists for tests/imports; GUI leaves it None.
    """
    if doc.project is None:
        raise ProjectFileError("Nothing to save: document has no planning project.")
    path = str(path)
    now = timestamp or _now_iso()

    if not _autosave:
        # Preserve history already in the target file even if the GUI built
        # a fresh document from the planning project since the last save.
        old_history, old_created = _existing_history(path)
        known = {(e.get("design_version"), e.get("timestamp")) for e in doc.history}
        merged = [e for e in old_history
                  if (e.get("design_version"), e.get("timestamp")) not in known]
        if merged:
            doc.history = merged + doc.history
        if old_created and not doc.metadata.get("created"):
            doc.metadata["created"] = old_created

    version = doc.design_version
    if version < 1:
        version = 1
    elif increment_design_version and not _autosave:
        version += 1

    doc.metadata.update({
        "project_name": doc.project.name,
        "created": doc.metadata.get("created") or now,
        "modified": now,
        "app_version": APP_VERSION,
        "design_version": version,
        "author": doc.metadata.get("author", ""),
    })
    if _autosave:
        doc.metadata["autosave"] = True
    else:
        doc.metadata.pop("autosave", None)
        doc.history.append({
            "design_version": version,
            "timestamp": now,
            "change_note": change_note or "",
            "author": doc.metadata.get("author", ""),
            "snapshot": doc.snapshot(),
        })
    pruned = _prune_history(doc.history, max_snapshots, max_history_bytes)

    _atomic_write_text(path, _dump(doc.to_dict(), path))
    doc.path = path
    doc.source_format = "mineplan"
    if not _autosave:
        clear_autosave(path)
    return {"path": path, "design_version": version,
            "history_entries": len(doc.history), "pruned": pruned}


def save_as_document(doc, new_path, change_note="", **kwargs):
    """Save As: new file, fresh history (design version is kept), new created.

    The in-memory document now points at ``new_path``; the old file and its
    autosave are left untouched.
    """
    doc.history = []
    doc.metadata.pop("created", None)
    doc.metadata.pop("migrated_from", None)
    note = change_note or f"Saved as {os.path.basename(str(new_path))}"
    return save_document(doc, new_path, change_note=note, **kwargs)


def save_project(project, path, author="", theme="dark", bench_design=None,
                 pit_design=None, digitising=None, cad=None, dashboard=None,
                 **kwargs):
    """Convenience wrapper: save a bare planning_core.Project (+ extras)."""
    doc = new_document(project, author=author, theme=theme,
                       bench_design=bench_design, pit_design=pit_design,
                       digitising=digitising, cad=cad, dashboard=dashboard)
    info = save_document(doc, path, **kwargs)
    info["document"] = doc
    return info


# -------------------------------------------------------------------- load
def _is_sqlite(path):
    try:
        with open(path, "rb") as fh:
            return fh.read(16).startswith(b"SQLite format 3")
    except OSError:
        return False


def _read_raw(path):
    """Return (data dict, source_format). Raises ProjectFileError if unreadable."""
    path = str(path)
    if not os.path.exists(path):
        raise ProjectFileError(f"Project file not found: {path}")
    if _is_sqlite(path) or path.lower().endswith(".db"):
        try:
            db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
            try:
                text = None
                for table in ("project_v3", "project_v2"):
                    try:
                        row = db.execute(
                            f"SELECT data FROM {table} WHERE id=1").fetchone()
                    except sqlite3.OperationalError:
                        continue
                    if row:
                        text = row[0]
                        break
            finally:
                db.close()
        except sqlite3.Error as exc:
            raise ProjectFileError(f"'{path}' is not a readable project database: {exc}") from exc
        if text is None:
            raise ProjectFileError(f"No project found in database '{path}'.")
        try:
            return json.loads(text), "legacy_sqlite"
        except (ValueError, TypeError) as exc:
            raise ProjectFileError(f"Project data inside '{path}' is corrupt: {exc}") from exc
    try:
        with open(path, encoding="utf-8-sig") as fh:
            text = fh.read()
    except OSError as exc:
        raise ProjectFileError(f"Cannot read project file '{path}': {exc}") from exc
    if not text.strip():
        raise ProjectFileError(f"Project file '{path}' is empty.")
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise ProjectFileError(
            f"Project file '{path}' is corrupt (invalid JSON): {exc}. "
            "The file was not changed; restore from a backup or autosave.") from exc
    if not isinstance(data, dict):
        raise ProjectFileError(f"Project file '{path}' does not contain a project object.")
    if data.get("format") == FORMAT:
        return data, "mineplan"
    if "blocks" in data or "settings" in data:
        return data, "legacy_json"          # V7/V8 planning_core JSON
    raise ProjectFileError(
        f"'{path}' is not a MinePlan project file (no project data found).")


def _unknown_keys(data, known, where, warnings):
    for key in sorted(set(data) - set(known)):
        warnings.append(f"Unknown field '{key}' in {where} ignored.")


def _planning_warnings(planning, warnings):
    """Unknown planning fields + numeric sanity. Never raises."""
    known = {f.name for f in fields(pc.Project)}
    _unknown_keys(planning, known | {"version"}, "planning data", warnings)
    settings = planning.get("settings") or {}
    if isinstance(settings, dict):
        _unknown_keys(settings, {f.name for f in fields(pc.Settings)},
                      "settings", warnings)
        for key in ("price_oz", "feed_m3h", "hours"):
            v = settings.get(key)
            if isinstance(v, (int, float)) and v <= 0:
                warnings.append(f"Settings: {key} is {v} (should be > 0).")
        for key in ("discount_pct", "royalty_pct", "tax_pct"):
            v = settings.get(key)
            if isinstance(v, (int, float)) and not (0 <= v <= 100):
                warnings.append(f"Settings: {key} is {v}% (outside 0-100).")
    for list_key, cls in pc.LISTS.items():
        rows = planning.get(list_key) or []
        if not isinstance(rows, list):
            continue
        known_fields = {f.name for f in fields(cls)}
        for i, row in enumerate(rows, 1):
            if isinstance(row, dict):
                _unknown_keys(row, known_fields, f"{list_key}[{i}]", warnings)
    for i, b in enumerate(planning.get("blocks") or [], 1):
        if not isinstance(b, dict):
            continue
        for key in ("area_m2", "thickness_m", "volume", "gold_mg", "haul_km"):
            v = b.get(key)
            if isinstance(v, (int, float)) and v < 0:
                warnings.append(f"Block {i}: negative {key} ({v}).")
        if isinstance(b.get("density"), (int, float)) and b["density"] <= 0:
            warnings.append(f"Block {i}: density is {b['density']} (should be > 0).")
        if isinstance(b.get("swell"), (int, float)) and b["swell"] < 1:
            warnings.append(f"Block {i}: swell factor {b['swell']} is below 1.")
        for key in ("clay_pct", "oversize_pct"):
            v = b.get(key)
            if isinstance(v, (int, float)) and not (0 <= v <= 100):
                warnings.append(f"Block {i}: {key} is {v}% (outside 0-100).")


def _bench_warnings(bench, warnings):
    ranges = {"bench_height_m": (0.5, 30), "face_angle_deg": (20, 89),
              "berm_width_m": (0, 50), "benches": (1, 60),
              "pit_bottom_width_m": (1, 2000)}
    for key, (lo, hi) in ranges.items():
        v = (bench or {}).get(key)
        if isinstance(v, (int, float)) and not (lo <= v <= hi):
            warnings.append(f"Bench design: {key} is {v} (expected {lo}-{hi}).")


def _project_from_planning(planning, path_label):
    if not isinstance(planning, dict):
        raise ProjectFileError(f"Project planning data in {path_label} is not an object.")
    for key in pc.LISTS:
        if key in planning and not isinstance(planning[key], list):
            raise ProjectFileError(f"Project field '{key}' in {path_label} is not a list.")
    if "settings" in planning and not isinstance(planning["settings"], dict):
        raise ProjectFileError(f"Project settings in {path_label} are not an object.")
    try:
        return pc.from_dict(planning)
    except (ValueError, TypeError, AttributeError) as exc:
        raise ProjectFileError(f"Project data in {path_label} is invalid: {exc}") from exc


def _digitising_from(raw, warnings):
    out = []
    if raw is None:
        return out
    if not isinstance(raw, list):
        warnings.append("Digitising data is not a list; ignored.")
        return out
    for i, s in enumerate(raw, 1):
        if not isinstance(s, dict):
            warnings.append(f"Digitising string {i} is not an object; skipped.")
            continue
        points = []
        for p in s.get("points") or []:
            try:
                pts = [float(c) for c in p]
                if len(pts) not in (2, 3):
                    raise ValueError
                points.append(pts)
            except (TypeError, ValueError):
                warnings.append(f"Digitising string {i}: bad point {p!r} dropped.")
        try:
            out.append({"name": str(s.get("name", f"STRING{i}")),
                        "z": float(s.get("z", 0.0) or 0.0),
                        "closed": bool(s.get("closed", False)),
                        "points": points})
        except (TypeError, ValueError):
            warnings.append(f"Digitising string {i} has a bad elevation; skipped.")
    return out


def _document_from_dict(data, source_format, path):
    warnings = []
    if source_format != "mineplan":
        # Legacy planning_core dict -> wrap it, losing nothing known.
        planning = {k: v for k, v in data.items() if k != "version"}
        _planning_warnings(planning, warnings)
        project = _project_from_planning(planning, f"'{path}'")
        now = _now_iso()
        doc = ProjectDocument(
            project=project,
            metadata={"project_name": project.name, "created": now,
                      "modified": now, "app_version": APP_VERSION,
                      "design_version": 1, "author": "",
                      "migrated_from": f"{source_format} (app v{data.get('version', '?')})"},
            warnings=warnings + [
                f"Loaded legacy {source_format} project; saving will write "
                f"the new {FILE_EXTENSION} format."],
            source_format=source_format, path=str(path))
        return doc

    if data.get("format_version", FORMAT_VERSION) != FORMAT_VERSION:
        warnings.append(
            f"File format_version is {data.get('format_version')}, this app "
            f"reads version {FORMAT_VERSION}; loading best-effort.")
    extra = {k: v for k, v in data.items() if k not in _TOP_KEYS}
    for key in sorted(extra):
        warnings.append(f"Unknown top-level field '{key}' kept as-is.")

    metadata = data.get("metadata")
    if not isinstance(metadata, dict):
        warnings.append("Metadata missing; defaults used.")
        metadata = {}
    else:
        _unknown_keys(metadata, _METADATA_KEYS, "metadata", warnings)

    planning = data.get("planning")
    if planning is None:
        warnings.append("Planning data missing; empty project used.")
        planning = {}
    _planning_warnings(planning if isinstance(planning, dict) else {}, warnings)
    project = _project_from_planning(planning, f"'{path}'")

    for key in ("bench_design", "pit_design", "cad", "dashboard"):
        if data.get(key) is not None and not isinstance(data[key], dict):
            warnings.append(f"'{key}' is not an object; ignored.")
    bench = data.get("bench_design") if isinstance(data.get("bench_design"), dict) else {}
    _bench_warnings(bench, warnings)

    theme = data.get("theme", "dark")
    if theme not in THEMES:
        warnings.append(f"Unknown theme '{theme}'; using 'dark'.")
        theme = "dark"

    history = data.get("history") or []
    if not isinstance(history, list):
        warnings.append("Version history is not a list; ignored.")
        history = []
    history = [e for e in history if isinstance(e, dict)]

    now = _now_iso()
    meta = {"project_name": project.name,
            "created": metadata.get("created") or now,
            "modified": metadata.get("modified") or now,
            "app_version": metadata.get("app_version") or APP_VERSION,
            "design_version": metadata.get("design_version") or 1,
            "author": metadata.get("author") or ""}
    if metadata.get("autosave"):
        meta["autosave"] = True
    if metadata.get("migrated_from"):
        meta["migrated_from"] = metadata["migrated_from"]
    if metadata.get("project_name") and metadata["project_name"] != project.name:
        warnings.append("Metadata project name differed from planning name; "
                        "planning name kept.")

    return ProjectDocument(
        project=project, metadata=meta, bench_design=bench,
        pit_design=data.get("pit_design") if isinstance(data.get("pit_design"), dict) else {},
        digitising=_digitising_from(data.get("digitising"), warnings),
        cad=data.get("cad") if isinstance(data.get("cad"), dict) else {},
        dashboard=data.get("dashboard") if isinstance(data.get("dashboard"), dict) else {},
        theme=theme, history=history, warnings=warnings,
        source_format="mineplan", path=str(path), extra=extra)


def load_document(path):
    """Open any supported project file -> ProjectDocument (with .warnings).

    Legacy V7/V8 JSON and SQLite files are migrated in memory; the file on
    disk is not touched until the GUI saves.
    """
    data, source_format = _read_raw(path)
    return _document_from_dict(data, source_format, path)


open_document = load_document
load_project = load_document      # convenience alias; returns a document


def migrate_file(source_path, dest_path, author="", change_note=""):
    """Convert a legacy (or any) project file to the new format at dest_path."""
    if os.path.abspath(str(source_path)) == os.path.abspath(str(dest_path)):
        raise ProjectFileError("Migration destination must differ from the source file.")
    doc = load_document(source_path)
    if author:
        doc.metadata["author"] = author
    note = change_note or f"Migrated from {os.path.basename(str(source_path))} ({doc.source_format})"
    doc.history = []
    info = save_document(doc, dest_path, change_note=note)
    info["document"] = doc
    info["warnings"] = doc.warnings
    return info


# ---------------------------------------------------------- version history
def list_versions(doc_or_path):
    """[{design_version, timestamp, change_note, author}, ...] oldest first."""
    doc = doc_or_path if isinstance(doc_or_path, ProjectDocument) else load_document(doc_or_path)
    return [{"design_version": e.get("design_version"),
             "timestamp": e.get("timestamp"),
             "change_note": e.get("change_note", ""),
             "author": e.get("author", "")} for e in doc.history]


def restore_version(doc_or_path, design_version):
    """Return a new in-memory document holding an old snapshot's state.

    Nothing is written to disk; the GUI shows it and the user saves (usually
    with increment_design_version=True) to make it current. History is
    carried over, so restoring never destroys newer versions. If several
    entries share a design_version, the latest one wins.
    """
    doc = doc_or_path if isinstance(doc_or_path, ProjectDocument) else load_document(doc_or_path)
    matches = [e for e in doc.history if e.get("design_version") == design_version]
    if not matches:
        have = [e.get("design_version") for e in doc.history]
        raise ProjectFileError(
            f"No saved version {design_version} in history (available: {have or 'none'}).")
    entry = matches[-1]
    snap = entry.get("snapshot") or {}
    warnings = []
    planning = snap.get("planning") or {}
    _planning_warnings(planning, warnings)
    restored = ProjectDocument(
        project=_project_from_planning(planning, "version snapshot"),
        metadata=dict(doc.metadata),
        bench_design=copy.deepcopy(snap.get("bench_design") or {}),
        pit_design=copy.deepcopy(snap.get("pit_design") or {}),
        digitising=_digitising_from(snap.get("digitising"), warnings),
        cad=copy.deepcopy(snap.get("cad") or {}),
        dashboard=copy.deepcopy(snap.get("dashboard") or {}),
        theme=snap.get("theme") if snap.get("theme") in THEMES else "dark",
        history=copy.deepcopy(doc.history),
        warnings=warnings + [f"Restored design version {design_version} "
                             f"({entry.get('timestamp', '?')}); not saved yet."],
        source_format=doc.source_format, path=doc.path,
        extra=copy.deepcopy(doc.extra))
    restored.metadata["design_version"] = design_version
    restored.metadata["project_name"] = restored.project.name
    return restored


# ------------------------------------------------------- autosave / recovery
def autosave_path_for(project_path):
    """Recovery file sitting next to the project file."""
    return str(project_path) + ".autosave.json"


def write_autosave(doc, project_path=None, autosave_dir=None, timestamp=None):
    """Write a recovery copy without touching history or design version.

    For an untitled project pass ``autosave_dir`` (file name comes from the
    project name). Returns the autosave path.
    """
    if project_path:
        target = autosave_path_for(project_path)
    elif autosave_dir:
        safe = "".join(c if c.isalnum() or c in "-_ " else "_"
                       for c in (doc.project.name if doc.project else "untitled")).strip()
        target = os.path.join(str(autosave_dir), (safe or "untitled") + FILE_EXTENSION + ".autosave.json")
    else:
        raise ProjectFileError("Autosave needs a project path or an autosave directory.")
    # Save a copy so the live document's metadata/history are not mutated.
    clone = copy.deepcopy(doc)
    save_document(clone, target, timestamp=timestamp, _autosave=True)
    return target


def check_recovery(project_path):
    """Recovery info dict if an autosave newer than the project exists.

    Newer is judged by the embedded ``modified`` timestamps (file mtimes
    change when files are copied), falling back to mtime. Returns None
    when there is nothing worth offering. A corrupt autosave is reported
    with ``corrupt: True`` instead of raising.
    """
    auto = autosave_path_for(project_path)
    if not os.path.exists(auto):
        return None
    info = {"autosave_path": auto, "project_path": str(project_path),
            "autosave_modified": None, "project_modified": None,
            "corrupt": False}
    try:
        auto_doc = load_document(auto)
        info["autosave_modified"] = auto_doc.metadata.get("modified")
        info["project_name"] = auto_doc.project.name
        info["design_version"] = auto_doc.design_version
    except ProjectFileError as exc:
        info.update(corrupt=True, error=str(exc))
        return info
    if not os.path.exists(project_path):
        return info                     # original gone: definitely offer
    try:
        info["project_modified"] = load_document(project_path).metadata.get("modified")
    except ProjectFileError:
        return info                     # original unreadable: offer recovery
    a, p = _parse_iso(info["autosave_modified"]), _parse_iso(info["project_modified"])
    if a and p:
        return info if a > p else None
    return info if os.path.getmtime(auto) > os.path.getmtime(project_path) else None


def load_recovery(project_path):
    """Load the autosave document for ``project_path`` (path reset to original)."""
    doc = load_document(autosave_path_for(project_path))
    doc.path = str(project_path)
    doc.metadata.pop("autosave", None)
    doc.warnings.append("Recovered from autosave; not saved yet.")
    return doc


def clear_autosave(project_path):
    """Remove the recovery file (after a normal save / user discards it)."""
    try:
        os.unlink(autosave_path_for(project_path))
        return True
    except OSError:
        return False
