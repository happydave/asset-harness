import json
import shutil
import tempfile
import unittest
import zipfile
from pathlib import Path

import kits
import records

CC0_TEXT = "Universal Animation Library\nLicense: CC0 1.0 Universal\n"


class Kits(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        (self.dir / "repo" / "licences").mkdir(parents=True)
        self.sources = self.dir / "repo" / "sources.json"
        self.sources.write_text(json.dumps({"kits": {}}))
        self.zip = self.dir / "kit" / "UAL[Standard].zip"
        self.zip.parent.mkdir()
        with zipfile.ZipFile(self.zip, "w") as z:
            z.writestr("UAL/License.txt", CC0_TEXT)
            z.writestr("UAL/GLB/UAL1.glb", b"glb")

    def tearDown(self):
        self.tmp.cleanup()

    def record(self, **kw):
        args = dict(kit_id="ual1", zip_path=self.zip, txt_name="UAL/License.txt", licence="CC0-1.0",
                    title="UAL 1", version="3.0", page="https://quaternius.itch.io/universal-animation-library",
                    downloaded="2026-11-29", reading="CC0 1.0, read in full", sources=self.sources,
                    root=self.dir / "repo")
        args.update(kw)
        return kits.record(**args)

    def test_a_recorded_kit_passes_the_licence_predicate(self):
        kits.extract(self.zip)
        rec = self.record()
        self.assertEqual(rec["zip_sha256"], records.sha256_file(self.zip))
        self.assertTrue(rec["standalone_redistribution"])
        loaded = records.load_sources(self.sources)
        self.assertIsNone(records.licence_refusal("ual1", loaded, self.dir / "repo"))
        archived = self.dir / "repo" / rec["licence_files"][0]["path"]
        self.assertEqual(archived.read_text(), CC0_TEXT)

    def test_a_kit_extracted_elsewhere_is_recorded_from_there(self):
        elsewhere = self.dir / "unzipped"
        with zipfile.ZipFile(self.zip) as z:
            z.extractall(elsewhere)
        rec = self.record(extracted=elsewhere)
        self.assertEqual(rec["extracted"], str(elsewhere))
        self.assertIsNone(records.licence_refusal("ual1", records.load_sources(self.sources), self.dir / "repo"))

    def test_qal_is_recorded_as_not_redistributable(self):
        kits.extract(self.zip)
        self.assertFalse(self.record(licence="LicenseRef-QAL-1.0")["standalone_redistribution"])

    def test_another_licence_is_held(self):
        kits.extract(self.zip)
        with self.assertRaises(ValueError):
            self.record(licence="CC-BY-NC-4.0")
        self.assertEqual(json.loads(self.sources.read_text())["kits"], {})

    def test_a_txt_not_in_the_download_is_refused(self):
        kits.extract(self.zip)
        with self.assertRaises(ValueError):
            self.record(txt_name="UAL/Other.txt")

    def test_a_member_outside_the_folder_is_refused(self):
        bad = self.dir / "kit" / "bad.zip"
        with zipfile.ZipFile(bad, "w") as z:
            z.writestr("../escape.txt", "x")
        with self.assertRaises(ValueError):
            kits.extract(bad)
        self.assertFalse((self.dir / "escape.txt").exists())


if __name__ == "__main__":
    unittest.main()
