#!/usr/bin/env python3
"""Opt-in real native CARE -> official Orthanc worklists -> guarded DICOM C-FIND."""

import argparse
from datetime import UTC, datetime
import hashlib
import json
from pathlib import Path
import sys
import uuid

import httpx
from pydicom.dataset import Dataset
from pydicom.sequence import Sequence
from pynetdicom import AE
from pynetdicom.sop_class import ModalityWorklistInformationFind

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "edge/src"))
from care_imaging_edge.agent import Agent, Config  # noqa: E402
from care_imaging_edge.mwl import start_mwl  # noqa: E402


def source_hashes(archive):
    ids = archive.get("/instances")
    ids.raise_for_status()
    assert len(ids.json()) <= 1000
    result = {}
    for instance in ids.json():
        digest, size = hashlib.sha256(), 0
        with archive.stream("GET", "/instances/" + instance + "/file") as response:
            response.raise_for_status()
            for chunk in response.iter_bytes(65536):
                size += len(chunk)
                assert size <= 4 * 1024 * 1024
                digest.update(chunk)
        result[instance] = {"sha256": digest.hexdigest(), "byte_count": size}
    return result


def query(station):
    ae = AE(ae_title="CARE_SYNTH")
    ae.add_requested_context(ModalityWorklistInformationFind)
    association = ae.associate("127.0.0.1", 4244, ae_title="CARE_WORKLIST")
    assert association.is_established
    identifier = Dataset()
    for name in (
        "PatientID",
        "PatientName",
        "IssuerOfPatientID",
        "AccessionNumber",
        "StudyInstanceUID",
    ):
        setattr(identifier, name, "")
    step = Dataset()
    step.ScheduledStationAETitle = station
    step.Modality = "CT"
    step.ScheduledProcedureStepID = ""
    identifier.ScheduledProcedureStepSequence = Sequence([step])
    rows, final = [], None
    try:
        for status, dataset in association.send_c_find(
            identifier, ModalityWorklistInformationFind
        ):
            assert status is not None
            if status.Status in {0xFF00, 0xFF01}:
                rows.append(dataset)
            else:
                final = status.Status
    finally:
        association.release()
    return rows, final


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--relay", type=Path, default=ROOT / "artifacts/native/relay-a.json"
    )
    parser.add_argument(
        "--output", type=Path, default=ROOT / "artifacts/native/mwl-a.json"
    )
    args = parser.parse_args()
    if args.output.exists():
        raise SystemExit("Choose a new result path; earlier MWL evidence is preserved")
    relay = json.loads(args.relay.read_text())
    fixture = json.loads(Path(relay["fixture_path"]).read_text())
    assert fixture["synthetic_only"] is True and fixture["tenant_id"] == "synthetic-a"
    prior = ROOT / relay["private_worker_log"]
    values = json.loads((prior.parent / "agent.json").read_text())
    directory = ROOT / "artifacts/edge" / ("native-mwl-" + uuid.uuid4().hex)
    directory.mkdir(mode=0o700)
    values.update(
        {
            "state_dir": str(directory / "state"),
            "publish_mwl": True,
            "mwl_host": "127.0.0.1",
            "mwl_port": 4244,
            "mwl_aet": "CARE_WORKLIST",
            "mwl_allowed_aets": ["CARE_SYNTH"],
            "mwl_allowed_cidrs": ["127.0.0.1/32"],
            "upstream_dicom_host": "127.0.0.1",
            "upstream_dicom_port": 4243,
        }
    )
    config_file = directory / "agent.json"
    config_file.write_text(json.dumps(values, indent=2) + "\n")
    config_file.chmod(0o600)
    config = Config.read(config_file)
    assert (
        config.care_url == "http://127.0.0.1:9000"
        and config.orthanc_url == "http://127.0.0.1:8046"
    )
    agent, listener = Agent(config), None
    originals, existing_worklists = {}, set()
    try:
        originals = source_hashes(agent.archive)
        existing = agent.json(
            agent.archive.get("/worklists/", params={"format": "Simplify"})
        )
        existing_worklists = {row["ID"] for row in existing}
        snapshot = agent.json(agent.care.get("/api/care_imaging/edge/worklist/"))
        native = next(
            row
            for row in snapshot["results"]
            if row["service_request_id"] == fixture["service_request_id"]
        )
        assert native["id"] == fixture["service_request_id"]
        expected = native["tags"]
        assert expected["IssuerOfPatientID"] == "CARE-SYNTHETIC-A"
        assert agent.sync_worklist() >= 1
        listener = start_mwl(
            state_dir=config.state_dir,
            station_aet=config.station_aet,
            host=config.mwl_host,
            port=config.mwl_port,
            ae_title=config.mwl_aet,
            allowed_calling_aets=config.mwl_allowed_aets,
            allowed_cidrs=config.mwl_allowed_cidrs,
            upstream_host=config.upstream_dicom_host,
            upstream_port=config.upstream_dicom_port,
        )
        rows, final = query("CARE_SYNTH")
        assert final == 0 and len(rows) == 1
        received = rows[0]
        for name in (
            "PatientID",
            "IssuerOfPatientID",
            "AccessionNumber",
            "StudyInstanceUID",
        ):
            assert str(getattr(received, name)) == str(expected[name]), name
        assert (
            str(received.ScheduledProcedureStepSequence[0].ScheduledStationAETitle)
            == "CARE_SYNTH"
        )
        rejected, status = query("ANOTHER_STATION")
        assert not rejected and status == 0xA900
        assert source_hashes(agent.archive) == originals
        seed = json.loads((ROOT / "artifacts/integration/seed-a.json").read_text())
        with httpx.Client(
            base_url=config.care_url,
            trust_env=False,
            follow_redirects=False,
            timeout=20,
        ) as care:
            login = care.post(
                "/api/v1/auth/login/",
                json={"username": seed["username"], "password": seed["password"]},
            )
            login.raise_for_status()
            care.headers["Authorization"] = "Bearer " + login.json()["access"]
            current = care.get(
                f"/api/v1/facility/{fixture['facility_id']}/service_request/{fixture['service_request_id']}/"
            )
            current.raise_for_status()
            assert current.json()["status"] == "active"
        result = {
            "timestamp_utc": datetime.now(UTC).isoformat(),
            "status": "passed",
            "scope": "Generated native CARE request and actual official Orthanc Worklists1.0.0 plus guarded pynetdicom C-FIND; not representative equipment conformance",
            "source_fixture": str(Path(relay["fixture_path"]).relative_to(ROOT)),
            "optional_explicit_configuration": True,
            "default_base_changed": False,
            "native_service_request_id_is_worklist_reference": True,
            "c_find_final_status": "0x0000",
            "matching_rows": len(rows),
            "patient_id_issuer_accession_study_and_station_verified": True,
            "wrong_station_rejected": "0xA900",
            "source_native_request_left_active": True,
            "existing_original_count": len(originals),
            "all_existing_original_hashes_and_sizes_unchanged": True,
            "private_config": str(config_file.relative_to(ROOT)),
        }
        args.output.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, indent=2) + "\n")
        args.output.chmod(0o600)
        print(json.dumps(result, indent=2))
    finally:
        if listener is not None:
            listener.shutdown()
        for (local_id,) in agent.state.db.execute(
            "SELECT local_id FROM worklist"
        ).fetchall():
            if local_id and local_id not in existing_worklists:
                response = agent.archive.delete("/worklists/" + local_id)
                assert response.status_code in {200, 404}
        agent.close()


if __name__ == "__main__":
    main()
