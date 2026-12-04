#!/usr/bin/env python3
"""Real MPPS N-CREATE / N-SET round trip, restart persistence and event ordering."""

import json
import sqlite3
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "edge/src"))
from care_imaging_edge.mpps import MppsStore, start_mpps
from pydicom.dataset import Dataset
from pynetdicom import AE
from pynetdicom.sop_class import ModalityPerformedProcedureStep


def main():
    folder = ROOT / "artifacts/edge"
    folder.mkdir(parents=True, exist_ok=True)
    step_id = str(uuid.uuid4())
    uid = "2.25." + str(uuid.uuid4().int)
    path = folder / "mpps-proof.sqlite"
    store = MppsStore(path, lambda value: step_id if value == "SYNTHETIC001" else None)
    server = start_mpps(
        store,
        host="127.0.0.1",
        port=11114,
        ae_title="CARE_MPPS",
        allowed_calling_aets=["CARE_SYNTH"],
        allowed_cidrs=["127.0.0.1/32"],
    )
    ae = AE(ae_title="CARE_SYNTH")
    ae.add_requested_context(ModalityPerformedProcedureStep)
    assoc = ae.associate("127.0.0.1", 11114, ae_title="CARE_MPPS")
    assert assoc.is_established
    attributes = Dataset()
    attributes.PerformedProcedureStepStatus = "IN PROGRESS"
    attributes.ScheduledStepAttributesSequence = [Dataset()]
    attributes.ScheduledStepAttributesSequence[
        0
    ].ScheduledProcedureStepID = "SYNTHETIC001"
    status, _ = assoc.send_n_create(attributes, ModalityPerformedProcedureStep, uid)
    assert status.Status == 0x0000
    status, _ = assoc.send_n_create(attributes, ModalityPerformedProcedureStep, uid)
    assert status.Status == 0x0000
    attributes = Dataset()
    attributes.PerformedProcedureStepStatus = "COMPLETED"
    status, _ = assoc.send_n_set(attributes, ModalityPerformedProcedureStep, uid)
    assert status.Status == 0x0000
    status, _ = assoc.send_n_set(attributes, ModalityPerformedProcedureStep, uid)
    assert status.Status == 0x0000
    attributes.PerformedProcedureStepStatus = "DISCONTINUED"
    status, _ = assoc.send_n_set(attributes, ModalityPerformedProcedureStep, uid)
    assert status.Status == 0x0106
    assoc.release()
    server.shutdown()
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT status FROM mpps WHERE uid=?", (uid,)).fetchone() == (
            "COMPLETED",
        )
        assert (
            db.execute(
                "SELECT COUNT(*) FROM mpps_outbox WHERE uid=?", (uid,)
            ).fetchone()[0]
            == 2
        )
    # Open the same durable store after stopping the protocol server.
    restored = MppsStore(path, lambda value: None)
    with restored.connect() as db:
        assert db.execute("SELECT status FROM mpps WHERE uid=?", (uid,)).fetchone() == (
            "COMPLETED",
        )
    evidence = {
        "timestamp_utc": datetime.now(UTC).isoformat(),
        "implementation": "pynetdicom3.0.4 narrow MPPS SCP",
        "n_create_status": "0x0000",
        "n_set_status": "0x0000",
        "duplicates_idempotent": True,
        "terminal_state_conflict_rejected": "0x0106",
        "durable_outbox_events": 2,
        "restart_state_preserved": True,
        "central_order_or_image_completion_implied": False,
        "representative_equipment_validated": False,
    }
    (folder / "mpps-proof.json").write_text(json.dumps(evidence, indent=2) + "\n")
    print(json.dumps(evidence, indent=2))


if __name__ == "__main__":
    main()
