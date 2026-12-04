#!/usr/bin/env python3
"""Real Orthanc contract smoke probe. Bounded to one tiny generated instance per request."""

import base64
import hashlib
import json
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime
from email.parser import BytesParser
from email.policy import default
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE = "http://127.0.0.1:8042"


def request(path, *, data=None, headers=None, authenticated=True):
    values = dict(headers or {})
    if authenticated:
        credentials = json.loads(
            (ROOT / "artifacts/runtime/credentials.json").read_text()
        )
        token = base64.b64encode(
            f"{credentials['username']}:{credentials['password']}".encode()
        ).decode()
        values["Authorization"] = "Basic " + token
    req = urllib.request.Request(BASE + path, data=data, headers=values)
    with urllib.request.urlopen(req, timeout=30) as response:
        return response.status, dict(response.headers), response.read(2 * 1024 * 1024)


def parsed(path):
    return json.loads(request(path)[2])


def parts(headers, data):
    message = BytesParser(policy=default).parsebytes(
        (
            "Content-Type: " + headers["Content-Type"] + "\r\nMIME-Version: 1.0\r\n\r\n"
        ).encode()
        + data
    )
    assert message.is_multipart(), "Expected DICOMweb multipart response"
    return [part.get_payload(decode=True) for part in message.iter_parts()]


def main():
    manifest = json.loads((ROOT / "artifacts/synthetic/manifest.json").read_text())
    deadline = time.monotonic() + 90
    while True:
        try:
            system = parsed("/system")
            break
        except (OSError, urllib.error.URLError):
            if time.monotonic() > deadline:
                raise
            time.sleep(1)
    try:
        request("/system", authenticated=False)
    except urllib.error.HTTPError as exc:
        assert exc.code == 401
    else:
        raise AssertionError("Anonymous archive admin was accessible")
    versions = {
        name: parsed("/plugins/" + name)
        for name in parsed("/plugins")
        if not name.endswith(".js")
    }
    successes = 0
    for instance in manifest["instances"]:
        data = (ROOT / "artifacts/synthetic" / instance["path"]).read_bytes()
        boundary = "care-imaging-m0-synthetic"
        body = (
            f"--{boundary}\r\nContent-Type: application/dicom\r\n\r\n".encode()
            + data
            + f"\r\n--{boundary}--\r\n".encode()
        )
        status, _, raw = request(
            "/dicom-web/studies",
            data=body,
            headers={
                "Content-Type": f'multipart/related; type="application/dicom"; boundary={boundary}',
                "Accept": "application/dicom+json",
            },
        )
        result = json.loads(raw)
        assert status == 200 and len(result["00081199"]["Value"]) == 1
        successes += 1
    study = manifest["study_uid"]
    series = manifest["series_uid"]
    rows = parsed("/dicom-web/studies?StudyInstanceUID=" + study)
    assert len(rows) == 1
    series_rows = parsed(f"/dicom-web/studies/{study}/series")
    assert len(series_rows) == 1 and series_rows[0]["0020000E"]["Value"] == [series]
    instances = parsed(f"/dicom-web/studies/{study}/series/{series}/instances")
    assert len(instances) == len(manifest["instances"])
    metadata = parsed(f"/dicom-web/studies/{study}/metadata")
    assert len(metadata) == len(instances)
    verified = 0
    for instance in manifest["instances"]:
        sop = instance["sop_uid"]
        _, headers, raw = request(
            f"/dicom-web/studies/{study}/series/{series}/instances/{sop}",
            headers={
                "Accept": 'multipart/related; type="application/dicom"; transfer-syntax=*'
            },
        )
        retrieved = parts(headers, raw)
        assert len(retrieved) == 1
        assert hashlib.sha256(retrieved[0]).hexdigest() == instance["sha256"], (
            "WADO Part10 hash changed"
        )
        verified += 1
    _, frame_headers, frame_bytes = request(
        f"/dicom-web/studies/{study}/series/{series}/instances/{manifest['instances'][0]['sop_uid']}/frames/1",
        headers={
            "Accept": 'multipart/related; type="application/octet-stream"; transfer-syntax=*'
        },
    )
    import pydicom

    original = pydicom.dcmread(
        ROOT / "artifacts/synthetic" / manifest["instances"][0]["path"]
    )
    assert parts(frame_headers, frame_bytes) == [original.PixelData]
    # Duplicate identical bytes must not add instances (different-byte conflicts remain unvalidated).
    first = manifest["instances"][0]
    _, _, duplicate = request(
        "/instances",
        data=(ROOT / "artifacts/synthetic" / first["path"]).read_bytes(),
        headers={"Content-Type": "application/dicom"},
    )
    assert json.loads(duplicate)["Status"] == "AlreadyStored"
    assert len(parsed(f"/dicom-web/studies/{study}/series/{series}/instances")) == 16
    report = {
        "timestamp_utc": datetime.now(UTC).isoformat(),
        "scope": "M0 synthetic local SQLite/filesystem only; NOT CARE integration, custody, tenant security or clinical validation",
        "orthanc_version": system["Version"],
        "plugins": versions,
        "stow_successes": successes,
        "qido_series": len(series_rows),
        "qido_instances": len(instances),
        "wado_identical_sha256": verified,
        "frame_pixel_data_identical": True,
        "anonymous_archive_admin_status": 401,
        "identical_duplicate_status": "AlreadyStored",
        "total_fixture_bytes": sum(row["size"] for row in manifest["instances"]),
    }
    (ROOT / "artifacts/archive-proof.json").write_text(
        json.dumps(report, indent=2) + "\n"
    )
    print(json.dumps({k: v for k, v in report.items() if k != "plugins"}, indent=2))


if __name__ == "__main__":
    main()
