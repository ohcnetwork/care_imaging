"""Generated CT instances and opt-in credentials for local Orthanc tests."""

import json
import os
from pathlib import Path
from unittest import skipUnless
from uuid import uuid4

from care_imaging.tests.test_profiles import instance


def generated_ct(patient_id, issuer, accession, *, study_uid=None):
    ds = instance("CT")
    ds.StudyInstanceUID = study_uid or f"2.25.{uuid4().int}"
    ds.SeriesInstanceUID = f"2.25.{uuid4().int}"
    ds.SOPInstanceUID = f"2.25.{uuid4().int}"
    ds.file_meta.MediaStorageSOPInstanceUID = ds.SOPInstanceUID
    ds.PatientID = str(patient_id)
    ds.PatientName = "SYNTHETIC^CT"
    ds.IssuerOfPatientID = issuer
    ds.AccessionNumber = accession
    # Exercise payload size limits and truncation within the pixel data.
    ds.Rows = ds.Columns = 32
    ds.PixelData = bytes(ds.Rows * ds.Columns * 2)
    return ds


requires_archive = skipUnless(
    os.environ.get("CARE_IMAGING_TEST_ARCHIVE_PROFILE"),
    "Set CARE_IMAGING_TEST_ARCHIVE_PROFILE to run the local Orthanc tests",
)


def archive_credentials():
    profile = os.environ["CARE_IMAGING_TEST_ARCHIVE_PROFILE"]
    if profile not in {"seaweed", "enterprise"}:
        raise RuntimeError("Choose the local seaweed or enterprise archive fixture")
    path = Path(__file__).resolve().parents[2] / "artifacts" / profile / "secrets.json"
    archive = json.loads(path.read_text())["archives"]["a"]
    if archive["url"] not in {"http://127.0.0.1:8048", "http://127.0.0.1:8043"}:
        raise RuntimeError("Expected an isolated loopback test archive")
    return archive
