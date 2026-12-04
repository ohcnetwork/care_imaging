#!/usr/bin/env python3
"""Real MWL relay fails closed on expired lease, cancellation, agent stop and restart."""

import json
import subprocess
import sys
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

from pydicom.dataset import Dataset
from pynetdicom import AE
from pynetdicom.sop_class import ModalityWorklistInformationFind

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "edge/src"))
from care_imaging_edge.agent import Config, State
from care_imaging_edge.mwl import boot_identity, start_mwl
from protocols import call, wait_ready


def query(
    patient, *, station="", port=4244, called="CARE_WORKLIST", caller="CARE_SYNTH"
):
    ae = AE(ae_title=caller)
    ae.acse_timeout = 3
    ae.dimse_timeout = 3
    ae.network_timeout = 3
    ae.add_requested_context(ModalityWorklistInformationFind)
    assoc = ae.associate("127.0.0.1", port, ae_title=called)
    if not assoc.is_established:
        return [], None
    ds = Dataset()
    ds.PatientID = patient
    ds.PatientName = ""
    ds.StudyInstanceUID = ""
    step = Dataset()
    step.ScheduledStationAETitle = station
    step.ScheduledProcedureStepID = ""
    step.Modality = "CT"
    ds.ScheduledProcedureStepSequence = [step]
    results = list(assoc.send_c_find(ds, ModalityWorklistInformationFind))
    matches = [
        row
        for status, row in results
        if status is not None
        and hasattr(status, "Status")
        and status.Status in (0xFF00, 0xFF01)
    ]
    final = (
        results[-1][0].Status if results and hasattr(results[-1][0], "Status") else None
    )
    assoc.release()
    return matches, final


def main():
    wait_ready()
    config = Config(
        tenant_id="synthetic-lease-test",
        facility_id=str(uuid.uuid4()),
        station_aet="CARE_SYNTH",
        archive_id="orthanc-a",
        care_url="http://127.0.0.1:9000",
        care_token="unused-by-private-lease-test",
        orthanc_url="http://127.0.0.1:8046",
        orthanc_username="unused",
        orthanc_password="unused",
        state_dir=ROOT / "artifacts/edge" / ("lease-" + uuid.uuid4().hex),
    )
    state = State(config)
    patient = "LEASE-SYNTH-" + uuid.uuid4().hex[:12]
    study = "2.25." + str(uuid.uuid4().int)
    short = uuid.uuid4().hex[:16]
    tags = {
        "PatientID": patient,
        "PatientName": "TEST^LEASE",
        "StudyInstanceUID": study,
        "ScheduledProcedureStepSequence": [
            {
                "ScheduledStationAETitle": "CARE_SYNTH",
                "ScheduledProcedureStepID": short,
                "ScheduledProcedureStepStartDate": datetime.now(UTC).strftime("%Y%m%d"),
                "ScheduledProcedureStepStartTime": "120000",
                "Modality": "CT",
            }
        ],
    }
    created = call("/worklists/create", {"Tags": tags})
    other = json.loads(json.dumps(tags))
    other["StudyInstanceUID"] = "2.25." + str(uuid.uuid4().int)
    call("/worklists/create", {"Tags": other})
    state.db.execute(
        "INSERT INTO worklist VALUES(?,?,?,?,?,?)",
        (
            str(uuid.uuid4()),
            created["ID"],
            short,
            study,
            "lease-test",
            time.time() + 60,
        ),
    )
    state.db.execute(
        "INSERT INTO metadata VALUES('worklist_lease',?)", (str(time.time() + 60),)
    )
    state.db.execute(
        "INSERT INTO metadata VALUES('worklist_deadline',?)",
        (str(time.monotonic() + 60),),
    )
    state.db.execute(
        "INSERT INTO metadata VALUES('worklist_boot',?)", (boot_identity(),)
    )
    state.db.commit()

    def start():
        return start_mwl(
            state_dir=config.state_dir,
            station_aet="CARE_SYNTH",
            host="127.0.0.1",
            port=4244,
            ae_title="CARE_WORKLIST",
            allowed_calling_aets=["CARE_SYNTH"],
            allowed_cidrs=["127.0.0.1/32"],
            upstream_host="127.0.0.1",
            upstream_port=4243,
        )

    server = start()
    try:
        rows, final = query(patient)
        assert final == 0 and len(rows) == 1 and str(rows[0].StudyInstanceUID) == study
        rows, final = query(patient, station="OTHER_STATION")
        assert not rows and final == 0xA900
        rows, final = query(patient, caller="UNREGISTERED")
        assert not rows and final is None
        # The modality may store images to Orthanc but cannot bypass the lease gateway for MWL.
        rows, final = query(patient, port=4243, called="CARE_EDGE")
        assert not rows and final != 0
        state.db.execute(
            "UPDATE metadata SET value=? WHERE key='worklist_lease'",
            (str(time.time() - 1),),
        )
        state.db.commit()
        rows, final = query(patient)
        assert not rows and final == 0xA700
        server.shutdown()
        server = None
        rows, final = query(patient)
        assert not rows and final is None
        # Restart from persisted expired lease: no cached row becomes authorized.
        server = start()
        rows, final = query(patient)
        assert not rows and final == 0xA700
        state.db.execute(
            "UPDATE metadata SET value=? WHERE key='worklist_lease'",
            (str(time.time() + 60),),
        )
        state.db.commit()
        rows, final = query(patient)
        assert len(rows) == 1 and final == 0
        state.db.execute(
            "UPDATE metadata SET value=? WHERE key='worklist_deadline'",
            (str(time.monotonic() - 1),),
        )
        state.db.commit()
        rows, final = query(patient)
        assert not rows and final == 0xA700
        state.db.execute(
            "UPDATE metadata SET value=? WHERE key='worklist_deadline'",
            (str(time.monotonic() + 60),),
        )
        state.db.execute(
            "UPDATE metadata SET value='previous-system-boot' WHERE key='worklist_boot'"
        )
        state.db.commit()
        rows, final = query(patient)
        assert not rows and final == 0xA700
        state.db.execute(
            "UPDATE metadata SET value=? WHERE key='worklist_boot'", (boot_identity(),)
        )
        state.db.commit()
        # Remove only the managed step; an untracked same-station row never leaks.
        state.db.execute("DELETE FROM worklist")
        state.db.commit()
        rows, final = query(patient)
        assert not rows and final == 0
        server.shutdown()
        server = None
        state.db.execute(
            "UPDATE metadata SET value=? WHERE key='worklist_lease'",
            (str(time.time() + 60),),
        )
        state.db.commit()

        def worker():
            process = subprocess.Popen(
                [
                    sys.executable,
                    str(ROOT / "edge/tests/mwl_subprocess.py"),
                    str(config.state_dir),
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
            )
            assert process.stdout.readline().strip() == "ready"
            return process

        process = worker()
        rows, final = query(patient)
        assert final == 0
        process.kill()
        process.wait(timeout=10)
        rows, final = query(patient)
        assert not rows and final is None
        state.db.execute(
            "UPDATE metadata SET value=? WHERE key='worklist_lease'",
            (str(time.time() - 1),),
        )
        state.db.commit()
        process = worker()
        try:
            rows, final = query(patient)
            assert not rows and final == 0xA700
        finally:
            process.kill()
            process.wait(timeout=10)
        evidence = {
            "timestamp_utc": datetime.now(UTC).isoformat(),
            "upstream_matching": "official Orthanc Worklists1.0.0",
            "lease_boundary": "narrow pynetdicom C-FIND relay, station and study/step membership",
            "authorized_row_count": 1,
            "untracked_same_station_study_excluded": True,
            "wrong_station_rejected": "0xA900",
            "unknown_ae_rejected": True,
            "direct_modality_mwl_bypass_denied": True,
            "expired_lease_rejected": "0xA700",
            "monotonic_deadline_enforced": True,
            "changed_system_boot_identity_denied": True,
            "stopped_agent_no_listener": True,
            "sigkill_worker_no_listener": True,
            "process_restart_expired_lease_rejected": True,
            "restart_expired_lease_still_rejected": True,
            "cancelled_managed_step_removed": True,
            "dicom_tls_tested": False,
            "representative_equipment_validated": False,
        }
        (ROOT / "artifacts/edge/mwl-lease-proof.json").write_text(
            json.dumps(evidence, indent=2) + "\n"
        )
        print(json.dumps(evidence, indent=2))
    finally:
        if server:
            server.shutdown()
        state.close()


if __name__ == "__main__":
    main()
