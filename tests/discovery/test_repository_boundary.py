"""Check M0 artifacts don't accidentally advertise or install clinical features."""

import json
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[2]


class RepositoryBoundaryTests(unittest.TestCase):
    def test_host_lock_has_only_the_two_authorized_sources(self):
        lock = json.loads((ROOT / "hosts.lock.json").read_text())
        for name in ("care", "care_fe"):
            self.assertEqual(lock[name]["url"], f"https://github.com/ohcnetwork/{name}.git")
            self.assertRegex(lock[name]["commit"], r"^[0-9a-f]{40}$")

    def test_no_submodule_or_clinical_plugin_scaffold(self):
        self.assertFalse((ROOT / ".gitmodules").exists())
        self.assertFalse((ROOT / "backend/src/care_imaging").exists())
        self.assertFalse((ROOT / "frontend/src/manifest.tsx").exists())

    def test_no_excluded_sources_in_executable_dependencies(self):
        # Documentation necessarily names the excluded sources; executable files
        # and dependency manifests must not download or import them.
        excluded = (
            "care_radiology", "care_radiology_fe",
            "care_radiology_dicom_enabler", "care-ecosystem/Viewers",
        )
        roots = [ROOT / "scripts", ROOT / "deploy", ROOT / "viewer"]
        files = [p for base in roots for p in base.rglob("*") if p.is_file()]
        files += list(ROOT.glob("*lock*"))
        files += list(ROOT.glob("requirements*.in"))
        for path in files:
            if path.suffix in {".pyc", ".png"}:
                continue
            with self.subTest(file=str(path.relative_to(ROOT))):
                contents = path.read_text()
                for source in excluded:
                    self.assertNotIn(source, contents)


if __name__ == "__main__":
    unittest.main()
