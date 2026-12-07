"""Real local Orthanc + persistent edge state failure checks, without CARE API mocks."""

import json
import sys
import time
import unittest
import uuid
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "edge/src"))
from care_imaging_edge.agent import Agent, CapacityError, Config, PolicyError, State


class EdgeStateTests(unittest.TestCase):
    def setUp(self):
        secret = json.loads((ROOT / "artifacts/edge/credentials.json").read_text())
        folder = ROOT / "artifacts/edge/state-tests" / uuid.uuid4().hex
        self.config = Config(
            tenant_id="synthetic-state-test",
            facility_id=str(uuid.uuid4()),
            station_aet="CARE_SYNTH",
            archive_id="orthanc-a",
            care_url="http://127.0.0.1:9000",
            care_token="unused-by-local-state-tests",
            orthanc_url="http://127.0.0.1:8046",
            orthanc_username=secret["username"],
            orthanc_password=secret["password"],
            state_dir=folder,
        )
        self.agent = Agent(self.config)

    def tearDown(self):
        if self.agent:
            self.agent.close()

    def test_changes_are_idempotent_and_worker_restart_keeps_cursor(self):
        cursor = self.agent.discover()
        count = self.agent.state.db.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
        self.assertGreater(count, 0)
        self.assertEqual(self.agent.discover(), cursor)
        self.assertEqual(
            self.agent.state.db.execute("SELECT COUNT(*) FROM jobs").fetchone()[0],
            count,
        )
        self.agent.state.db.execute("UPDATE jobs SET state='uploading'")
        self.agent.state.db.commit()
        orphan = self.config.state_dir / "upload-abandoned.dcm"
        orphan.write_bytes(b"synthetic temporary copy")
        preserved = self.config.state_dir / "operator-retained.dcm"
        preserved.write_bytes(b"synthetic operator-owned file")
        self.agent.close()
        self.agent = None
        restored = State(self.config)
        self.assertFalse(orphan.exists())
        self.assertTrue(preserved.exists())
        self.assertEqual(
            restored.db.execute(
                "SELECT value FROM metadata WHERE key='cursor'"
            ).fetchone()[0],
            str(cursor),
        )
        self.assertEqual(
            restored.db.execute(
                "SELECT COUNT(*) FROM jobs WHERE state='queued'"
            ).fetchone()[0],
            count,
        )
        restored.close()

    def test_queue_cannot_be_reused_by_another_deployment(self):
        self.agent.close()
        self.agent = None
        with self.assertRaises(PolicyError):
            State(replace(self.config, tenant_id="synthetic-other-tenant"))

    def test_two_workers_cannot_share_one_queue(self):
        with self.assertRaises(PolicyError):
            State(self.config)

    def test_disk_watermark_pauses_before_reading_or_losing_original(self):
        self.agent.discover()
        self.agent.config = replace(self.config, min_free_bytes=2**60)
        with self.assertRaises(CapacityError):
            self.agent.transfer_one()
        self.assertEqual(
            self.agent.state.db.execute(
                "SELECT COUNT(*) FROM jobs WHERE state='uploading'"
            ).fetchone()[0],
            0,
        )
        self.assertFalse(list(self.config.state_dir.glob("upload-*.dcm")))

    def test_queue_full_does_not_advance_source_cursor(self):
        self.agent.config = replace(self.config, queue_limit=1)
        self.agent.state.db.execute(
            "INSERT INTO jobs(instance_id,created_at) VALUES(?,?)",
            ("0" * 40, time.time()),
        )
        self.agent.state.db.commit()
        with self.assertRaises(CapacityError):
            self.agent.discover()
        row = self.agent.state.db.execute(
            "SELECT value FROM metadata WHERE key='cursor'"
        ).fetchone()
        # Non-image events may advance, but the unqueued NewInstance event remains unconsumed.
        cursor = int(row[0]) if row else 0
        changes = self.agent.json(
            self.agent.archive.get("/changes", params={"since": cursor, "limit": 100})
        )
        self.assertTrue(
            any(row["ChangeType"] == "NewInstance" for row in changes["Changes"])
        )

    def test_expired_create_intent_removes_only_its_orphan_worklist(self):
        self.agent.close()
        self.agent = Agent(replace(self.config, publish_mwl=True))
        step = str(uuid.uuid4())
        study = "2.25." + str(uuid.uuid4().int)
        tags = {
            "PatientID": "EDGE-STATE-SYNTHETIC",
            "PatientName": "TEST^STATE",
            "StudyInstanceUID": study,
            "ScheduledProcedureStepSequence": [
                {
                    "ScheduledStationAETitle": "CARE_SYNTH",
                    "ScheduledProcedureStepID": step[:16],
                    "Modality": "CT",
                    "ScheduledProcedureStepStartDate": time.strftime(
                        "%Y%m%d", time.gmtime()
                    ),
                    "ScheduledProcedureStepStartTime": "120000",
                }
            ],
        }
        created = self.agent.json(
            self.agent.archive.post("/worklists/create", json={"Tags": tags})
        )
        self.agent.state.db.execute(
            "INSERT INTO worklist VALUES(?,?,?,?,?,?)",
            (step, "", step[:16], study, "synthetic-test", time.time() - 1),
        )
        self.agent.state.db.commit()
        self.agent.expire_worklists()
        self.assertEqual(
            self.agent.archive.get("/worklists/" + created["ID"]).status_code, 404
        )
        self.assertEqual(
            self.agent.state.db.execute("SELECT COUNT(*) FROM worklist").fetchone()[0],
            0,
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
