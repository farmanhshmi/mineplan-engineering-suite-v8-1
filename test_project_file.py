"""Tests for project_file.py (MinePlan V8.1 project management engine).

Run:  python -m pytest test_project_file.py -q
  or: python test_project_file.py
planning_core is imported from ../v8 (the existing source), per task spec.
"""
import json
import os
import sys
import tempfile
import unittest
from dataclasses import asdict
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "v8"))   # planning_core from v8

import planning_core as pc          # noqa: E402
import project_file as pf           # noqa: E402

BENCH = {"bench_height_m": 5.0, "face_angle_deg": 65.0, "berm_width_m": 5.0,
         "benches": 7, "pit_bottom_width_m": 40.0, "surface_elev_m": 100.0}
PIT = {"shape": "oval", "length_m": 260.0, "width_m": 170.0, "depth_m": 35.0}
STRINGS = [{"name": "CREST1", "z": 100.0, "closed": True,
            "points": [[0.0, 0.0], [100.0, 0.0], [100.0, 50.0, 99.5]]},
           {"name": "ROAD", "z": 95.0, "closed": False,
            "points": [[0.0, 0.0], [10.0, 20.0]]}]
CAD = {"layers": {"Grid": True, "Drawing strings": True, "Labels": False},
       "entities": [{"layer": "CREST", "type": "polyline"},
                    {"layer": "CREST", "type": "polyline"},
                    {"layer": "RAMP", "type": "line"}],
       "snap_grid_m": 5.0, "string_z_m": 100.0, "view": "2D plan", "tool": "Polygon"}


def make_doc():
    return pf.new_document(pc.sample_project(), author="Farman", theme="light",
                           bench_design=dict(BENCH), pit_design=dict(PIT),
                           digitising=json.loads(json.dumps(STRINGS)),
                           cad=json.loads(json.dumps(CAD)),
                           dashboard={"calculated": True, "cards": ["npv_usd"]})


class ProjectFileTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="mineplan_test_")
        self.path = os.path.join(self.dir, "sample.mineplan.json")

    # ---------------------------------------------------------- round-trip
    def test_save_load_round_trip_exact(self):
        doc = make_doc()
        info = pf.save_document(doc, self.path, change_note="first save")
        self.assertEqual(info["design_version"], 1)
        loaded = pf.load_document(self.path)
        self.assertEqual(loaded.source_format, "mineplan")
        self.assertEqual(loaded.warnings, [])
        # planning data exact, field for field
        self.assertEqual(asdict(loaded.project), asdict(doc.project))
        self.assertEqual(loaded.project.blocks[1].gold_mg,
                         doc.project.blocks[1].gold_mg)
        self.assertEqual(loaded.project.settings.price_oz, 4000.0)
        self.assertEqual(loaded.bench_design, BENCH)
        self.assertEqual(loaded.pit_design, PIT)
        self.assertEqual(loaded.digitising, STRINGS)
        self.assertEqual(loaded.cad, CAD)
        self.assertEqual(loaded.dashboard, {"calculated": True, "cards": ["npv_usd"]})
        self.assertEqual(loaded.theme, "light")
        meta = loaded.metadata
        self.assertEqual(meta["project_name"], "Sample placer project")
        self.assertEqual(meta["author"], "Farman")
        self.assertEqual(meta["app_version"], pf.APP_VERSION)
        self.assertTrue(meta["created"] and meta["modified"])
        summary = pf.cad_summary(loaded)
        self.assertEqual(summary["entity_count"], 3)
        self.assertEqual(summary["entities_per_layer"], {"CREST": 2, "RAMP": 1})
        self.assertEqual(summary["digitising_points"], 5)

    def test_save_as_fresh_history_keeps_version(self):
        doc = make_doc()
        pf.save_document(doc, self.path, increment_design_version=False)
        doc.project.settings.price_oz = 4100.0
        pf.save_document(doc, self.path, increment_design_version=True)
        other = os.path.join(self.dir, "copy.mineplan.json")
        info = pf.save_as_document(doc, other)
        self.assertEqual(info["design_version"], 2)
        self.assertEqual(info["history_entries"], 1)
        self.assertEqual(pf.load_document(other).project.settings.price_oz, 4100.0)
        self.assertEqual(len(pf.list_versions(self.path)), 2)   # original intact

    # ------------------------------------------------------ version history
    def test_version_history_increment_and_restore(self):
        doc = make_doc()
        pf.save_document(doc, self.path, change_note="v1 base",
                         timestamp="2026-12-21T10:00:00Z")
        doc.project.settings.price_oz = 4500.0
        doc.project.blocks[0].thickness_m = 2.5
        info = pf.save_document(doc, self.path, change_note="price up",
                                increment_design_version=True,
                                timestamp="2026-12-21T11:00:00Z")
        self.assertEqual(info["design_version"], 2)
        versions = pf.list_versions(self.path)
        self.assertEqual([v["design_version"] for v in versions], [1, 2])
        self.assertEqual(versions[1]["change_note"], "price up")

        restored = pf.restore_version(self.path, 1)
        self.assertEqual(restored.project.settings.price_oz, 4000.0)
        self.assertEqual(restored.project.blocks[0].thickness_m, 2.0)
        self.assertEqual(restored.design_version, 1)
        self.assertEqual(len(restored.history), 2)      # newer version kept
        # file on disk still holds v2 until the user saves the restore
        self.assertEqual(pf.load_document(self.path).project.settings.price_oz, 4500.0)
        with self.assertRaises(pf.ProjectFileError):
            pf.restore_version(self.path, 99)

    def test_history_pruned_to_limit(self):
        doc = make_doc()
        for i in range(6):
            doc.project.settings.price_oz = 4000.0 + i
            pf.save_document(doc, self.path, increment_design_version=True,
                             max_snapshots=3,
                             timestamp=f"2026-12-21T1{i}:00:00Z")
        versions = pf.list_versions(self.path)
        self.assertEqual(len(versions), 3)
        self.assertEqual(versions[-1]["design_version"], 6)   # newest kept
        self.assertEqual(pf.restore_version(self.path, 6).project.settings.price_oz,
                         4005.0)

    def test_history_preserved_when_gui_rebuilds_document(self):
        doc = make_doc()
        pf.save_document(doc, self.path, change_note="first")
        fresh = make_doc()                       # GUI rebuilt doc from project
        fresh.project.settings.price_oz = 4200.0
        pf.save_document(fresh, self.path, change_note="second")
        self.assertEqual([v["change_note"] for v in pf.list_versions(self.path)],
                         ["first", "second"])

    # --------------------------------------------------- backward compat
    def test_legacy_v7_json_loads_and_migrates_without_data_loss(self):
        legacy = os.path.join(self.dir, "old_project.json")
        original = pc.sample_project()
        pc.save_project(original, legacy)        # exact V7/V8 writer
        loaded = pf.load_document(legacy)
        self.assertEqual(loaded.source_format, "legacy_json")
        self.assertEqual(asdict(loaded.project), asdict(original))
        self.assertTrue(any("legacy" in w for w in loaded.warnings))

        info = pf.migrate_file(legacy, self.path, author="Farman")
        self.assertEqual(info["design_version"], 1)
        migrated = pf.load_document(self.path)
        self.assertEqual(asdict(migrated.project), asdict(original))
        self.assertIn("legacy_json", migrated.metadata["migrated_from"])
        # original legacy file untouched and still loads with old code
        self.assertEqual(asdict(pc.load_project(legacy)), asdict(original))
        with self.assertRaises(pf.ProjectFileError):
            pf.migrate_file(legacy, legacy)

    def test_legacy_sqlite_db_loads_and_migrates(self):
        legacy = os.path.join(self.dir, "old_project.db")
        original = pc.sample_project()
        pc.save_project(original, legacy)
        loaded = pf.load_document(legacy)
        self.assertEqual(loaded.source_format, "legacy_sqlite")
        self.assertEqual(asdict(loaded.project), asdict(original))
        pf.migrate_file(legacy, self.path)
        self.assertEqual(asdict(pf.load_document(self.path).project),
                         asdict(original))

    # ---------------------------------------------------------- validation
    def test_corrupt_json_clear_error_no_crash(self):
        with open(self.path, "w") as fh:
            fh.write('{"format": "mineplan-project", "planning": {"blocks": [')
        with self.assertRaises(pf.ProjectFileError) as ctx:
            pf.load_document(self.path)
        self.assertIn("corrupt", str(ctx.exception))
        with open(self.path, "w") as fh:
            fh.write("")
        with self.assertRaises(pf.ProjectFileError):
            pf.load_document(self.path)
        with open(self.path, "w") as fh:
            fh.write('{"hello": "world"}')
        with self.assertRaises(pf.ProjectFileError):
            pf.load_document(self.path)
        with self.assertRaises(pf.ProjectFileError):
            pf.load_document(os.path.join(self.dir, "missing.mineplan.json"))

    def test_missing_and_unknown_fields_warn_and_default(self):
        data = {"format": pf.FORMAT, "format_version": 1,
                "future_feature": {"x": 1},                 # unknown top-level
                "planning": {"name": "Partial", "mystery": 5,
                             "settings": {"price_oz": 3000.0, "bogus": 1},
                             "blocks": [{"pit": "P1", "panel": 1, "stage": "PAY",
                                         "area_m2": 500.0, "thickness_m": 2.0,
                                         "surprise": True}]},
                "theme": "neon"}
        with open(self.path, "w") as fh:
            json.dump(data, fh)
        loaded = pf.load_document(self.path)
        self.assertEqual(loaded.project.name, "Partial")
        self.assertEqual(loaded.project.settings.price_oz, 3000.0)
        self.assertEqual(loaded.project.settings.feed_m3h, 100.0)   # default
        self.assertEqual(loaded.theme, "dark")                      # default
        self.assertEqual(loaded.bench_design, {})
        joined = " | ".join(loaded.warnings)
        for word in ("future_feature", "mystery", "bogus", "surprise", "neon",
                     "Metadata missing"):
            self.assertIn(word, joined)
        # unknown top-level field survives a re-save (no silent data loss)
        pf.save_document(loaded, self.path)
        with open(self.path) as fh:
            self.assertEqual(json.load(fh)["future_feature"], {"x": 1})

    def test_numeric_sanity_warnings(self):
        doc = make_doc()
        doc.project.blocks[0].volume = -500.0
        doc.project.blocks[1].density = 0.0
        doc.project.blocks[2].clay_pct = 140.0
        doc.project.settings.discount_pct = 150.0
        doc.bench_design["face_angle_deg"] = 95.0
        pf.save_document(doc, self.path)
        joined = " | ".join(pf.load_document(self.path).warnings)
        for word in ("negative volume", "density", "clay_pct",
                     "discount_pct", "face_angle_deg"):
            self.assertIn(word, joined)

    def test_non_serialisable_data_clear_error(self):
        doc = make_doc()
        doc.dashboard = {"bad": object()}
        with self.assertRaises(pf.ProjectFileError):
            pf.save_document(doc, self.path)
        self.assertFalse(os.path.exists(self.path))

    # ------------------------------------------------- autosave / recovery
    def test_autosave_recovery_detection_and_clear(self):
        doc = make_doc()
        pf.save_document(doc, self.path, timestamp="2026-12-21T10:00:00Z")
        self.assertIsNone(pf.check_recovery(self.path))

        doc.project.settings.price_oz = 9999.0      # unsaved edit, then "crash"
        auto = pf.write_autosave(doc, self.path, timestamp="2026-12-21T10:05:00Z")
        self.assertTrue(os.path.exists(auto))
        self.assertEqual(doc.metadata["modified"], "2026-12-21T10:00:00Z")
        self.assertEqual(len(doc.history), 1)        # autosave adds no version

        info = pf.check_recovery(self.path)
        self.assertIsNotNone(info)
        self.assertEqual(info["autosave_path"], auto)
        recovered = pf.load_recovery(self.path)
        self.assertEqual(recovered.project.settings.price_oz, 9999.0)
        self.assertEqual(recovered.path, self.path)

        # normal save clears the recovery file
        pf.save_document(recovered, self.path, timestamp="2026-12-21T10:10:00Z")
        self.assertFalse(os.path.exists(auto))
        self.assertIsNone(pf.check_recovery(self.path))

    def test_stale_autosave_not_offered(self):
        doc = make_doc()
        pf.write_autosave(doc, self.path, timestamp="2026-12-21T09:00:00Z")
        # project saved later than the autosave (autosave manually recreated
        # afterwards to simulate a leftover): must not be offered
        pf.save_document(doc, self.path, timestamp="2026-12-21T10:00:00Z")
        pf.write_autosave(doc, self.path, timestamp="2026-12-21T09:30:00Z")
        self.assertIsNone(pf.check_recovery(self.path))
        self.assertTrue(pf.clear_autosave(self.path))

    def test_autosave_untitled_and_missing_original(self):
        doc = make_doc()
        auto = pf.write_autosave(doc, autosave_dir=self.dir)
        self.assertTrue(os.path.exists(auto))
        # original deleted but autosave remains -> recovery offered
        pf.save_document(doc, self.path, timestamp="2026-12-21T10:00:00Z")
        pf.write_autosave(doc, self.path, timestamp="2026-12-21T10:01:00Z")
        os.unlink(self.path)
        self.assertIsNotNone(pf.check_recovery(self.path))

    # ------------------------------------------------------------ atomicity
    def test_atomic_write_failure_keeps_original(self):
        doc = make_doc()
        pf.save_document(doc, self.path)
        with open(self.path) as fh:
            before = fh.read()
        doc.project.settings.price_oz = 1.0
        with mock.patch("project_file.os.replace",
                        side_effect=OSError("simulated crash")):
            with self.assertRaises(OSError):
                pf.save_document(doc, self.path)
        with open(self.path) as fh:
            self.assertEqual(fh.read(), before)      # original untouched
        leftovers = [f for f in os.listdir(self.dir) if f.endswith(".tmp")]
        self.assertEqual(leftovers, [])              # temp cleaned up

    def test_leftover_temp_file_does_not_break_load(self):
        doc = make_doc()
        pf.save_document(doc, self.path)
        with open(self.path + ".abc123.tmp", "w") as fh:
            fh.write('{"half-written garbage')
        loaded = pf.load_document(self.path)
        self.assertEqual(loaded.project.name, "Sample placer project")


if __name__ == "__main__":
    unittest.main(verbosity=2)
