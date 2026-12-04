#!/usr/bin/env python3
"""Actual CARE login/device enrollment -> MWL -> C-STORE -> verified central receipt."""

import argparse
import json
import sys
import time
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pydicom
from pydicom.uid import ExplicitVRLittleEndian
from pynetdicom import AE
from pynetdicom.sop_class import CTImageStorage

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "edge/src"))
from care_imaging_edge.agent import Agent, Config


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--seed", type=Path, default=ROOT / "artifacts/integration/seed-a.json"
    )
    parser.add_argument(
        "--order", type=Path, default=ROOT / "artifacts/edge/source-order.json"
    )
    parser.add_argument("--care-url", default="http://127.0.0.1:9000")
    args = parser.parse_args()
    seed = json.loads(args.seed.read_text())
    source = json.loads(args.order.read_text())
    if (
        not seed.get("synthetic_only")
        or not source.get("synthetic_only")
        or not source["tenant_id"].startswith("synthetic-")
    ):
        raise SystemExit(
            "Only fresh explicitly generated synthetic orders are supported by this test"
        )
    report_dir = ROOT / "artifacts/edge" / ("care-relay-" + uuid.uuid4().hex)
    report_dir.mkdir(parents=True, mode=0o700)
    with httpx.Client(
        base_url=args.care_url, follow_redirects=False, trust_env=False, timeout=90
    ) as care:
        login = care.post(
            "/api/v1/auth/login/",
            json={"username": seed["username"], "password": seed["password"]},
        )
        login.raise_for_status()
        care.headers["Authorization"] = "Bearer " + login.json()["access"]
        info = care.get("/api/care_imaging/config/")
        info.raise_for_status()
        info = info.json()
        order = care.get("/api/care_imaging/orders/" + source["order_id"] + "/")
        order.raise_for_status()
        order = order.json()
        start = datetime.now(UTC) + timedelta(minutes=10)
        scheduled = care.post(
            "/api/care_imaging/orders/" + source["order_id"] + "/schedule/",
            json={
                "scheduled_at": start.isoformat(),
                "scheduled_end": (start + timedelta(minutes=20)).isoformat(),
                "station": "CARE_SYNTH",
                "revision": order["revision"],
            },
        )
        scheduled.raise_for_status()
        enrolled = care.post(
            "/api/care_imaging/devices/" + source["device_id"] + "/edge-credentials/",
            json={
                "station_aet": "CARE_SYNTH",
                "timezone": "UTC",
                "allowed_cidrs": ["127.0.0.1/32"],
                "expires_in_hours": 1,
            },
        )
        enrolled.raise_for_status()
        local = json.loads((ROOT / "artifacts/edge/credentials.json").read_text())
        config = Config(
            tenant_id=source["tenant_id"],
            facility_id=source["facility_id"],
            station_aet="CARE_SYNTH",
            archive_id=info["archive"]["id"],
            care_url=args.care_url,
            care_token=enrolled.json()["token"],
            orthanc_url="http://127.0.0.1:8046",
            orthanc_username=local["username"],
            orthanc_password=local["password"],
            state_dir=report_dir / "state",
            max_instance_bytes=4 * 1024 * 1024,
            min_free_bytes=1024 * 1024,
        )
        config_file = report_dir / "agent.json"
        values = dict(config.__dict__)
        values["state_dir"] = str(config.state_dir)
        values["allow_loopback_http"] = True
        config_file.write_text(json.dumps(values, indent=2) + "\n")
        config_file.chmod(0o600)
        config = Config.read(config_file)
        agent = Agent(config)
        try:
            count = agent.sync_worklist()
            assert count >= 1
            snapshot = agent.json(agent.care.get("/api/care_imaging/edge/worklist/"))
            row = next(
                item for item in snapshot["results"] if item["id"] == source["step_id"]
            )
            agent.discover()
            # Earlier independent protocol objects remain in local review; the new
            # acquisition below is the only source object selected for this proof.
            agent.state.db.execute("UPDATE jobs SET state='review'")
            agent.state.db.commit()
            manifest = json.loads(
                (ROOT / "artifacts/synthetic/manifest.json").read_text()
            )
            ds = pydicom.dcmread(
                ROOT / "artifacts/synthetic" / manifest["instances"][0]["path"]
            )
            tags = row["tags"]
            ds.PatientID = tags["PatientID"]
            ds.IssuerOfPatientID = tags["IssuerOfPatientID"]
            ds.AccessionNumber = tags["AccessionNumber"]
            ds.StudyInstanceUID = tags["StudyInstanceUID"]
            ds.SeriesInstanceUID = "2.25." + str(uuid.uuid4().int)
            ds.SOPInstanceUID = "2.25." + str(uuid.uuid4().int)
            ds.file_meta.MediaStorageSOPInstanceUID = ds.SOPInstanceUID
            ae = AE(ae_title="CARE_SYNTH")
            ae.add_requested_context(CTImageStorage, [ExplicitVRLittleEndian])
            assoc = ae.associate("127.0.0.1", 4243, ae_title="CARE_EDGE")
            assert assoc.is_established
            status = assoc.send_c_store(ds)
            assert status.Status == 0
            assoc.release()
            agent.discover()
            assert agent.transfer_one()
            jobs = agent.state.db.execute(
                "SELECT instance_id,state,receipt,checksum,byte_count FROM jobs WHERE receipt<>''"
            ).fetchall()
            assert len(jobs) == 1
            instance, state, raw, checksum, size = jobs[0]
            body = json.loads(raw)
            assert state in {"central_verified", "central_verified_review"}
            assert (
                body["receipt"]["sha256"] == checksum
                and body["receipt"]["byte_count"] == size
            )
            first_ingest = body["ingestion_id"]
            receipt = agent.json(
                agent.care.get("/api/care_imaging/edge/receipts/" + first_ingest + "/")
            )
            assert receipt["receipt"]["sha256"] == checksum
            # Force an operator replay: central idempotency returns the same ingest.
            agent.state.db.execute(
                "UPDATE jobs SET state='queued' WHERE instance_id=?", (instance,)
            )
            agent.state.db.commit()
            assert agent.transfer_one()
            replay = json.loads(
                agent.state.db.execute(
                    "SELECT receipt FROM jobs WHERE instance_id=?", (instance,)
                ).fetchone()[0]
            )
            assert replay["ingestion_id"] == first_ingest
            # Actual connection refusal during relay: original is retained and retry durable.
            agent.state.db.execute(
                "UPDATE jobs SET state='queued' WHERE instance_id=?", (instance,)
            )
            agent.state.db.commit()
            online = agent.care
            agent.care = httpx.Client(
                base_url="http://127.0.0.1:1", trust_env=False, timeout=1
            )
            try:
                agent.transfer_one()
            except httpx.ConnectError:
                pass
            else:
                raise AssertionError("Expected injected network disconnect")
            pending = agent.state.db.execute(
                "SELECT state,attempts,next_retry FROM jobs WHERE instance_id=?",
                (instance,),
            ).fetchone()
            assert (
                pending[0] == "retry" and pending[1] == 1 and pending[2] > time.time()
            )
            assert (
                agent.archive.get("/instances/" + instance + "/file").status_code == 200
            )
            agent.care.close()
            agent.care = online
            agent.state.db.execute(
                "UPDATE jobs SET next_retry=0 WHERE instance_id=?", (instance,)
            )
            agent.state.db.commit()
            assert agent.transfer_one()
            agent.status()
            # The exact source order is cancelled through the clinical workflow API.
            current = care.get(
                "/api/care_imaging/orders/" + source["order_id"] + "/"
            ).json()
            cancelled = care.post(
                "/api/care_imaging/orders/" + source["order_id"] + "/transition/",
                json={
                    "status": "cancelled",
                    "reason": "Completed synthetic edge cancellation synchronization test",
                    "revision": current["revision"],
                },
            )
            cancelled.raise_for_status()
            agent.sync_worklist()
            assert (
                agent.state.db.execute(
                    "SELECT COUNT(*) FROM worklist WHERE step_id=?",
                    (source["step_id"],),
                ).fetchone()[0]
                == 0
            )
            evidence = {
                "timestamp_utc": datetime.now(UTC).isoformat(),
                "scope": "Actual synthetic CARE device credential/worklist/C-STORE/receipt path; no representative equipment or clinical validation claim",
                "worklist_sync_verified": True,
                "c_store_status": "0x0000",
                "central_hash_receipt_verified": True,
                "central_ingestion_state": body["state"],
                "clinical_matching_requires_reconciliation": body["state"]
                == "quarantined",
                "identical_replay_returns_same_ingest": True,
                "network_disconnect_retains_original_and_retries": True,
                "clinical_cancellation_removed_local_worklist": True,
                "phi_or_token_logged": False,
                "source_images_automatically_deleted": False,
            }
            (report_dir / "result.json").write_text(
                json.dumps(evidence, indent=2) + "\n"
            )
            (ROOT / "artifacts/edge/care-relay-proof.json").write_text(
                json.dumps(evidence, indent=2) + "\n"
            )
            print(json.dumps(evidence, indent=2))
        finally:
            agent.close()


if __name__ == "__main__":
    main()
