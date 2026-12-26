import json
import tempfile
import unittest
from pathlib import Path

import records


def _kit(licence="CC0-1.0", files=None, standalone=True, credit=False, text=""):
    return {"title": "Kit", "licence": licence, "licence_files": files if files is not None else [],
            "standalone_redistribution": standalone, "credit_required": credit, "credit_text": text}


def _clip(kit, spdx="CC0-1.0", standalone=True, credit=False, text=""):
    return {"source": {"kit": kit, "title": kit.upper()},
            "licence": {"spdx": spdx, "standalone_redistribution": standalone,
                        "credit_required": credit, "credit_text": text}}


class LicencePredicate(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "lic.txt").write_text("CC0 1.0 Universal\n")
        self.sha = records.sha256_file(self.root / "lic.txt")

    def tearDown(self):
        self.tmp.cleanup()

    def test_a_correct_record_passes(self):
        kits = {"k": _kit(files=[{"path": "lic.txt", "sha256": self.sha}])}
        self.assertIsNone(records.licence_refusal("k", kits, self.root))

    def test_a_missing_record_is_refused(self):
        self.assertIn("no record", records.licence_refusal("absent", {}, self.root))

    def test_a_missing_licence_file_is_refused(self):
        kits = {"k": _kit(files=[{"path": "gone.txt", "sha256": self.sha}])}
        self.assertIn("missing", records.licence_refusal("k", kits, self.root))

    def test_a_changed_licence_file_is_refused(self):
        kits = {"k": _kit(files=[{"path": "lic.txt", "sha256": "0" * 64}])}
        self.assertIn("differs", records.licence_refusal("k", kits, self.root))

    def test_a_third_party_kit_without_any_file_is_refused(self):
        self.assertIn("no archived licence file", records.licence_refusal("k", {"k": _kit()}, self.root))

    def test_an_unknown_licence_is_held(self):
        kits = {"k": _kit(licence="CC-BY-NC-4.0", files=[{"path": "lic.txt", "sha256": self.sha}])}
        self.assertIn("held for the owner", records.licence_refusal("k", kits, self.root))

    def test_our_own_keyed_kit_needs_no_file(self):
        kits = {"own": _kit(licence=records.OWN_LICENCE)}
        self.assertIsNone(records.licence_refusal("own", kits, self.root))

    def test_the_committed_sources_pass(self):
        kits = records.load_sources()
        for kit_id in kits:
            self.assertIsNone(records.licence_refusal(kit_id, kits), kit_id)


class OutputsPredicate(unittest.TestCase):
    def test_an_all_cc0_set_may_be_committed(self):
        self.assertTrue(records.may_commit({"a": _clip("ual1"), "b": _clip("own")}))

    def test_one_qal_clip_keeps_the_set_out(self):
        clips = {"a": _clip("ual1"), "b": _clip("ual2", "LicenseRef-QAL-1.0", standalone=False)}
        self.assertFalse(records.may_commit(clips))

    def test_an_empty_set_is_not_committed(self):
        self.assertFalse(records.may_commit({}))


class Credits(unittest.TestCase):
    BY = "The 100STYLE Dataset - Ian Mason"

    def test_the_same_records_give_the_same_bytes(self):
        clips = {"walk": _clip("ual1"), "run": _clip("100style", "CC-BY-4.0", credit=True, text=self.BY)}
        self.assertEqual(records.credits_markdown("s", clips), records.credits_markdown("s", dict(reversed(clips.items()))))

    def test_clips_of_one_kit_are_listed_in_name_order(self):
        clips = {"walk": _clip("ual1"), "idle": _clip("ual1")}
        self.assertIn("`idle`, `walk`", records.credits_markdown("s", clips))

    def test_a_required_credit_appears_and_goes_with_its_clip(self):
        clips = {"walk": _clip("ual1"), "run": _clip("100style", "CC-BY-4.0", credit=True, text=self.BY)}
        self.assertIn(self.BY, records.credits_markdown("s", clips))
        del clips["run"]
        out = records.credits_markdown("s", clips)
        self.assertNotIn(self.BY, out)
        self.assertNotIn("CC-BY-4.0", out)
        self.assertIn("`walk`", out)


class SetEntry(unittest.TestCase):
    SKELETON = {"id": "s", "rig_sha256": "0" * 64}

    def entry(self, **clips):
        return records.set_entry({"name": "my_set", "skeleton": self.SKELETON, "clips": clips})

    def test_the_entry_names_the_set_and_its_file(self):
        e = self.entry(a=_clip("ual1"))
        self.assertEqual((e["id"], e["asset"], e["skeleton"]), ("my-set", "my_set.glb", self.SKELETON))
        self.assertEqual(e["provenance"], {"source_of_truth": "manual-import", "generator_script": "clipset.py"})

    def test_one_clip_that_may_not_be_redistributed_holds_the_set(self):
        free = self.entry(a=_clip("ual1"))["license_record"]
        held = self.entry(a=_clip("ual1"), b=_clip("ual2", "LicenseRef-QAL-1.0", standalone=False))["license_record"]
        self.assertEqual((free["standalone_redistributable"], held["standalone_redistributable"]), (True, False))
        self.assertEqual((held["status"], held["commercial_in_game"]), ("clean", True))

    def test_the_source_is_authored_only_when_every_kit_is_ours(self):
        own = _clip("keyed", records.OWN_LICENCE)
        self.assertEqual(self.entry(a=own)["license_record"]["source"], {"kind": "authored", "note": "kits: keyed"})
        self.assertEqual(self.entry(a=own, b=_clip("ual1"))["license_record"]["source"],
                         {"kind": "mixed", "note": "kits: keyed, ual1"})

    def test_an_unaccepted_licence_is_refused_by_name(self):
        with self.assertRaisesRegex(ValueError, r"b \(CC-BY-NC-4.0\)"):
            self.entry(a=_clip("ual1"), b=_clip("x", "CC-BY-NC-4.0"))


if __name__ == "__main__":
    unittest.main()
