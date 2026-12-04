#!/usr/bin/env python3
"""Real Orthanc adapter contract using the M0 synthetic archive, never patient data.

Run using the host venv with requests/pydicom installed, after scripts/proof.sh:
PYTHONPATH=backend/src python tests/security/archive_adapter_live.py
"""

import json
import unittest
from email.parser import BytesParser
from email.policy import default
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from urllib.parse import urlsplit

import pydicom
from care_imaging.archive import ArchiveConflict, ArchiveProtocolError, Orthanc

ROOT = Path(__file__).resolve().parents[2]


class RealOrthancAdapterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        credentials = json.loads(
            (ROOT / "artifacts/runtime/credentials.json").read_text()
        )
        cls.manifest = json.loads(
            (ROOT / "artifacts/synthetic/manifest.json").read_text()
        )
        cls.adapter = Orthanc(
            SimpleNamespace(
                tenant_id="m0-synthetic",
                archive_id="m0-synthetic",
                base_url="http://127.0.0.1:8042",
                **credentials,
            )
        )
        cls.path = ROOT / "artifacts/synthetic" / cls.manifest["instances"][0]["path"]

    def test_archive_health_and_real_membership(self):
        self.assertEqual(self.adapter.health()["version"], "1.13.1")
        self.assertTrue(
            self.adapter.membership(
                self.manifest["study_uid"],
                self.manifest["series_uid"],
                self.manifest["instances"][0]["sop_uid"],
            )
        )
        self.assertFalse(
            self.adapter.membership(self.manifest["study_uid"], "2.25.999")
        )
        self.assertEqual(
            self.adapter.study_summary(self.manifest["study_uid"]),
            {"series_count": 1, "instance_count": 16, "modalities": ["CT"]},
        )

    def test_identical_duplicate_receipt_verifies_bytes(self):
        receipt = self.adapter.store(
            self.path, checksum=self.manifest["instances"][0]["sha256"]
        )
        self.assertTrue(receipt["verified"])
        self.assertEqual(receipt["status"], "AlreadyStored")
        self.assertTrue(receipt["archive_study_id"])

    def test_same_sop_changed_pixels_is_rejected_without_archive_overwrite(self):
        with TemporaryDirectory() as directory:
            changed = Path(directory) / "conflict.dcm"
            dataset = pydicom.dcmread(self.path)
            dataset.PixelData = bytes([1, 0]) + dataset.PixelData[2:]
            dataset.save_as(changed, enforce_file_format=True)
            with self.assertRaises(ArchiveConflict):
                self.adapter.store(changed)
        receipt = self.adapter.store(
            self.path, checksum=self.manifest["instances"][0]["sha256"]
        )
        self.assertEqual(receipt["checksum"], self.manifest["instances"][0]["sha256"])

    def test_same_sop_in_another_study_is_rejected(self):
        with TemporaryDirectory() as directory:
            changed = Path(directory) / "wrong-study.dcm"
            dataset = pydicom.dcmread(self.path)
            dataset.StudyInstanceUID = "2.25.999"
            dataset.save_as(changed, enforce_file_format=True)
            with self.assertRaises(ArchiveConflict):
                self.adapter.store(changed)

    def test_scoped_qido_and_bulk_data_are_actual_archive_bytes(self):
        with self.adapter.request_dicomweb(
            "studies", {"StudyInstanceUID": self.manifest["study_uid"]}
        ) as response:
            rows = response.json()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["0020000D"]["Value"], [self.manifest["study_uid"]])
        metadata = self.adapter.metadata(self.manifest["study_uid"])
        first = next(
            row
            for row in metadata
            if row["00080018"]["Value"][0] == self.manifest["instances"][0]["sop_uid"]
        )
        uri = first["7FE00010"]["BulkDataURI"]
        route = urlsplit(uri).path.removeprefix("/dicom-web/")
        with self.adapter.request_dicomweb(
            route, accept='multipart/related; type="application/octet-stream"'
        ) as response:
            header = response.headers["Content-Type"]
            body = response.content
        message = BytesParser(policy=default).parsebytes(
            ("Content-Type: " + header + "\r\nMIME-Version: 1.0\r\n\r\n").encode()
            + body
        )
        self.assertTrue(message.is_multipart())
        self.assertEqual(
            [part.get_payload(decode=True) for part in message.iter_parts()],
            [pydicom.dcmread(self.path).PixelData],
        )

    def test_untrusted_paths_and_queries_are_rejected_before_network(self):
        for path in (
            "studies",
            "system",
            "../system",
            "https://example.org/system",
            "studies/2.25.1/../../system",
        ):
            with self.subTest(path=path), self.assertRaises(ArchiveProtocolError):
                self.adapter.request_dicomweb(path)
        with self.assertRaises(ArchiveProtocolError):
            self.adapter.request_dicomweb(
                f"studies/{self.manifest['study_uid']}/metadata",
                "url=http://example.org",
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
