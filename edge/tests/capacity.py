#!/usr/bin/env python3
"""Orthanc Reject storage mode refuses a new over-capacity object without eviction."""

import json
import uuid
from datetime import UTC, datetime

import pydicom
from protocols import AET, HOST, PORT, ROOT, call
from pynetdicom import AE
from pynetdicom.sop_class import CTImageStorage


def main():
    system = call("/system")
    # The private proof profile has a deliberately tiny 1 MB archive quota.
    assert system["Name"] == "Synthetic facility edge"
    stats_before = call("/statistics")
    original_count = int(stats_before["CountInstances"])
    manifest = json.loads((ROOT / "artifacts/synthetic/manifest.json").read_text())
    source = ROOT / "artifacts/synthetic" / manifest["instances"][0]["path"]
    ds = pydicom.dcmread(source)
    ds.SOPInstanceUID = "2.25." + str(uuid.uuid4().int)
    ds.file_meta.MediaStorageSOPInstanceUID = ds.SOPInstanceUID
    ds.Rows = ds.Columns = 1024
    ds.PixelData = b"\0\0" * (1024 * 1024)
    ae = AE(ae_title=AET)
    ae.add_requested_context(CTImageStorage)
    assoc = ae.associate(HOST, PORT, ae_title="CARE_EDGE")
    assert assoc.is_established
    status = assoc.send_c_store(ds)
    assoc.release()
    assert status.Status == 0xA700, (
        f"Expected out-of-resources, received {status.Status:#x}"
    )
    stats_after = call("/statistics")
    assert int(stats_after["CountInstances"]) == original_count
    evidence = {
        "timestamp_utc": datetime.now(UTC).isoformat(),
        "configured_archive_quota_megabytes": 1,
        "oversized_instance_pixel_bytes": len(ds.PixelData),
        "c_store_status": "0xA700",
        "original_instance_count_preserved": original_count,
        "patient_recycling_enabled": False,
        "real_disk_full_or_power_loss_tested": False,
    }
    (ROOT / "artifacts/edge/capacity-proof.json").write_text(
        json.dumps(evidence, indent=2) + "\n"
    )
    print(json.dumps(evidence, indent=2))


if __name__ == "__main__":
    main()
