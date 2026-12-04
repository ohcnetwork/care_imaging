#!/usr/bin/env python3
"""Actual asynchronous N-ACTION / N-EVENT-REPORT exchange with upstream Orthanc."""

import json
import threading
import uuid
from datetime import UTC, datetime

from protocols import AET, HOST, PORT, ROOT
from pydicom.dataset import Dataset
from pynetdicom import AE, evt
from pynetdicom.sop_class import (
    CTImageStorage,
    StorageCommitmentPushModel,
    StorageCommitmentPushModelInstance,
)


def main():
    assert AET == "CARE_COMMIT", (
        "Run inside the private simulator container for reverse callback reachability"
    )
    manifest = json.loads((ROOT / "artifacts/synthetic/manifest.json").read_text())
    known = manifest["instances"][0]["sop_uid"]
    missing = "2.25." + str(uuid.uuid4().int)
    transaction = "2.25." + str(uuid.uuid4().int)
    completed = threading.Event()
    reports = []

    def report(event):
        reports.append(event.event_information)
        completed.set()
        return 0x0000, None

    ae = AE(ae_title=AET)
    ae.require_called_aet = True
    ae.require_calling_aet = ["CARE_EDGE"]
    ae.add_supported_context(StorageCommitmentPushModel)
    ae.add_requested_context(StorageCommitmentPushModel)
    server = ae.start_server(
        ("0.0.0.0", 11113), block=False, evt_handlers=[(evt.EVT_N_EVENT_REPORT, report)]
    )
    request = Dataset()
    request.TransactionUID = transaction
    request.ReferencedSOPSequence = []
    for uid in (known, missing):
        item = Dataset()
        item.ReferencedSOPClassUID = CTImageStorage
        item.ReferencedSOPInstanceUID = uid
        request.ReferencedSOPSequence.append(item)
    assoc = ae.associate(HOST, PORT, ae_title="CARE_EDGE")
    assert assoc.is_established
    status, _ = assoc.send_n_action(
        request, 1, StorageCommitmentPushModel, StorageCommitmentPushModelInstance
    )
    assert status.Status == 0x0000
    assoc.release()
    assert completed.wait(30), "Orthanc N-EVENT-REPORT callback not received"
    server.shutdown()
    ds = reports[0]
    assert str(ds.TransactionUID) == transaction
    good = [
        str(row.ReferencedSOPInstanceUID) for row in ds.get("ReferencedSOPSequence", [])
    ]
    failed = [
        str(row.ReferencedSOPInstanceUID) for row in ds.get("FailedSOPSequence", [])
    ]
    assert good == [known] and failed == [missing]
    evidence = {
        "timestamp_utc": datetime.now(UTC).isoformat(),
        "n_action_status": "0x0000",
        "n_event_report_received": True,
        "existing_instance_success_count": len(good),
        "missing_instance_failure_count": len(failed),
        "scope": "Orthanc default index-presence Storage Commitment behavior; NOT object-hash recovery or central durable custody",
        "object_loss_recovery_tested": False,
        "central_storage_commitment_proven": False,
    }
    (ROOT / "artifacts/edge/storage-commitment.json").write_text(
        json.dumps(evidence, indent=2) + "\n"
    )
    print(json.dumps(evidence, indent=2))


if __name__ == "__main__":
    main()
