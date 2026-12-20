"""Local contract/fault tests; real CARE/DICOM integration is care_relay.py."""

import hashlib
import io
import copy
import sys
import tempfile
import time
import unittest
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import httpx
import pydicom
from pydicom.dataset import FileDataset, FileMetaDataset
from pydicom.uid import CTImageStorage, ExplicitVRLittleEndian

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "edge/src"))
from care_imaging_edge.agent import Agent, Config, PolicyError, State  # noqa: E402
from care_imaging_edge.cli import main, run_cycle  # noqa: E402


class MiddlewareTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.config = Config(
            tenant_id="synthetic-middleware",
            facility_id=str(uuid.uuid4()),
            station_aet="CARE_SYNTH",
            archive_id="orthanc-synthetic",
            care_url="https://care.invalid",
            care_token="unit-test-not-a-credential",
            orthanc_url="https://orthanc.invalid",
            orthanc_username="unit-test",
            orthanc_password="unit-test-not-a-password",
            state_dir=Path(self.folder.name) / "state",
            min_free_bytes=0,
            max_instance_bytes=1024 * 1024,
        )
        self.agent = Agent(self.config)
        self.request_id = str(uuid.uuid4())
        self.study_uid = "2.25." + str(uuid.uuid4().int)

    def tearDown(self):
        if self.agent:
            self.agent.close()
        self.folder.cleanup()

    def worklist(self):
        now = datetime.now(UTC)
        return {
            "tenant_id": self.config.tenant_id,
            "facility_id": self.config.facility_id,
            "station_aet": self.config.station_aet,
            "issued_at": now.isoformat(),
            "expires_at": (now + timedelta(minutes=5)).isoformat(),
            "results": [
                {
                    "id": self.request_id,
                    "service_request_id": self.request_id,
                    "tags": {
                        "StudyInstanceUID": self.study_uid,
                        "ScheduledProcedureStepSequence": [
                            {
                                "ScheduledStationAETitle": "CARE_SYNTH",
                                "ScheduledProcedureStepID": "SYNTHETIC001",
                            }
                        ],
                    },
                }
            ],
        }

    def care_transport(self, handler):
        self.agent.care.close()
        self.agent.care = httpx.Client(
            base_url=self.config.care_url, transport=httpx.MockTransport(handler)
        )

    def test_native_poll_caches_requests_without_orthanc_worklist_plugin(self):
        self.care_transport(lambda request: httpx.Response(200, json=self.worklist()))
        self.agent.archive.close()

        def unexpected(request):
            raise AssertionError("Default polling must not contact Orthanc worklists")

        self.agent.archive = httpx.Client(transport=httpx.MockTransport(unexpected))
        self.assertEqual(self.agent.sync_worklist(), 1)
        self.assertEqual(
            self.agent.state.db.execute(
                "SELECT request_id,local_id FROM worklist"
            ).fetchone(),
            (self.request_id, ""),
        )
        self.agent.state.db.execute("UPDATE worklist SET expires_at=0")
        self.agent.state.db.commit()
        self.agent.expire_worklists()
        self.assertEqual(
            self.agent.state.db.execute("SELECT COUNT(*) FROM worklist").fetchone()[0],
            0,
        )

    def test_wrong_tenant_snapshot_cannot_replace_cache(self):
        body = self.worklist()
        self.care_transport(lambda request: httpx.Response(200, json=body))
        self.agent.sync_worklist()
        body["tenant_id"] = "another-tenant"
        with self.assertRaises(PolicyError):
            self.agent.sync_worklist()
        self.assertEqual(
            self.agent.state.db.execute("SELECT request_id FROM worklist").fetchone()[
                0
            ],
            self.request_id,
        )

    def test_poll_failure_does_not_prevent_existing_queue_delivery(self):
        calls = []

        class FailingPoll:
            def discover(self):
                calls.append("discover")

            def sync_worklist(self):
                calls.append("poll")
                raise httpx.ConnectError("unit-test simulated polling outage")

            def transfer_one(self):
                calls.append("upload")
                return True

            def status(self):
                calls.append("status")
                return {"queue_count": 0}

        result = run_cycle(FailingPoll())
        self.assertEqual(calls, ["discover", "poll", "upload", "status"])
        self.assertTrue(result["instance_transferred"])
        self.assertEqual(
            result["errors"], [{"stage": "worklist", "error_type": "ConnectError"}]
        )

    def test_modality_created_uid_needs_exact_unambiguous_issuer_binding(self):
        body = self.worklist()
        tags = body["results"][0]["tags"]
        tags.update(
            PatientID="SYNTHETIC-ID",
            IssuerOfPatientID="CARE-SYNTHETIC",
            AccessionNumber="CI000000000001",
        )
        self.care_transport(lambda request: httpx.Response(200, json=body))
        self.agent.sync_worklist()
        data = pydicom.Dataset()
        data.StudyInstanceUID = "2.25." + str(uuid.uuid4().int)
        for name in ("PatientID", "IssuerOfPatientID", "AccessionNumber"):
            setattr(data, name, tags[name])
        self.assertEqual(self.agent.request_for_instance(data), self.request_id)
        data.IssuerOfPatientID = "WRONG-ISSUER"
        self.assertIsNone(self.agent.request_for_instance(data))
        data.IssuerOfPatientID = tags["IssuerOfPatientID"]
        duplicate = copy.deepcopy(body["results"][0])
        duplicate["id"] = duplicate["service_request_id"] = str(uuid.uuid4())
        duplicate["tags"]["StudyInstanceUID"] = "2.25." + str(uuid.uuid4().int)
        body["results"].append(duplicate)
        self.agent.sync_worklist()
        with self.assertRaises(PolicyError):
            self.agent.request_for_instance(data)

    def test_central_retryable_response_keeps_same_original_and_key(self):
        self.care_transport(lambda request: httpx.Response(200, json=self.worklist()))
        self.agent.sync_worklist()
        meta = FileMetaDataset()
        meta.TransferSyntaxUID = ExplicitVRLittleEndian
        meta.MediaStorageSOPClassUID = CTImageStorage
        meta.MediaStorageSOPInstanceUID = "2.25." + str(uuid.uuid4().int)
        dataset = FileDataset(None, {}, file_meta=meta, preamble=b"\0" * 128)
        dataset.StudyInstanceUID = self.study_uid
        dataset.SeriesInstanceUID = "2.25." + str(uuid.uuid4().int)
        dataset.SOPInstanceUID = meta.MediaStorageSOPInstanceUID
        dataset.SOPClassUID = CTImageStorage
        buffer = io.BytesIO()
        pydicom.dcmwrite(buffer, dataset, enforce_file_format=True)
        original = buffer.getvalue()
        checksum = hashlib.sha256(original).hexdigest()
        instance = "12345678-12345678-12345678-12345678-12345678"
        self.agent.archive.close()
        self.agent.archive = httpx.Client(
            base_url=self.config.orthanc_url,
            transport=httpx.MockTransport(
                lambda request: httpx.Response(200, content=original)
            ),
        )
        attempts = []

        def upload(request):
            attempts.append(request.headers["Idempotency-Key"])
            body = request.read()
            self.assertIn(b'name="service_request_id"', body)
            self.assertIn(self.request_id.encode(), body)
            self.assertNotIn(b'name="step_id"', body)
            if len(attempts) == 1:
                return httpx.Response(
                    200,
                    json={
                        "ingestion_id": "same-ingestion",
                        "state": "failed",
                        "retryable": True,
                        "receipt": None,
                    },
                )
            return httpx.Response(
                200,
                json={
                    "ingestion_id": "same-ingestion",
                    "state": "quarantined",
                    "receipt": {
                        "archive_id": self.config.archive_id,
                        "sha256": checksum,
                        "byte_count": len(original),
                    },
                },
            )

        self.care_transport(upload)
        self.agent.state.db.execute(
            "INSERT INTO jobs(instance_id,created_at) VALUES(?,?)",
            (instance, time.time()),
        )
        self.agent.state.db.commit()
        self.agent.transfer_one()
        first = self.agent.state.db.execute(
            "SELECT state,attempts,next_retry FROM jobs"
        ).fetchone()
        self.assertEqual(first[:2], ("retry", 1))
        self.assertGreater(first[2], time.time())
        self.agent.state.db.execute("UPDATE jobs SET next_retry=0")
        self.agent.state.db.commit()
        self.agent.transfer_one()
        self.assertEqual(
            self.agent.state.db.execute("SELECT state FROM jobs").fetchone()[0],
            "central_verified_review",
        )
        self.assertEqual(attempts[0], attempts[1])
        self.assertEqual(hashlib.sha256(original).hexdigest(), checksum)

        # A long network outage must not turn a safe retry into a permanent hold.
        def unavailable(request):
            raise httpx.ConnectError("unit-test network outage", request=request)

        self.care_transport(unavailable)
        self.agent.state.db.execute(
            "UPDATE jobs SET state='queued',attempts=11,next_retry=0"
        )
        self.agent.state.db.commit()
        with self.assertRaises(httpx.ConnectError):
            self.agent.transfer_one()
        self.assertEqual(
            self.agent.state.db.execute("SELECT state,attempts FROM jobs").fetchone(),
            ("retry", 12),
        )
        self.care_transport(
            lambda request: httpx.Response(
                200,
                json={
                    "state": "archived",
                    "receipt": {
                        "archive_id": self.config.archive_id,
                        "sha256": "0" * 64,
                        "byte_count": len(original),
                    },
                },
            )
        )
        self.agent.state.db.execute("UPDATE jobs SET next_retry=0")
        self.agent.state.db.commit()
        with self.assertRaises(PolicyError):
            self.agent.transfer_one()
        self.assertEqual(
            self.agent.state.db.execute("SELECT state,checksum FROM jobs").fetchone(),
            ("blocked", checksum),
        )

    def test_old_sqlite_state_migrates_without_losing_queue_or_identity(self):
        self.agent.state.db.execute(
            "INSERT INTO jobs(instance_id,state,created_at) VALUES('retained-source','uploading',?)",
            (time.time(),),
        )
        self.agent.state.db.execute(
            "ALTER TABLE worklist RENAME COLUMN request_id TO step_id"
        )
        self.agent.state.db.commit()
        self.agent.close()
        self.agent = None
        state = State(self.config)
        try:
            self.assertEqual(
                state.db.execute("SELECT instance_id,state FROM jobs").fetchone(),
                ("retained-source", "queued"),
            )
            columns = {
                row[1] for row in state.db.execute("PRAGMA table_info(worklist)")
            }
            self.assertIn("request_id", columns)
            self.assertNotIn("step_id", columns)
        finally:
            state.close()

    def test_status_reads_running_worker_without_protocol_state(self):
        with (
            patch("care_imaging_edge.cli.Config.read", return_value=self.config),
            patch.object(
                sys,
                "argv",
                ["care-imaging-edge", "--config", "unused-test-config", "status"],
            ),
        ):
            main()
        self.assertFalse((self.config.state_dir / "mpps.sqlite").exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
