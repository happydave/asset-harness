"""Tests of the prop entry writer, over every committed stage record and over changed copies of one.

Run: python3 test_write_prop_entry.py   (standard library only; nothing is written beside the samples)
"""
import contextlib
import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path

import write_prop_entry as W

FINDINGS = Path(__file__).resolve().parents[1] / "findings"
SECOND_PASS = FINDINGS / "samples-2026-10-03-game-asset-stage-second-pass"
CHAIR = SECOND_PASS / "2120_chair" / "chair.stage.json"
SAMPLES = sorted(FINDINGS.rglob("*.stage.json"))


def load(path):
    return json.loads(Path(path).read_text())


class Samples(unittest.TestCase):
    def test_every_accepted_sample_with_a_lane_record_gives_an_entry_and_no_other_does(self):
        counts = {"written": 0, "refused prop": 0, "control": 0}
        for path in SAMPLES:
            stage = load(path)
            with self.subTest(str(path.relative_to(FINDINGS))):
                if stage["result"] != "accepted":
                    counts["refused prop"] += 1
                    with self.assertRaisesRegex(W.Refused, "not accepted"):
                        W.build(path, "x")
                elif stage["control"]:
                    counts["control"] += 1
                    with self.assertRaisesRegex(W.Refused, "control"):
                        W.build(path, "x")
                else:
                    counts["written"] += 1
                    entry = W.build(path, "x")
                    self.assertEqual(entry["license_record"], stage["lane_record"]["license_record"])
                    self.assertEqual(entry["provenance"], stage["lane_record"]["provenance"])
        self.assertEqual(counts, {"written": 40, "refused prop": 24, "control": 2})

    def test_the_chairs_entry(self):
        entry = W.build(CHAIR, "prop-chair")
        self.assertEqual((entry["up_axis"], entry["metres_per_unit"]), ("+Y", 0.9144))
        # LOD0's own bounds: the collision file's and LOD1's differ
        self.assertEqual(entry["bounds"], {
            "min": [-0.3008773922920227, 0, -0.265887588262558],
            "max": [0.29881763458251953, 1.0096338987350464, 0.2604578733444214]})
        self.assertEqual(entry["budget"], {"triangles": 300, "texture_px": 512})
        self.assertEqual([(l["file"], l["triangles"]) for l in entry["lods"]],
                         [("chair_lod0.glb", 300), ("chair_lod1.glb", 192), ("chair_lod2.glb", 52)])
        self.assertEqual(entry["collision"], {"kind": "part_boxes", "file": "chair.collision.json", "triangles": 12})
        self.assertEqual(entry["category"], {"name": "chair", "class": "open frame", "governing": "horizontal", "size": 0.6})
        self.assertEqual((entry["texture_px"], entry["rebuild_arm"]), (512, "generic"))

    def test_the_committed_entries_are_what_the_writer_gives(self):
        for name in ("rug", "barrel", "chair"):
            folder = SECOND_PASS / f"2120_{name}"
            committed = load(folder / f"{name}.entry.json")
            self.assertEqual(committed, W.build(folder / f"{name}.stage.json", f"prop-{name}"))


class Refusals(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name) / "chair"
        shutil.copytree(CHAIR.parent, self.dir)
        (self.dir / "chair.entry.json").unlink()
        self.stage = self.dir / "chair.stage.json"

    def change(self, name, edit):
        doc = load(self.dir / name)
        edit(doc)
        (self.dir / name).write_text(json.dumps(doc))

    def change_glb(self, name, edit):
        data = (self.dir / name).read_bytes()
        size = int.from_bytes(data[12:16], "little")
        doc = json.loads(data[20:20 + size])
        edit(doc)
        text = json.dumps(doc).encode()
        (self.dir / name).write_bytes(data[:12] + len(text).to_bytes(4, "little") + b"JSON" + text + data[20 + size:])

    def refused(self, reason, entry_id="prop-chair"):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(W.main([str(self.stage), "--id", entry_id]), 1)
        self.assertRegex(err.getvalue(), reason)
        self.assertFalse((self.dir / "chair.entry.json").exists())

    def test_the_unchanged_copy_is_written(self):
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(W.main([str(self.stage), "--id", "prop-chair"]), 0)
        self.assertEqual(load(self.dir / "chair.entry.json"), W.build(CHAIR, "prop-chair"))

    def test_out_writes_there_and_not_beside(self):
        out = self.dir.parent / "elsewhere"
        out.mkdir()
        with contextlib.redirect_stdout(io.StringIO()):
            W.main([str(self.stage), "--id", "prop-chair", "--out", str(out)])
        self.assertTrue((out / "chair.entry.json").is_file())
        self.assertFalse((self.dir / "chair.entry.json").exists())

    def test_no_lane_record(self):
        self.change("chair.stage.json", lambda d: d.update(lane_record=None))
        self.refused("no license_record")

    def test_no_lane_provenance(self):
        self.change("chair.stage.json", lambda d: d["lane_record"].pop("provenance"))
        self.refused("no provenance")

    def test_a_missing_file(self):
        (self.dir / "chair_lod2.glb").unlink()
        self.refused("chair_lod2.glb is missing")

    def test_a_glb_whose_triangles_differ(self):
        self.change("chair.stage.json", lambda d: d["lod_triangles"].__setitem__(1, 191))
        self.refused("chair_lod1.glb has 192 triangles, and the stage recorded 191")

    def test_a_collision_mesh_whose_triangles_differ(self):
        self.change("chair.collision.json", lambda d: d.update(triangles=d["triangles"][:-3]))
        self.refused("chair.collision.json has 11 triangles, and the stage recorded 12")

    def test_a_node_with_a_transform(self):
        for key, value in (("translation", [0, 1, 0]), ("rotation", [0, 0, 0, 1]), ("scale", [2, 2, 2]), ("matrix", [1] * 16)):
            with self.subTest(key):
                shutil.copy(CHAIR.parent / "chair_lod0.glb", self.dir)
                self.change_glb("chair_lod0.glb", lambda d: d["nodes"][0].update({key: value}))
                self.refused("has a transform")

    def test_a_lod_named_and_not_counted(self):
        self.change("chair.stage.json", lambda d: d["lod_triangles"].pop())
        self.refused("names lod0, lod1, lod2 and counts 2 LODs")

    def test_a_record_with_a_key_missing(self):
        self.change("chair.stage.json", lambda d: d.pop("collision"))
        self.refused("REFUSED .*KeyError: 'collision'")

    def test_a_truncated_glb(self):
        path = self.dir / "chair_lod1.glb"
        path.write_bytes(path.read_bytes()[:200])
        self.refused("REFUSED .*JSONDecodeError")

    def test_a_folder_that_does_not_exist(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(W.main([str(self.stage), "--id", "prop-chair", "--out", str(self.dir / "no")]), 1)
        self.assertRegex(err.getvalue(), "REFUSED .*FileNotFoundError")

    def test_a_refusal_names_the_entry_an_earlier_run_left(self):
        (self.dir / "chair.entry.json").write_text("{}")
        self.change("chair.stage.json", lambda d: d.update(result="refused"))
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(W.main([str(self.stage), "--id", "prop-chair"]), 1)
        self.assertRegex(err.getvalue(), "earlier chair.entry.json is still there")

    def test_an_unknown_frame(self):
        self.change("chair.collision.json", lambda d: d.update(frame="glb (y up), metres"))
        self.refused("frame 'glb .y up., metres'")

    def test_an_entry_the_schema_refuses(self):
        self.refused("breaks the contract.*id", entry_id="Prop Chair")

    def test_an_entry_the_rules_refuse(self):
        self.change("chair.stage.json", lambda d: d["category"].update(budget=299))
        self.refused("breaks the contract: R7: LOD 0")


if __name__ == "__main__":
    unittest.main()
