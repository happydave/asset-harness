"""The set command's stages that run on `ai`: the licence gate, measuring and checking, refusing a set,
assembling, the outputs predicate's routing, the pack sidecar and the contract. Clip glbs come from
fixtures.py, standing in for Blender's output."""
import contextlib
import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import checks
import clipset
import fixtures
import gltf
import math
import records

KEYED = "asset-harness-keyed"


TABLE = {}


def entry(name, pack_id, **kw):
    e = {"name": name, "pack_id": pack_id, "source": {"kit": KEYED, "table": TABLE["path"]},
         "loop": True, "one_shot": False, "root_mode": "in_place", "grounded": True, "locomotion": True,
         "events": "contacts"}
    e.update(kw)
    return e


def report():
    return {"mapped": sorted(fixtures.target.BONES), "root_track": {"travel_m": 0.0},
            "foot_lock": {"ran": False, "frames_locked": 0}}


class SetCommand(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.work = self.dir / "work"
        self.work.mkdir()
        # a table naming every bone, which is what the fixture walk animates
        TABLE["path"] = str(self.dir / "table.json")
        Path(TABLE["path"]).write_text(json.dumps({"keys": [{"frame": 0, "bones": {b: {} for b in fixtures.target.BONES}}]}))
        self.spec = {"name": "t", "jerk_limit": 50.0,
                     "clips": [entry("walk_loop", 4), entry("run_loop", 5)]}
        for c in self.spec["clips"]:
            self.add(c["name"])
        self.kits = records.load_sources()

    def tearDown(self):
        self.tmp.cleanup()

    def add(self, name, mutate=None, record_mutate=None):
        fixtures.build_walk(self.work / f"{name}.glb", mutate, record_mutate, name=name)
        (self.work / f"{name}.report.json").write_text(json.dumps(report()))

    def test_a_passing_set_writes_every_output(self):
        def slow(ch):  # run_loop at half speed: two seconds, so its samplers differ from walk_loop's
            for bone in ch.values():
                for path, (times, values) in list(bone.items()):
                    bone[path] = ([t * 2 for t in times], values)
        self.add("run_loop", slow, lambda r: r.update(fps=15.0))
        out = clipset.finish(self.spec, self.work, self.kits, self.dir / "out")
        doc, binary = gltf.read_glb(out / "t.glb")
        self.assertEqual([a["name"] for a in doc["animations"]], ["walk_loop", "run_loop"])
        self.assertEqual([round(gltf.Animation(doc, binary, i).duration(), 6) for i in (0, 1)], [1.0, 2.0])
        self.assertEqual(checks.check_structure(out / "t.glb")["status"], "pass")
        side = json.loads((out / "t_clips.json").read_text())
        self.assertEqual(sorted(side["clips"]), ["run_loop", "walk_loop"])
        # the sidecar's record is the animation's extras
        self.assertEqual(doc["animations"][0]["extras"], side["clips"]["walk_loop"])
        pack = json.loads((out / "t_pack.json").read_text())
        self.assertEqual([(s["index"], s["id"]) for s in pack["sequences"]], [(0, 4), (1, 5)])
        self.assertAlmostEqual(pack["sequences"][0]["move_speed"], 0.4 / 0.6, places=3)
        self.assertAlmostEqual(pack["sequences"][1]["move_speed"], 0.4 / 1.2, places=3)
        self.assertEqual([s["duration"] for s in pack["sequences"]], [1000, 2000])
        self.assertIn("`run_loop`, `walk_loop`", (out / "CREDITS.md").read_text())
        entry_doc = json.loads((out / "t_entry.json").read_text())
        self.assertEqual((entry_doc["class"], entry_doc["asset"]), ("clip-set", "t.glb"))
        self.assertEqual(entry_doc["clips"], side["clips"])

    def test_one_failing_clip_refuses_the_set_and_writes_nothing(self):
        def drift(ch):
            times, values = ch["pelvis"]["translation"]
            n = len(times) - 1
            ch["pelvis"]["translation"] = (times, [(v[0], v[1], v[2] + 0.2 * math.sin(math.pi * k / n))
                                                   for k, v in enumerate(values)])
        self.add("run_loop", drift)
        with self.assertRaises(clipset.Refused) as cm:
            clipset.finish(self.spec, self.work, self.kits, self.dir / "out")
        self.assertIn("run_loop", str(cm.exception))
        self.assertIn("in_place_drift", str(cm.exception))
        self.assertFalse((self.dir / "out").exists())

    def test_the_licence_gate_runs_before_anything_is_copied(self):
        spec = dict(self.spec, clips=[entry("walk_loop", 4, source={"kit": "unrecorded", "table": "x"})])
        with mock.patch.object(clipset, "build_remote", side_effect=AssertionError("ran")) as build:
            with self.assertRaises(clipset.Refused):
                clipset.licence_gate(spec, self.kits)
            build.assert_not_called()

    def test_main_refuses_an_unrecorded_kit_without_running_blender(self):
        path = self.dir / "s.json"
        path.write_text(json.dumps(dict(self.spec, clips=[entry("walk_loop", 4, source={"kit": "unrecorded", "table": "x"})])))
        with mock.patch.object(clipset, "build_remote", side_effect=AssertionError("ran")):
            self.assertEqual(clipset.main([str(path)]), 1)

    def test_outputs_go_to_the_repository_only_when_every_clip_may_be_redistributed(self):
        repo, data = self.dir / "repo", self.dir / "data"
        with mock.patch.object(clipset, "REPO_OUT", repo), mock.patch.object(clipset, "DATA_AREA", data):
            self.assertEqual(clipset.finish(self.spec, self.work, self.kits), repo / "t")
            kits = json.loads(json.dumps(self.kits))
            kits[KEYED]["standalone_redistribution"] = False
            self.assertEqual(clipset.finish(self.spec, self.work, kits), data / "t")

    def test_a_record_that_breaks_the_contract_is_refused(self):
        real = clipset.measure

        def bad_fps(*a, **kw):
            rec = real(*a, **kw)
            rec["fps"] = "30"
            return rec
        with mock.patch.object(clipset, "measure", bad_fps):
            with self.assertRaises(clipset.Refused) as cm:
                clipset.finish(self.spec, self.work, self.kits, self.dir / "out")
        self.assertIn("contract", str(cm.exception))

    def test_an_entry_that_breaks_the_contract_reaches_no_destination(self):
        real = records.set_entry
        with mock.patch.object(records, "set_entry", lambda side: dict(real(side), id="Not A Slug")):
            with self.assertRaisesRegex(clipset.Refused, "breaks the contract"):
                clipset.finish(self.spec, self.work, self.kits, self.dir / "out")
        self.assertFalse((self.dir / "out").exists())

    def test_an_explicit_folder_in_the_repository_obeys_the_outputs_predicate(self):
        repo = self.dir / "repo"
        inside, outside = repo / "clips" / "out" / "t", self.dir / "elsewhere"
        with self.assertRaises(clipset.Refused):
            clipset.output_dir("t", False, inside, repo=repo)
        self.assertEqual(clipset.output_dir("t", False, outside, repo=repo), outside.resolve())
        self.assertEqual(clipset.output_dir("t", True, inside, repo=repo), inside.resolve())

    def test_a_set_glb_that_fails_validation_reaches_no_destination(self):
        out = self.dir / "out"
        failing = {"status": "fail", "errors": 1}
        with mock.patch.object(clipset.checks, "check_structure", side_effect=[
                {"status": "pass", "validator": "x"}, {"status": "pass", "validator": "x"}, failing]):
            with self.assertRaises(clipset.Refused):
                clipset.finish(self.spec, self.work, self.kits, out)
        self.assertFalse(out.exists())

    def test_the_target_rig_is_gated(self):
        other = self.dir / "rig.json"
        other.write_text("{}")
        with self.assertRaises(clipset.Refused) as cm:
            clipset.licence_gate(self.spec, self.kits, rig_file=other)
        self.assertIn("target", str(cm.exception))
        kits = json.loads(json.dumps(self.kits))
        del kits["mpfb2-game_engine"]
        with self.assertRaises(clipset.Refused):
            clipset.licence_gate(self.spec, kits)
        clipset.licence_gate(self.spec, self.kits)

    def test_only_a_folder_made_by_mktemp_may_be_removed(self):
        self.assertTrue(clipset.remote_folder_ok("/tmp/clips.Ab12Cd"))
        for path in ("/", "/tmp", "/tmp/clips.", "/tmp/clips.Ab12Cd/..", "/tmp/clips.Ab12Cd\n/home",
                     "~", "/home/notdave/tmp/clips.Ab12Cd", "/tmp/clips.Ab12Cd /home"):
            self.assertFalse(clipset.remote_folder_ok(path), path)

    def test_required_bones_come_from_the_map(self):
        c = {"source": {"map": "maps/ual_to_game_engine.json"}}
        bones = clipset.required_bones(c)
        self.assertEqual(len(bones), 52)
        self.assertNotIn("Root", bones)
        self.assertIn("head", bones)

    def test_assemble_refuses_clips_on_different_skeletons(self):
        other = self.dir / "other.glb"
        fixtures.build(other, fixtures.walk_channels(), name="x", extra_nodes=["stray"])
        with self.assertRaises(clipset.Refused):
            clipset.assemble([self.work / "walk_loop.glb", other], self.dir / "set.glb")


class CatalogEntry(unittest.TestCase):
    PACK = clipset.REPO_OUT / "pack12"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        for f in ("pack12.glb", "pack12_clips.json"):
            shutil.copy(self.PACK / f, self.dir)

    def side(self, edit):
        path = self.dir / "pack12_clips.json"
        doc = json.loads(path.read_text())
        edit(doc)
        path.write_text(json.dumps(doc))

    def run_entry(self):
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            code = clipset.main([str(clipset.HERE / "sets" / "pack12.json"), "--entry", str(self.dir)])
        return code, err.getvalue()

    def test_the_command_writes_the_committed_entry_without_blender(self):
        with mock.patch.object(clipset, "run_blender", side_effect=AssertionError("Blender ran")):
            self.assertEqual(self.run_entry(), (0, ""))
        self.assertEqual((self.dir / "pack12_entry.json").read_bytes(), (self.PACK / "pack12_entry.json").read_bytes())

    def test_the_entry_alone_gives_the_committed_credits_and_clips(self):
        entry_doc = json.loads((self.PACK / "pack12_entry.json").read_text())
        self.assertEqual(records.credits_markdown(entry_doc["id"], entry_doc["clips"]).encode(),
                         (self.PACK / "CREDITS.md").read_bytes())
        self.assertEqual(entry_doc["clips"], json.loads((self.PACK / "pack12_clips.json").read_text())["clips"])

    def refused(self, reason):
        code, err = self.run_entry()
        self.assertEqual(code, 1)
        self.assertIn(reason, err)
        self.assertFalse((self.dir / "pack12_entry.json").exists())

    def test_an_unaccepted_licence_is_refused(self):
        side = json.loads((self.PACK / "pack12_clips.json").read_text())
        side["clips"]["jump"]["licence"]["spdx"] = "CC-BY-NC-4.0"
        with self.assertRaisesRegex(clipset.Refused, "licence not accepted for jump .CC-BY-NC-4.0."):
            clipset.entry_text(side)

    def test_a_licence_that_differs_from_the_kits_record_is_refused(self):
        self.side(lambda d: d["clips"]["jump"]["licence"].update(spdx="LicenseRef-QAL-1.0"))
        self.refused("differs from sources.json for jump")

    def test_a_clip_with_no_licence_is_refused(self):
        self.side(lambda d: d["clips"]["jump"].pop("licence"))
        self.refused("differs from sources.json for jump")

    def test_a_kit_with_no_record_is_refused(self):
        self.side(lambda d: d["clips"]["jump"]["source"].update(kit="not-in-sources"))
        self.refused("differs from sources.json for jump")

    def test_another_sets_sidecar_is_refused(self):
        self.side(lambda d: d.update(name="other"))
        self.refused("the sidecar of 'other'")

    def test_a_missing_glb_is_refused(self):
        (self.dir / "pack12.glb").unlink()
        code, err = self.run_entry()
        self.assertEqual(code, 1)
        self.assertIn("pack12.glb is missing", err)


if __name__ == "__main__":
    unittest.main()
