#!/usr/bin/env python3
"""Generate a deterministic, entirely synthetic CT stack; no clinical data input."""

import hashlib
import json
import math
import sys
import uuid
from array import array
from pathlib import Path

from pydicom.dataset import FileDataset, FileMetaDataset
from pydicom.uid import CTImageStorage, ExplicitVRLittleEndian

FIXTURE_NAMESPACE = uuid.UUID("b2683fb8-991a-43d7-b19b-24d40cc89755")


def fixture_uid(name):
    return "2.25." + str(uuid.uuid5(FIXTURE_NAMESPACE, "CAREIMG_SYNTH_1:" + name).int)


STUDY_UID = fixture_uid("study")
SERIES_UID = fixture_uid("series")


def generate(output: Path) -> dict:
    output.mkdir(parents=True, exist_ok=True)
    manifest_path = output / "manifest.json"
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text())
        for entry in manifest["instances"]:
            name = entry["path"]
            if Path(name).name != name:
                raise ValueError("Synthetic manifest contains an invalid path")
            path = output / name
            with path.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
            if digest != entry["sha256"] or path.stat().st_size != entry["size"]:
                raise ValueError(
                    "Existing synthetic fixture changed; use a fresh directory and new UIDs"
                )
        return manifest
    if list(output.glob("*.dcm")):
        raise ValueError("Refusing to overwrite unmanifested DICOM files")
    files = []
    for index in range(16):
        sop = fixture_uid(f"instance-{index}")
        meta = FileMetaDataset()
        meta.MediaStorageSOPClassUID = CTImageStorage
        meta.MediaStorageSOPInstanceUID = sop
        meta.TransferSyntaxUID = ExplicitVRLittleEndian
        meta.ImplementationClassUID = fixture_uid("implementation")
        meta.ImplementationVersionName = "CAREIMG_SYNTH_1"
        ds = FileDataset(None, {}, file_meta=meta, preamble=b"\0" * 128)
        ds.SOPClassUID, ds.SOPInstanceUID = CTImageStorage, sop
        ds.StudyInstanceUID, ds.SeriesInstanceUID = STUDY_UID, SERIES_UID
        ds.PatientName, ds.PatientID = "TEST^SYNTHETIC", "CARE-IMAGING-SYNTHETIC-001"
        ds.PatientBirthDate, ds.PatientSex = "20000101", "O"
        ds.StudyDate = ds.SeriesDate = ds.AcquisitionDate = ds.ContentDate = "20260101"
        ds.StudyTime = ds.SeriesTime = ds.AcquisitionTime = ds.ContentTime = "120000"
        ds.AccessionNumber, ds.StudyID = "SYNTHETIC001", "M0"
        ds.StudyDescription, ds.SeriesDescription = (
            "Synthetic test phantom",
            "Synthetic CT phantom",
        )
        ds.Modality, ds.Manufacturer = "CT", "CARE Imaging synthetic generator"
        ds.SeriesNumber, ds.InstanceNumber = 1, index + 1
        ds.FrameOfReferenceUID = fixture_uid("frame-of-reference")
        ds.ImageType = ["ORIGINAL", "PRIMARY", "AXIAL"]
        ds.ImagePositionPatient = [0, 0, index * 2]
        ds.ImageOrientationPatient = [1, 0, 0, 0, 1, 0]
        ds.PixelSpacing, ds.SliceThickness, ds.SpacingBetweenSlices = [1, 1], 2, 2
        ds.Rows = ds.Columns = 128
        ds.SamplesPerPixel, ds.PhotometricInterpretation = 1, "MONOCHROME2"
        ds.BitsAllocated, ds.BitsStored, ds.HighBit, ds.PixelRepresentation = (
            16,
            16,
            15,
            1,
        )
        ds.RescaleIntercept, ds.RescaleSlope, ds.RescaleType = 0, 1, "HU"
        ds.WindowCenter, ds.WindowWidth = 40, 400
        values = array("h")
        for y in range(128):
            for x in range(128):
                radius = math.hypot(x - 64, y - 64)
                value = -1000 if radius > 52 else (x - 64) * 3 + index
                if math.hypot(x - 45, y - 50) < 12:
                    value = 800
                if math.hypot(x - 82, y - 73) < 17:
                    value = -200
                values.append(value)
        if sys.byteorder != "little":
            values.byteswap()
        ds.PixelData = values.tobytes()
        path = output / f"ct-{index:03d}.dcm"
        ds.save_as(path, enforce_file_format=True)
        files.append(
            {
                "path": path.name,
                "sop_uid": sop,
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                "size": path.stat().st_size,
            }
        )
    manifest = {
        "provenance": "Generated mathematical phantom; no patient input; not for diagnosis",
        "fixture_version": 2,
        "implementation_version": "CAREIMG_SYNTH_1",
        "study_uid": STUDY_UID,
        "series_uid": SERIES_UID,
        "transfer_syntax": str(ExplicitVRLittleEndian),
        "instances": files,
    }
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


if __name__ == "__main__":
    generate(Path(sys.argv[1] if len(sys.argv) > 1 else "artifacts/synthetic"))
