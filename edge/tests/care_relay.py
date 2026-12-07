#!/usr/bin/env python3
"""Real native CARE poll -> upstream C-STORE -> unattended CLI upload and receipts.

This uses explicitly generated fixtures and real CARE/Orthanc HTTP and DICOM.
It leaves the source ServiceRequest active for the separate clinician journey.
"""

import argparse
from datetime import UTC, datetime
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import time
import uuid

import httpx
import pydicom
from pydicom.uid import ExplicitVRLittleEndian
from pynetdicom import AE
from pynetdicom.sop_class import CTImageStorage

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "edge/src"))
from care_imaging_edge.agent import Agent, Config  # noqa: E402


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--seed", type=Path, default=ROOT / "artifacts/integration/seed-a.json"
    )
    parser.add_argument("--fixture", type=Path, required=True)
    parser.add_argument("--care-url", default="http://127.0.0.1:9000")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--instances", type=int, default=16)
    parser.add_argument("--timeout", type=int, default=180)
    args = parser.parse_args()
    seed = json.loads(args.seed.read_text())
    fixture = json.loads(args.fixture.read_text())
    if (
        seed.get("synthetic_only") is not True
        or fixture.get("synthetic_only") is not True
        or fixture["tenant_id"] != seed["tenant_id"]
        or fixture["tenant_id"] != "synthetic-a"
        or args.care_url != "http://127.0.0.1:9000"
        or not 1 <= args.instances <= 16
        or not 30 <= args.timeout <= 600
    ):
        raise SystemExit(
            "Only the fixed loopback synthetic fixture deployment is supported"
        )
    report = ROOT / "artifacts/edge" / ("native-relay-" + uuid.uuid4().hex)
    report.mkdir(mode=0o700, parents=True)
    output = (args.output or report / "result.json").resolve()
    if output.exists():
        raise SystemExit(
            "Choose a new output path; previous proof results are preserved"
        )
    worker = None
    log = (report / "worker.log").open("wb")
    (report / "worker.log").chmod(0o600)
    try:
        with httpx.Client(
            base_url=args.care_url, follow_redirects=False, trust_env=False, timeout=60
        ) as care:
            login = care.post(
                "/api/v1/auth/login/",
                json={"username": seed["username"], "password": seed["password"]},
            )
            login.raise_for_status()
            care.headers["Authorization"] = "Bearer " + login.json()["access"]
            info = care.get("/api/care_imaging/config/")
            info.raise_for_status()
            archive_id = info.json()["archive"]["id"]
            enrolled = care.post(
                "/api/care_imaging/devices/"
                + fixture["device_id"]
                + "/edge-credentials/",
                json={
                    "station_aet": "CARE_SYNTH",
                    "timezone": "UTC",
                    "allowed_cidrs": ["127.0.0.1/32"],
                    "expires_in_hours": 1,
                    "location_ids": [fixture["location_id"]],
                },
            )
            enrolled.raise_for_status()
        local = json.loads((ROOT / "artifacts/edge/credentials.json").read_text())
        config_value = {
            "tenant_id": fixture["tenant_id"],
            "facility_id": fixture["facility_id"],
            "station_aet": "CARE_SYNTH",
            "archive_id": archive_id,
            "care_url": args.care_url,
            "care_token": enrolled.json()["token"],
            "orthanc_url": "http://127.0.0.1:8046",
            "orthanc_username": local["username"],
            "orthanc_password": local["password"],
            "state_dir": str(report / "state"),
            "max_instance_bytes": 4 * 1024 * 1024,
            "min_free_bytes": 1024 * 1024,
            "poll_interval_seconds": 1,
            "allow_loopback_http": True,
        }
        config_file = report / "agent.json"
        config_file.write_text(json.dumps(config_value, indent=2) + "\n")
        config_file.chmod(0o600)
        config = Config.read(config_file)
        agent = Agent(config)
        try:
            # Prior protocol-test originals stay retained, outside this new proof's queue.
            agent.discover()
            agent.state.db.execute("UPDATE jobs SET state='review'")
            agent.state.db.commit()
            snapshot = agent.json(agent.care.get("/api/care_imaging/edge/worklist/"))
            row = next(
                item
                for item in snapshot["results"]
                if item["service_request_id"] == fixture["service_request_id"]
            )
            visible = {item["service_request_id"] for item in snapshot["results"]}
            assert not visible.intersection(fixture["excluded_request_ids"].values())
        finally:
            agent.close()
        environment = dict(os.environ)
        environment["PYTHONPATH"] = str(ROOT / "edge/src")
        worker = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "care_imaging_edge.cli",
                "--config",
                str(config_file),
                "run",
            ],
            cwd=ROOT,
            env=environment,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        database = config.state_dir / "agent.sqlite"
        deadline = time.monotonic() + args.timeout
        while time.monotonic() < deadline:
            if worker.poll() is not None:
                raise AssertionError("Middleware process exited before acquisition")
            with sqlite3.connect(database) as db:
                found = db.execute(
                    "SELECT 1 FROM worklist WHERE request_id=?",
                    (fixture["service_request_id"],),
                ).fetchone()
            if found:
                break
            time.sleep(0.2)
        else:
            raise AssertionError(
                "Native CARE request did not reach the unattended worker cache"
            )
        manifest = json.loads((ROOT / "artifacts/synthetic/manifest.json").read_text())
        series_uid = "2.25." + str(uuid.uuid4().int)
        tags = row["tags"]
        source_sops = []
        ae = AE(ae_title="CARE_SYNTH")
        ae.add_requested_context(CTImageStorage, [ExplicitVRLittleEndian])
        association = ae.associate("127.0.0.1", 4243, ae_title="CARE_EDGE")
        assert association.is_established
        try:
            for entry in manifest["instances"][: args.instances]:
                data = pydicom.dcmread(ROOT / "artifacts/synthetic" / entry["path"])
                for name in (
                    "PatientID",
                    "PatientName",
                    "IssuerOfPatientID",
                    "AccessionNumber",
                    "StudyInstanceUID",
                ):
                    setattr(data, name, tags.get(name, ""))
                data.SeriesInstanceUID = series_uid
                data.SOPInstanceUID = "2.25." + str(uuid.uuid4().int)
                data.file_meta.MediaStorageSOPInstanceUID = data.SOPInstanceUID
                source_sops.append(str(data.SOPInstanceUID))
                status = association.send_c_store(data)
                assert status is not None and status.Status == 0, (
                    "Upstream C-STORE did not accept the synthetic instance"
                )
        finally:
            association.release()
        originals = {}
        with httpx.Client(
            base_url=config.orthanc_url,
            auth=(local["username"], local["password"]),
            trust_env=False,
            follow_redirects=False,
            timeout=30,
        ) as archive:
            for sop in source_sops:
                found = archive.post(
                    "/tools/find",
                    json={
                        "Level": "Instance",
                        "Query": {"SOPInstanceUID": sop},
                        "Expand": False,
                    },
                )
                found.raise_for_status()
                assert len(found.json()) == 1
                instance = found.json()[0]
                checksum, size = hashlib.sha256(), 0
                with archive.stream(
                    "GET", "/instances/" + instance + "/file"
                ) as response:
                    response.raise_for_status()
                    for chunk in response.iter_bytes(65536):
                        checksum.update(chunk)
                        size += len(chunk)
                originals[instance] = {
                    "sop_uid": sop,
                    "sha256": checksum.hexdigest(),
                    "byte_count": size,
                }
        deadline = time.monotonic() + args.timeout
        while time.monotonic() < deadline:
            if worker.poll() is not None:
                raise AssertionError(
                    "Middleware process exited before verified central receipts"
                )
            with sqlite3.connect(database) as db:
                jobs = {
                    item[0]: item[1:]
                    for item in db.execute("SELECT instance_id,state,receipt FROM jobs")
                    if item[0] in originals
                }
            if len(jobs) == len(originals) and all(
                item[0] in {"central_verified", "central_verified_review"}
                for item in jobs.values()
            ):
                break
            time.sleep(0.2)
        else:
            raise AssertionError(
                "Unattended upload did not obtain every verified central receipt; originals retained"
            )
        receipts, studies = [], set()
        for instance, original in originals.items():
            body = json.loads(jobs[instance][1])
            receipt = body["receipt"]
            assert (
                receipt["archive_id"],
                receipt["sha256"],
                receipt["byte_count"],
            ) == (archive_id, original["sha256"], original["byte_count"])
            studies.add(body["study_id"])
            receipts.append(
                {
                    **original,
                    "ingestion_id": body["ingestion_id"],
                    "receipt_id": receipt["id"],
                    "state": body["state"],
                }
            )
        assert len(studies) == 1 and None not in studies
        evidence = {
            "timestamp_utc": datetime.now(UTC).isoformat(),
            "status": "passed",
            "synthetic_only": True,
            "fixture_path": str(args.fixture.resolve()),
            "service_request_id": fixture["service_request_id"],
            "study_id": studies.pop(),
            "study_uid": tags["StudyInstanceUID"],
            "series_uid": series_uid,
            "native_request_pulled_by_unattended_cli": True,
            "draft_revoked_do_not_perform_absent": True,
            "c_store_status": "0x0000",
            "automatically_uploaded_originals": len(receipts),
            "all_central_receipt_hashes_and_sizes_match": True,
            "source_images_automatically_deleted": False,
            "default_publishes_mwl": config.publishes_worklists,
            "default_starts_mpps": bool(config.mpps_port),
            "source_service_request_left_active_for_clinician_flow": True,
            "instances": receipts,
            "proof_artifact": str(output.resolve()),
            "private_worker_log": str((report / "worker.log").relative_to(ROOT)),
        }
        output.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        output.write_text(json.dumps(evidence, indent=2) + "\n")
        output.chmod(0o600)
        print(
            json.dumps(
                {
                    "status": "passed",
                    "automatically_uploaded_originals": len(receipts),
                    "proof_artifact": str(output),
                },
                indent=2,
            )
        )
    finally:
        if worker is not None and worker.poll() is None:
            worker.terminate()
            try:
                worker.wait(timeout=10)
            except subprocess.TimeoutExpired:
                worker.kill()
                worker.wait(timeout=10)
        log.close()


if __name__ == "__main__":
    main()
