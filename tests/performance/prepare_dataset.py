"""Create a new 20 MiB mathematical CT case through real CARE clinical APIs.

Append-only local synthetic fixture preparation. The baseline order, study,
patient fields, reports, archive objects and original DICOM files are untouched.
"""
import argparse
from array import array
from copy import deepcopy
import hashlib
import json
import math
import os
from pathlib import Path
import sys
import time
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen
import uuid

from pydicom import dcmread

ROOT = Path(__file__).resolve().parents[2]


def call(base, path, token=None, data=None, *, raw=None, content_type=None, extra=None):
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    if raw is None and data is not None:
        raw, content_type = json.dumps(data).encode(), "application/json"
    if content_type:
        headers["Content-Type"] = content_type
    headers.update(extra or {})
    request = Request(base + path, data=raw, headers=headers, method="POST" if raw is not None else "GET")
    try:
        with urlopen(request, timeout=120) as response:
            return json.load(response)
    except HTTPError as error:
        raise RuntimeError(f"Real CARE API {path.split('?')[0]} returned HTTP {error.code}") from None


def prepare(args):
    if urlsplit(args.base).hostname not in {"localhost", "127.0.0.1"}:
        raise RuntimeError("Only the local synthetic CARE origin is supported")
    seed = json.loads(args.seed.read_text())
    if not seed.get("synthetic_only"):
        raise RuntimeError("The seed must explicitly identify the synthetic integration profile")
    output = args.output.resolve()
    if not output.is_relative_to((ROOT / "artifacts").resolve()):
        raise RuntimeError("Keep generated fixtures under this repository's private artifacts directory")
    output.mkdir(mode=0o700, parents=True, exist_ok=True)
    if any(output.iterdir()) and not args.resume:
        raise RuntimeError("Choose a new empty fixture directory; existing data is never replaced")
    if (output / "preparation-proof.json").exists():
        raise RuntimeError("This fixture is already complete; use its existing seed and manifest")
    os.chmod(output, 0o700)
    started = time.monotonic()
    token = call(args.base, "/api/v1/auth/login/", data={"username": seed["username"], "password": seed["password"]})["access"]
    core = f"/api/v1/facility/{seed['facility_id']}/service_request/"
    source = call(args.base, core + seed["service_request_id"] + "/", token)
    # Exact host retrieve contract: ServiceRequestRetrieveSpec embeds the
    # patient in encounter.patient, not a top-level Patient field.
    patient_id = source["encounter"]["patient"]["id"]
    if args.resume:
        paths = sorted(output.glob("ct-*.dcm"))
        if not paths:
            raise RuntimeError("A resume requires at least one retained generated original")
        template = dcmread(paths[0])
        if str(template.PatientName) not in {"TEST^PERFORMANCE", "TEST^SYNTHETIC"} or str(template.PatientID) != patient_id or str(template.StudyInstanceUID) == seed["study_uid"]:
            raise RuntimeError("The retained file is not this independent synthetic performance case")
        matches = call(args.base, "/api/care_imaging/orders/?" + urlencode({
            "facility": seed["facility_id"], "search_text": str(template.AccessionNumber), "limit": 200,
        }), token)
        candidates = [item for item in matches["results"] if item["accession"] == str(template.AccessionNumber)
                      and item["patient"]["id"] == patient_id]
        if len(candidates) != 1:
            raise RuntimeError("Could not resolve exactly the original retained case's authorized order")
        order = candidates[0]
        clinical = call(args.base, core + order["service_request_id"] + "/", token)
        if clinical.get("note") != "Generated mathematical performance phantom; no clinical diagnosis":
            raise RuntimeError("The original order is not marked as this generated performance fixture")
        study_uid, series_uid, frame_uid = map(str, [template.StudyInstanceUID, template.SeriesInstanceUID, template.FrameOfReferenceUID])
    else:
        clinical = call(args.base, core + "apply_activity_definition/", token, {
            "activity_definition": source["activity_definition"]["slug"],
            "encounter": source["encounter"]["id"],
            "service_request": {"status": "active", "intent": "order", "priority": "routine",
                                "requester": seed["user_id"],
                                "note": "Generated mathematical performance phantom; no clinical diagnosis"},
        })
        orders = call(args.base, "/api/care_imaging/orders/?service_request=" + clinical["id"], token)
        if orders["count"] != 1:
            raise RuntimeError("The authorized host order did not produce exactly one imaging fulfillment")
        order = orders["results"][0]
        template = dcmread(ROOT / "artifacts/synthetic/ct-000.dcm")
        study_uid, series_uid, frame_uid = ["2.25." + str(uuid.uuid4().int) for _ in range(3)]
    template.StudyInstanceUID, template.SeriesInstanceUID, template.FrameOfReferenceUID = study_uid, series_uid, frame_uid
    # Preserve retained originals. Future fresh cases use the common synthetic
    # patient marker accepted by the fixture/backup validation profile.
    template.PatientName = str(template.PatientName) if args.resume else "TEST^SYNTHETIC"
    template.PatientID = patient_id
    template.IssuerOfPatientID = "PERFORMANCE-SYNTHETIC-REQUIRES-REVIEW"
    template.AccessionNumber = order["accession"]
    template.StudyDescription, template.SeriesDescription = "Generated 20 MiB software performance phantom", "Synthetic CT 512 x 512 x 40"
    template.Rows, template.Columns = 512, 512
    context_path = output / "fixture-context.json"
    context_path.write_text(json.dumps({"service_request_id": clinical["id"], "imaging_order_id": order["id"],
                                       "study_uid": study_uid, "series_uid": series_uid,
                                       "frame_of_reference_uid": frame_uid, "synthetic_only": True}, indent=2) + "\n")
    os.chmod(context_path, 0o600)
    base_pixels, varying = [], []
    for y in range(512):
        for x in range(512):
            nx, ny = x / 4, y / 4
            inside = math.hypot(nx - 64, ny - 64) <= 52
            sample, changes = (round((nx - 64) * 3), True) if inside else (-1000, False)
            if math.hypot(nx - 45, ny - 50) < 12:
                sample, changes = 800, False
            if math.hypot(nx - 82, ny - 73) < 17:
                sample, changes = -200, False
            base_pixels.append(sample)
            varying.append(changes)
    manifest = {"provenance": "Generated mathematical phantom; no patient input; not for diagnosis",
                "synthetic_only": True, "synthetic_patient_marker": str(template.PatientName),
                "study_uid": study_uid, "series_uid": series_uid,
                "dimensions": [512, 512, 40], "spacing_mm": [1, 1, 2],
                "transfer_syntax": "1.2.840.10008.1.2.1", "instances": []}
    studies, cases = set(), set()
    for index in range(40):
        path = output / f"ct-{index:03d}.dcm"
        if path.exists():
            instance = dcmread(path)
            if (str(instance.StudyInstanceUID), str(instance.SeriesInstanceUID), str(instance.FrameOfReferenceUID), str(instance.PatientID), str(instance.AccessionNumber)) != (study_uid, series_uid, frame_uid, patient_id, order["accession"]):
                raise RuntimeError("Retained original identifiers differ; no file was overwritten")
        else:
            instance = deepcopy(template)
            instance.InstanceNumber = index + 1
            instance.ImagePositionPatient = [0, 0, index * 2]
            instance.SOPInstanceUID = "2.25." + str(uuid.uuid4().int)
            instance.file_meta.MediaStorageSOPInstanceUID = instance.SOPInstanceUID
            pixels = array("h", (number + index if changes else number for number, changes in zip(base_pixels, varying)))
            if sys.byteorder != "little":
                pixels.byteswap()
            instance.PixelData = pixels.tobytes()
            instance.save_as(path, enforce_file_format=True)
            os.chmod(path, 0o600)
        original = path.read_bytes()
        manifest["instances"].append({"path": path.name, "sop_uid": str(instance.SOPInstanceUID),
                                      "size": len(original), "sha256": hashlib.sha256(original).hexdigest(),
                                      "pixel_sha256": hashlib.sha256(instance.PixelData).hexdigest()})
        boundary = "care-perf-" + uuid.uuid4().hex
        payload = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"order_id\"\r\n\r\n{order['id']}\r\n"
                   f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{path.name}\"\r\nContent-Type: application/dicom\r\n\r\n").encode() + original + f"\r\n--{boundary}--\r\n".encode()
        receipt = call(args.base, "/api/care_imaging/ingestions/", token, raw=payload,
                       content_type="multipart/form-data; boundary=" + boundary,
                       extra={"Idempotency-Key": "performance-" + hashlib.sha256(original).hexdigest()})
        if not receipt.get("study_id") or receipt["state"] not in {"archived", "quarantined"}:
            raise RuntimeError("The original instance did not produce a durable archive/reconciliation receipt")
        studies.add(receipt["study_id"])
        if receipt.get("case_id"):
            cases.add(receipt["case_id"])
        (output / "progress.json").write_text(json.dumps({"manifest": manifest, "study_ids": sorted(studies), "case_ids": sorted(cases)}, indent=2) + "\n")
        os.chmod(output / "progress.json", 0o600)
    if len(studies) != 1:
        raise RuntimeError("The generated stack did not resolve to one distinct study")
    study_id = studies.pop()
    # Recover any earlier quarantine cases created before an interrupted client
    # received its acknowledgement; only this exact new study is ever resolved.
    offset = 0
    while True:
        pending = call(args.base, "/api/care_imaging/reconciliation/?" + urlencode({
            "facility": seed["facility_id"], "state": "open", "limit": 200, "offset": offset,
        }), token)
        cases.update(item["id"] for item in pending["results"]
                     if (item.get("study") or {}).get("study_uid") == study_uid)
        offset += 200
        if offset >= pending["count"]:
            break
    for case in cases:
        call(args.base, f"/api/care_imaging/reconciliation/{case}/resolve/", token,
             {"order_id": order["id"], "reason": "Generated performance fixture identity, issuer, accession and source hashes reviewed against its newly created synthetic clinical order"})
    available = call(args.base, f"/api/care_imaging/studies/{study_id}/finalize/", token,
                     {"reason": "All forty original generated CT instances received with durable receipts and complete acquisition reviewed"})
    if available["availability"] != "available" or available["instance_count"] != 40:
        raise RuntimeError("The archive did not verify availability of all forty instances")
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    new_seed = {**seed, "study_id": study_id, "study_uid": study_uid,
                "service_request_id": clinical["id"], "imaging_order_id": order["id"], "order_id": order["id"],
                "patient_id": patient_id, "accession": order["accession"]}
    (output / "seed.json").write_text(json.dumps(new_seed, indent=2) + "\n")
    os.chmod(output / "seed.json", 0o600)
    source_unchanged = source == call(args.base, core + seed["service_request_id"] + "/", token)
    baseline_manifest = json.loads((ROOT / "artifacts/synthetic/manifest.json").read_text())
    baseline_files_unchanged = all(
        hashlib.sha256((ROOT / "artifacts/synthetic" / item["path"]).read_bytes()).hexdigest() == item["sha256"]
        for item in baseline_manifest["instances"]
    )
    if not source_unchanged or not baseline_files_unchanged or study_uid == seed["study_uid"]:
        raise RuntimeError("The baseline preservation check failed; retain all evidence for review")
    evidence = {"created_at": time.time(), "generated_original_instances": 40,
                "pixel_payload_bytes": 512 * 512 * 40 * 2,
                "dicom_file_bytes": sum(item["size"] for item in manifest["instances"]),
                "actual_clinical_catalogue_order_created": True, "durable_receipts": 40,
                "resumed_original_case": args.resume,
                "explicit_reconciliation_cases_resolved": len(cases), "archive_count_verified": 40,
                "acquisition_reviewed_available": True, "elapsed_seconds": round(time.monotonic() - started, 3),
                "source_clinical_order_readback_unchanged": source_unchanged,
                "baseline_original_fixture_sha256_unchanged": baseline_files_unchanged,
                "baseline_study_uid_not_reused": study_uid != seed["study_uid"],
                "scope": "New generated local case; no report, workflow completion, diagnostic or performance claim"}
    (output / "preparation-proof.json").write_text(json.dumps(evidence, indent=2) + "\n")
    print(json.dumps(evidence, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="http://127.0.0.1:3000")
    parser.add_argument("--seed", type=Path, default=ROOT / "artifacts/integration/seed-a.json")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--resume", action="store_true")
    prepare(parser.parse_args())
