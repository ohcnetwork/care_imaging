import hashlib
import sys
import tempfile
import unittest
from pathlib import Path

import pydicom

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from generate_synthetic import generate


class ImmutableSyntheticFixtureTests(unittest.TestCase):
    def test_new_fixture_pins_writer_identity_and_new_uid_namespace(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            manifest = generate(output)
            first = pydicom.dcmread(output / manifest["instances"][0]["path"])
            self.assertEqual(
                str(first.file_meta.ImplementationVersionName), "CAREIMG_SYNTH_1"
            )
            self.assertEqual(manifest["fixture_version"], 2)
            self.assertNotEqual(
                manifest["study_uid"], "2.25.242175730081534996780903739916748184001"
            )
            before = {
                path.name: (
                    path.stat().st_mtime_ns,
                    hashlib.sha256(path.read_bytes()).hexdigest(),
                )
                for path in output.glob("*.dcm")
            }
            self.assertEqual(generate(output), manifest)
            after = {
                path.name: (
                    path.stat().st_mtime_ns,
                    hashlib.sha256(path.read_bytes()).hexdigest(),
                )
                for path in output.glob("*.dcm")
            }
            self.assertEqual(before, after)

    def test_changed_fixed_uid_fixture_fails_without_repair_or_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            manifest = generate(output)
            path = output / manifest["instances"][0]["path"]
            with path.open("ab") as stream:
                stream.write(b"changed")
            modified = path.read_bytes()
            with self.assertRaises(ValueError):
                generate(output)
            self.assertEqual(path.read_bytes(), modified)

    def test_existing_historical_fixture_is_reused_without_changing_bytes(self):
        folder = ROOT / "artifacts/synthetic"
        if not (folder / "manifest.json").exists():
            self.skipTest("Historical M0 fixture not generated on this machine")
        before = {
            path.name: hashlib.sha256(path.read_bytes()).hexdigest()
            for path in folder.glob("*.dcm")
        }
        generate(folder)
        self.assertEqual(
            before,
            {
                path.name: hashlib.sha256(path.read_bytes()).hexdigest()
                for path in folder.glob("*.dcm")
            },
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
