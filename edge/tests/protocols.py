#!/usr/bin/env python3
"""Real DICOM networking probe against upstream Orthanc + Worklists plugin."""

import base64
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path

import pydicom
from pydicom.dataset import Dataset, FileMetaDataset
from pydicom.uid import ExplicitVRLittleEndian
from pynetdicom import AE
from pynetdicom.sop_class import (
    CTImageStorage,
    ModalityWorklistInformationFind,
    Verification,
)

ROOT = Path(__file__).resolve().parents[2]
BASE = os.environ.get("EDGE_BASE_URL", "http://127.0.0.1:8046")
HOST = os.environ.get("EDGE_DICOM_HOST", "127.0.0.1")
PORT = int(os.environ.get("EDGE_DICOM_PORT", "4243"))
AET = os.environ.get("EDGE_SIMULATOR_AET", "CARE_SYNTH")
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def ct_instance():
    """Stable synthetic source shared by C-STORE and Storage Commitment checks."""
    ds = Dataset()
    ds.file_meta = FileMetaDataset()
    ds.file_meta.TransferSyntaxUID = ExplicitVRLittleEndian
    ds.PatientID = "SYNTHETIC-EDGE"
    ds.StudyInstanceUID = "2.25.9001"
    ds.SeriesInstanceUID = "2.25.9002"
    ds.SOPInstanceUID = "2.25.9003"
    ds.SOPClassUID = CTImageStorage
    ds.Modality = "CT"
    ds.Rows = ds.Columns = 16
    ds.SamplesPerPixel = 1
    ds.PhotometricInterpretation = "MONOCHROME2"
    ds.BitsStored = ds.BitsAllocated = 16
    ds.HighBit = 15
    ds.PixelRepresentation = 0
    ds.PixelData = bytes(range(256)) * 2
    return ds


def call(path, data=None, method=None):
    credentials = json.loads((ROOT / "artifacts/edge/credentials.json").read_text())
    token = base64.b64encode(
        f"{credentials['username']}:{credentials['password']}".encode()
    ).decode()
    request = urllib.request.Request(
        BASE + path,
        data=json.dumps(data).encode() if data is not None else None,
        headers={"Authorization": "Basic " + token, "Content-Type": "application/json"},
        method=method,
    )
    with OPENER.open(request, timeout=20) as response:
        raw = response.read(2 * 1024 * 1024)
        return (
            json.loads(raw)
            if "application/json" in response.headers.get("Content-Type", "")
            else raw
        )


def associate(aet=AET):
    ae = AE(ae_title=aet)
    for sop in (Verification, CTImageStorage, ModalityWorklistInformationFind):
        ae.add_requested_context(sop)
    assoc = ae.associate(HOST, PORT, ae_title="CARE_EDGE")
    assert assoc.is_established, "Synthetic DICOM association failed"
    return assoc


def wait_ready():
    deadline = time.monotonic() + 60
    while True:
        try:
            return call("/system")
        except (OSError, urllib.error.URLError):
            if time.monotonic() > deadline:
                raise
            time.sleep(0.25)


def main():
    deadline = time.monotonic() + 60
    while True:
        try:
            system = call("/system")
            break
        except (OSError, urllib.error.URLError):
            if time.monotonic() > deadline:
                raise
            time.sleep(1)
    plugins = {
        name: call("/plugins/" + urllib.parse.quote(name))
        for name in call("/plugins")
        if not name.endswith(".js")
    }
    assert any(p.get("Version") == "1.0.0" for p in plugins.values()), (
        "Expected exact Worklists plugin"
    )
    patient = "EDGE-SYNTH-" + uuid.uuid4().hex[:12]
    tags = {
        "PatientID": patient,
        "IssuerOfPatientID": "CARE-SYNTHETIC",
        "PatientName": "TEST^EDGE",
        "AccessionNumber": "EDGE-SYNTH-001",
        "RequestedProcedureID": "EDGE-PROC-001",
        "RequestedProcedureDescription": "Generated synthetic CT",
        "ScheduledProcedureStepSequence": [
            {
                "ScheduledStationAETitle": AET,
                "Modality": "CT",
                "ScheduledProcedureStepStartDate": datetime.now(UTC).strftime("%Y%m%d"),
                "ScheduledProcedureStepStartTime": "120000",
                "ScheduledProcedureStepDescription": "Generated synthetic step",
                "ScheduledProcedureStepID": "EDGE-STEP-001",
            }
        ],
    }
    created = call("/worklists/create", {"Tags": tags})
    assert created.get("ID")
    other = json.loads(json.dumps(tags))
    other["ScheduledProcedureStepSequence"][0]["ScheduledStationAETitle"] = (
        "OTHER_STATION"
    )
    call("/worklists/create", {"Tags": other})
    assoc = associate()
    echo = assoc.send_c_echo()
    assert echo.Status == 0x0000
    query = Dataset()
    query.PatientID = patient
    query.PatientName = ""
    query.AccessionNumber = ""
    step = Dataset()
    step.Modality = "CT"
    step.ScheduledStationAETitle = ""
    step.ScheduledProcedureStepID = ""
    query.ScheduledProcedureStepSequence = [step]
    results = list(assoc.send_c_find(query, ModalityWorklistInformationFind))
    assert results[-1][0].Status == 0x0000
    matches = [ds for status, ds in results if status.Status in (0xFF00, 0xFF01)]
    assert len(matches) == 1 and matches[0].PatientID == patient
    assert matches[0].ScheduledProcedureStepSequence[0].ScheduledStationAETitle == AET
    ds = ct_instance()
    store = assoc.send_c_store(ds)
    assert store.Status == 0x0000
    assoc.release()
    # Exact original-byte custody in the local archive is separate from central custody.
    found = call(
        "/tools/find",
        {"Level": "Instance", "Query": {"SOPInstanceUID": str(ds.SOPInstanceUID)}},
    )
    assert len(found) == 1
    restored = call("/instances/" + found[0] + "/file")
    assert pydicom.dcmread(BytesIO(restored)).PixelData == ds.PixelData
    # Unknown AE title is rejected, even with the same test host address.
    unknown = AE(ae_title="UNREGISTERED")
    unknown.add_requested_context(Verification)
    bad = unknown.associate(HOST, PORT, ae_title="CARE_EDGE")
    rejected = not bad.is_established
    if bad.is_established:
        response = bad.send_c_echo()
        rejected = (
            response is None or not hasattr(response, "Status") or response.Status != 0
        )
        bad.release()
    assert rejected, "Unregistered modality could C-ECHO"
    report = {
        "timestamp_utc": datetime.now(UTC).isoformat(),
        "scope": "Synthetic real protocol exchange, not representative-equipment conformance or clinical custody",
        "orthanc_version": system["Version"],
        "plugins": plugins,
        "c_echo_status": "0x0000",
        "mwl_final_status": "0x0000",
        "mwl_matches": len(matches),
        "station_filter_excludes_other_station": True,
        "c_store_status": "0x0000",
        "local_pixel_bytes_identical": True,
        "unknown_ae_rejected": True,
        "encrypted_at_rest_verified": False,
        "dicom_tls_tested": False,
    }
    path = ROOT / "artifacts/edge" / ("protocols-" + AET.lower() + ".json")
    path.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({k: v for k, v in report.items() if k != "plugins"}, indent=2))


if __name__ == "__main__":
    main()
