"""Tests for cad_dxf (MinePlan V8.1 CAD DXF import/export + layers).

Note on evidence: opening the exported file in real AutoCAD cannot be
verified on this Linux VM.  These tests verify strict R12 structure and an
exact write -> read round-trip through the module's own parser, plus
parsing of a hand-written DXF in the style other CAD programs produce.
"""
import math

import pytest

import cad_dxf as cad


def sample_drawing():
    d = cad.CadDrawing(units="m")
    d.add_polyline([(0, 0, 100), (100.5, 0, 100), (100.5, 50.25, 95.5),
                    (0, 50.25, 95.5)], closed=True, layer="PIT-CREST")
    d.add_line((0, 0, 90), (100.5, 50.25, 90), layer="HAUL-ROAD", color=3)
    d.add_point((10.125, 20.5, 101.75), layer="SURVEY-POINTS")
    d.add_text((5, 55, 100), "BENCH 1 - RL 100", height=3.5, rotation=15,
               layer="LABELS")
    d.add_circle((50, 25, 98), 12.5, layer="DRAINAGE")
    d.add_arc((50, 25, 98), 20, 30, 210, layer="BENCHES")
    return d


# --------------------------------------------------------------- round-trip
def test_round_trip_exact_geometry_layers_colours():
    d = sample_drawing()
    d.set_visibility("CONTOURS", False)
    d.set_frozen("TOPOGRAPHY", True)
    d.set_locked("DIMENSIONS", True)
    d.set_layer_color("PIT-TOE", 9)

    text = d.to_dxf_string()
    assert "AC1009" in text                      # R12
    back = cad.parse_dxf(text)

    assert back.units == "m"
    assert [e.kind for e in back.entities] == \
        ["POLYLINE", "LINE", "POINT", "TEXT", "CIRCLE", "ARC"]
    crest, road, pt, label, pond, arc = back.entities
    assert crest.points == [(0.0, 0.0, 100.0), (100.5, 0.0, 100.0),
                            (100.5, 50.25, 95.5), (0.0, 50.25, 95.5)]
    assert crest.closed is True and crest.layer == "PIT-CREST"
    assert road.start == (0.0, 0.0, 90.0) and road.end == (100.5, 50.25, 90.0)
    assert road.color == 3                       # entity colour override
    assert crest.color is None                   # BYLAYER preserved
    assert pt.position == (10.125, 20.5, 101.75)
    assert label.text == "BENCH 1 - RL 100"
    assert label.height == 3.5 and label.rotation == 15.0
    assert pond.center == (50.0, 25.0, 98.0) and pond.radius == 12.5
    assert arc.radius == 20.0 and arc.start_angle == 30.0
    assert arc.end_angle == 210.0

    # Layer table preserved: colour, off, frozen, locked.
    assert set(back.layers) == set(d.layers)
    assert back.layers["PIT-CREST"].color == 1
    assert back.layers["PIT-TOE"].color == 9
    assert back.layers["CONTOURS"].visible is False
    assert back.layers["CONTOURS"].color == 34   # sign stripped, colour kept
    assert back.layers["TOPOGRAPHY"].frozen is True
    assert back.layers["DIMENSIONS"].locked is True
    assert back.import_warnings == [] and back.skipped_entities == {}


def test_layer_off_and_frozen_group_codes_in_file():
    d = cad.CadDrawing()
    d.set_visibility("CONTOURS", False)          # colour 34 -> written -34
    d.set_frozen("TOPOGRAPHY", True)             # group 70 flag bit 1
    lines = d.to_dxf_string().splitlines()
    pairs = list(zip(lines[0::2], lines[1::2]))

    def layer_entry(name):
        for i, (code, value) in enumerate(pairs):
            if code == "0" and value == "LAYER" and pairs[i + 1] == ("2", name):
                return dict(pairs[i + 2:i + 6])
        raise AssertionError(f"layer {name} not in DXF")

    assert layer_entry("CONTOURS")["62"] == "-34"     # off = negative colour
    assert layer_entry("TOPOGRAPHY")["70"] == "1"     # frozen flag
    assert layer_entry("PIT-CREST")["62"] == "1"
    assert layer_entry("PIT-CREST")["70"] == "0"


def test_header_extents_and_units_comment():
    d = sample_drawing()
    text = d.to_dxf_string()
    assert "$EXTMIN" in text and "$EXTMAX" in text
    assert "MinePlan units: m" in text           # R12 has no $INSUNITS
    assert cad.parse_dxf(text).bounds() == pytest.approx(d.bounds())


def test_write_and_read_file(tmp_path):
    path = tmp_path / "pit.dxf"
    warnings = sample_drawing().save_dxf(path)
    assert warnings == []
    back = cad.CadDrawing.load_dxf(path)
    assert len(back.entities) == 6
    assert back.entities[0].points[1] == (100.5, 0.0, 100.0)


def test_standard_layers_present_with_colours():
    d = cad.CadDrawing()
    for name in ("SURVEY-POINTS", "CONTOURS", "PIT-CREST", "PIT-TOE",
                 "BENCHES", "HAUL-ROAD", "DRAINAGE", "DIMENSIONS", "LABELS",
                 "TOPOGRAPHY", "STRINGS", "0"):
        assert name in d.layers
        assert 1 <= d.layers[name].color <= 255
        assert d.layers[name].visible is True


# ------------------------------------------------------- hand-written import
HAND_DXF = """  0
SECTION
  2
HEADER
  9
$ACADVER
  1
AC1015
  9
$INSUNITS
 70
6
  0
ENDSEC
  0
SECTION
  2
TABLES
  0
TABLE
  2
LAYER
 70
2
  0
LAYER
  2
CREST
 70
0
 62
1
  6
CONTINUOUS
  0
LAYER
  2
OLD-TOPO
 70
1
 62
-3
  6
CONTINUOUS
  0
ENDTAB
  0
ENDSEC
  0
SECTION
  2
ENTITIES
  0
LINE
  8
CREST
 62
5
 10
0.0
 20
0.0
 30
100.0
 11
30.0
 21
40.0
 31
100.0
  0
LWPOLYLINE
  8
CREST
 90
3
 70
1
 38
95.0
 10
0.0
 20
0.0
 10
10.0
 20
0.0
 10
10.0
 20
10.0
  0
POINT
  8
OLD-TOPO
 10
7.0
 20
8.0
 30
99.0
  0
TEXT
  8
CREST
 10
1.0
 20
2.0
 40
2.5
  1
RL 100
  0
CIRCLE
  8
CREST
 10
50.0
 20
50.0
 40
15.0
  0
ARC
  8
CREST
 10
50.0
 20
50.0
 40
25.0
 50
0.0
 51
90.0
  0
SPLINE
  8
CREST
 70
8
  0
HATCH
  8
CREST
  2
SOLID
  0
ENDSEC
  0
EOF
"""


def test_import_hand_written_dxf():
    d = cad.parse_dxf(HAND_DXF)
    assert d.units == "m"                        # from $INSUNITS = 6
    assert [e.kind for e in d.entities] == \
        ["LINE", "POLYLINE", "POINT", "TEXT", "CIRCLE", "ARC"]
    line, lw, pt, label, circle, arc = d.entities
    assert line.length == pytest.approx(50.0)    # 30-40-50 triangle
    assert line.color == 5
    assert lw.closed is True
    assert lw.points == [(0.0, 0.0, 95.0), (10.0, 0.0, 95.0), (10.0, 10.0, 95.0)]
    assert pt.position == (7.0, 8.0, 99.0)
    assert label.text == "RL 100" and label.height == 2.5
    assert circle.radius == 15.0 and arc.end_angle == 90.0
    # Layers preserved incl. frozen + off.
    assert d.layers["CREST"].color == 1
    assert d.layers["OLD-TOPO"].frozen is True
    assert d.layers["OLD-TOPO"].visible is False
    assert d.layers["OLD-TOPO"].color == 3
    # Unknown entities skipped and counted, not fatal.
    assert d.skipped_entities == {"SPLINE": 1, "HATCH": 1}


def test_import_mtext_and_undefined_layer():
    text = HAND_DXF.replace("TEXT", "MTEXT").replace(
        "RL 100", "{\\fArial;RL} 100\\Pcrest")
    text = text.replace("  8\nCREST\n 10\n7.0", "  8\nCREST\n 10\n7.0")
    d = cad.parse_dxf(text)
    label = [e for e in d.entities if e.kind == "TEXT"][0]
    assert "RL" in label.text and "crest" in label.text
    assert "\\" not in label.text and "{" not in label.text


@pytest.mark.parametrize("bad, fragment", [
    ("", "empty"),
    ("hello\nworld\n", "group code"),
    ("0\nSECTION\n2\nHEADER\n0\nENDSEC\n0\nEOF\nextra\n", "odd number"),
    ("AutoCAD Binary DXF\x1a\x00rest", "binary DXF"),
    ("0\nFOO\n0\nEOF\n", "no SECTION"),
])
def test_invalid_dxf_clear_error(bad, fragment):
    with pytest.raises(cad.DxfParseError) as exc:
        cad.parse_dxf(bad)
    assert fragment in str(exc.value)


def test_missing_file_error(tmp_path):
    with pytest.raises(FileNotFoundError):
        cad.read_dxf(tmp_path / "nope.dxf")


# ------------------------------------------------------------------ layers
def test_layer_management_api():
    d = cad.CadDrawing()
    d.add_polyline([(0, 0), (10, 0)], layer="PIT-CREST")
    d.add_layer("WASTE-DUMP", color=42)
    assert d.layers["WASTE-DUMP"].color == 42
    with pytest.raises(ValueError):
        d.add_layer("WASTE-DUMP")                # duplicate
    with pytest.raises(ValueError):
        d.add_layer("BAD/NAME")                  # AutoCAD-illegal character
    with pytest.raises(ValueError):
        d.add_layer("X", color=999)

    d.rename_layer("PIT-CREST", "CREST-2026")
    assert "CREST-2026" in d.layers and "PIT-CREST" not in d.layers
    assert d.entities[0].layer == "CREST-2026"   # entities follow the rename
    with pytest.raises(ValueError):
        d.rename_layer("0", "ZERO")              # AutoCAD rule
    with pytest.raises(ValueError):
        d.remove_layer("CREST-2026")             # still has entities
    d.remove_layer("CREST-2026", delete_entities=True)
    assert len(d.entities) == 0

    d.add_point((1, 1), layer="SURVEY-POINTS")
    d.add_point((2, 2), layer="SURVEY-POINTS")
    d.add_point((3, 3), layer="TOPOGRAPHY")
    assert len(d.entities_by_layer("SURVEY-POINTS")) == 2
    d.set_visibility("TOPOGRAPHY", False)
    assert len(d.visible_entities()) == 2
    d.set_visibility("TOPOGRAPHY", True)
    d.set_frozen("TOPOGRAPHY", True)
    assert len(d.visible_entities()) == 2        # frozen also not drawn


# ------------------------------------------------------- selection / editing
def test_selection_by_id_box_and_layer():
    d = cad.CadDrawing()
    a = d.add_polyline([(0, 0), (10, 0), (10, 10)], layer="PIT-CREST")
    b = d.add_point((50, 50), layer="SURVEY-POINTS")
    c = d.add_circle((5, 5), 2, layer="DRAINAGE")

    d.select_by_id(b.id)
    assert [e.id for e in d.selected_entities()] == [b.id]
    d.select([a.id], additive=True)
    assert {e.id for e in d.selected_entities()} == {a.id, b.id}
    d.deselect([b.id])
    assert [e.id for e in d.selected_entities()] == [a.id]

    # Crossing box catches the polyline and circle, not the far point.
    picked = d.select_by_box(-1, -1, 6, 6, mode="intersect")
    assert {e.id for e in picked} == {a.id, c.id}
    # Window box requires full containment: only the circle fits.
    picked = d.select_by_box(-1, -1, 8, 8, mode="contain")
    assert [e.id for e in picked] == [c.id]
    # Reversed corners are normalised.
    picked = d.select_by_box(8, 8, -1, -1, mode="contain")
    assert [e.id for e in picked] == [c.id]

    d.select_by_layer("SURVEY-POINTS")
    assert [e.id for e in d.selected_entities()] == [b.id]
    d.clear_selection()
    assert d.selected_entities() == []
    with pytest.raises(KeyError):
        d.select_by_id(9999)


def test_object_editing_move_and_grips():
    d = cad.CadDrawing()
    line = d.add_line((0, 0, 10), (10, 0, 10))
    d.move_entity(line.id, 5, -2, 1)
    assert line.start == (5.0, -2.0, 11.0) and line.end == (15.0, -2.0, 11.0)

    d.edit_entity_point(line.id, 1, (20, 5, 12))     # drag end grip
    assert line.end == (20.0, 5.0, 12.0)
    with pytest.raises(IndexError):
        d.edit_entity_point(line.id, 7, (0, 0))

    poly = d.add_polyline([(0, 0), (10, 0), (10, 10)], closed=True)
    d.insert_polyline_point(poly.id, 1, (5, -3))
    assert poly.points[1] == (5.0, -3.0, 0.0) and len(poly.points) == 4
    d.delete_polyline_point(poly.id, 1)
    assert len(poly.points) == 3

    d.select([line.id, poly.id])
    d.move_selected(100, 0)
    assert line.start[0] == 105.0 and poly.points[0][0] == 100.0
    d.delete_selected()
    assert len(d.entities) == 0 and d.selection == set()

    e = d.add_circle((0, 0), 5)
    d.set_entity_layer(e.id, "DRAINAGE")
    d.set_entity_color(e.id, 1)
    assert e.layer == "DRAINAGE" and e.color == 1


# ---------------------------------------------------------------- undo/redo
def test_undo_redo_sequence():
    d = cad.CadDrawing()
    assert d.undo() is False and d.redo() is False
    a = d.add_line((0, 0), (10, 0))
    b = d.add_point((5, 5))
    d.move_entity(a.id, 0, 10)
    d.set_visibility("CONTOURS", False)
    assert len(d.entities) == 2

    assert d.undo() is True                      # visibility back
    assert d.layers["CONTOURS"].visible is True
    assert d.undo() is True                      # move undone
    assert d.get_entity(a.id).start == (0.0, 0.0, 0.0)
    assert d.undo() is True                      # point removed
    assert [e.id for e in d.entities] == [a.id]
    assert d.can_redo is True

    assert d.redo() is True                      # point back, same id
    assert {e.id for e in d.entities} == {a.id, b.id}
    assert d.redo() is True                      # move re-applied
    assert d.get_entity(a.id).start == (0.0, 10.0, 0.0)

    d.undo()
    d.add_circle((0, 0), 3)                      # new edit clears redo
    assert d.can_redo is False

    while d.undo():
        pass
    assert len(d.entities) == 0


def test_transaction_is_one_undo_step_and_rolls_back():
    d = cad.CadDrawing()
    with d.transaction("Import strings"):
        for i in range(5):
            d.add_polyline([(i, 0), (i, 10)])
    assert len(d.entities) == 5
    d.undo()
    assert len(d.entities) == 0                  # all five in one step
    d.redo()
    assert len(d.entities) == 5

    with pytest.raises(RuntimeError):
        with d.transaction("Bad batch"):
            d.add_point((1, 1))
            raise RuntimeError("boom")
    assert len(d.entities) == 5                  # rolled back


# ----------------------------------------------------------------- snapping
def test_grid_snap():
    assert cad.snap_to_grid((12.3, 7.6, 99), 5) == (10.0, 10.0, 99.0)
    assert cad.snap_to_grid((12.3, 7.6), (5, 2)) == (10.0, 8.0, 0.0)
    assert cad.snap_to_grid((12.3, 7.6), 0) == (12.3, 7.6, 0.0)
    assert cad.snap_to_grid((13, 3), 5, origin=(1, 1)) == (11.0, 1.0, 0.0)
    with pytest.raises(ValueError):
        cad.snap_to_grid((0, 0), -5)


def test_object_snap_endpoint_midpoint_centre():
    d = cad.CadDrawing()
    line = d.add_line((0, 0, 100), (100, 0, 100))
    pond = d.add_circle((50, 80, 95), 10, layer="DRAINAGE")

    hit = cad.object_snap(d, (2, 1), tolerance=5)
    assert hit.snap_type == "endpoint" and hit.point == (0.0, 0.0, 100.0)
    assert hit.entity_id == line.id

    hit = cad.object_snap(d, (51, 2), tolerance=5)
    assert hit.snap_type == "midpoint" and hit.point == (50.0, 0.0, 100.0)

    hit = cad.object_snap(d, (49, 81), tolerance=5)
    assert hit.snap_type == "centre" and hit.point == (50.0, 80.0, 95.0)
    assert hit.entity_id == pond.id

    assert cad.object_snap(d, (500, 500), tolerance=5) is None
    # Mode filter: endpoints only -> midpoint location does not snap.
    assert cad.object_snap(d, (51, 2), tolerance=5,
                           modes=("endpoint",)) is None
    # Hidden layer entities do not snap.
    d.set_visibility("DRAINAGE", False)
    assert cad.object_snap(d, (49, 81), tolerance=5) is None
    assert cad.object_snap(d, (49, 81), tolerance=5,
                           only_visible=False) is not None


def test_combined_snap_object_beats_grid():
    d = cad.CadDrawing()
    d.add_line((3, 3), (103, 3))
    hit = cad.snap_point(d, (4, 4), grid_spacing=10, tolerance=5)
    assert hit.snap_type == "endpoint" and hit.point == (3.0, 3.0, 0.0)
    hit = cad.snap_point(d, (44, 46), grid_spacing=10, tolerance=2)
    assert hit.snap_type == "grid" and hit.point == (40.0, 50.0, 0.0)
    hit = cad.snap_point(d, (44, 46))
    assert hit.snap_type == "none" and hit.point == (44.0, 46.0, 0.0)


def test_pick_entity_for_click_selection():
    d = cad.CadDrawing()
    road = d.add_line((0, 0), (100, 0), layer="HAUL-ROAD")
    d.add_point((50, 40))
    hit = cad.pick_entity(d, (50, 1.5), tolerance=3)
    assert hit[0].id == road.id and hit[1] == pytest.approx(1.5)
    assert cad.pick_entity(d, (50, 20), tolerance=3) is None


# -------------------------------------------------------------- measurement
def test_measurement_known_shapes():
    assert cad.distance((0, 0, 0), (3, 4, 12)) == pytest.approx(13.0)
    assert cad.distance_2d((0, 0), (3, 4)) == pytest.approx(5.0)

    rect = [(0, 0), (100, 0), (100, 50), (0, 50)]
    assert cad.polygon_area(rect) == pytest.approx(5000.0)       # CCW +
    assert cad.polygon_area(list(reversed(rect))) == pytest.approx(-5000.0)
    assert cad.polygon_area_abs(rect) == pytest.approx(5000.0)
    assert cad.polygon_perimeter(rect) == pytest.approx(300.0)
    assert cad.polygon_centroid(rect) == pytest.approx((50.0, 25.0))

    tri = [(0, 0), (30, 0), (0, 40)]
    assert cad.polygon_area_abs(tri) == pytest.approx(600.0)
    assert cad.polyline_length(tri) == pytest.approx(80.0)  # 30 + 50
    assert cad.polyline_length(tri, closed=True) == pytest.approx(120.0)

    assert cad.angle_between_deg((10, 0), (0, 0), (0, 10)) == pytest.approx(90)
    assert cad.angle_between_deg((10, 0), (0, 0), (-10, 0)) == pytest.approx(180)
    assert cad.line_angle_deg((0, 0), (0, 5)) == pytest.approx(90)
    assert cad.azimuth_deg((0, 0), (0, 5)) == pytest.approx(0)    # north
    assert cad.azimuth_deg((0, 0), (5, 0)) == pytest.approx(90)   # east
    with pytest.raises(ValueError):
        cad.angle_between_deg((0, 0), (0, 0), (1, 1))


def test_entity_length_and_area():
    d = cad.CadDrawing()
    crest = d.add_polyline([(0, 0), (100, 0), (100, 50), (0, 50)],
                           closed=True, layer="PIT-CREST")
    assert cad.entity_length(crest) == pytest.approx(300.0)
    assert cad.entity_area(crest) == pytest.approx(5000.0)
    pond = d.add_circle((0, 0), 10)
    assert cad.entity_length(pond) == pytest.approx(20 * math.pi)
    assert cad.entity_area(pond) == pytest.approx(100 * math.pi)
    arc = d.add_arc((0, 0), 10, 0, 90)
    assert cad.entity_length(arc) == pytest.approx(5 * math.pi)


# --------------------------------------------------------------- validation
def test_export_validation_blocks_non_finite(tmp_path):
    d = cad.CadDrawing()
    d.add_entity(cad.CadPoint((float("inf"), 0, 0)))
    result = d.validate()
    assert not result.ok
    assert any("non-finite" in e for e in result.errors)
    path = tmp_path / "bad.dxf"
    path.write_text("previous content")
    with pytest.raises(cad.DxfValidationError):
        d.save_dxf(path)
    assert path.read_text() == "previous content"   # file untouched


def test_export_validation_empty_drawing_warns_but_writes(tmp_path):
    d = cad.CadDrawing()
    result = d.validate()
    assert result.ok
    assert any("no entities" in w for w in result.warnings)
    path = tmp_path / "empty.dxf"
    warnings = d.save_dxf(path)
    assert warnings
    back = cad.read_dxf(path)
    assert back.entities == [] and "PIT-CREST" in back.layers


def test_bounds_and_summary():
    d = sample_drawing()
    assert d.bounds()[:3] == pytest.approx((0.0, 0.0, 90.0))
    assert d.extents == d.bounds()
    s = d.summary()
    assert s["entities"] == 6 and s["by_type"]["POLYLINE"] == 1
    assert s["by_layer"]["PIT-CREST"] == 1 and s["units"] == "m"
    assert cad.CadDrawing().bounds() is None
