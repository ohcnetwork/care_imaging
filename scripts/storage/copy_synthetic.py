#!/usr/bin/env python3
"""Guarded task-owned synthetic copy through official Orthanc REST only; never purge."""

import hashlib
import json
import tempfile
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pydicom

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "artifacts/seaweed"
MAX_INSTANCE = 64 * 1024 * 1024
MAX_INSTANCES = 1000
MAX_TOTAL = 1024 * 1024 * 1024


def metadata(client, path):
    response = client.get(path)
    response.raise_for_status()
    if len(response.content) > 2 * 1024 * 1024:
        raise ValueError("Metadata exceeds bounded copy limit")
    return response.json()


def digest_remote(client, identifier):
    digest = hashlib.sha256()
    size = 0
    with client.stream("GET", "/instances/" + identifier + "/file") as response:
        response.raise_for_status()
        for chunk in response.iter_bytes(64 * 1024):
            size += len(chunk)
            if size > MAX_INSTANCE:
                raise ValueError("Instance exceeds bounded copy limit")
            digest.update(chunk)
    return digest.hexdigest(), size


def chunks(stream):
    while block := stream.read(64 * 1024):
        yield block


def main():
    source = json.loads((ROOT / "artifacts/enterprise/secrets.json").read_text())
    target = json.loads((OUT / "secrets.json").read_text())
    if target.get("provider") != "seaweedfs":
        raise ValueError("Unexpected target provider")
    report = {
        "timestamp_utc": datetime.now(UTC).isoformat(),
        "scope": "Only task-generated synthetic DICOM; no user clinical data; source preserved",
        "source_provider": "archived MinIO historical lab",
        "target_provider": "maintained SeaweedFS4.56",
        "source_preserved": True,
        "s3_keys_or_archive_sql_accessed": False,
        "tenants": {},
    }
    private = {"tenants": {}}
    for offset, tenant in enumerate(("a", "b")):
        old, new = source["archives"][tenant], target["archives"][tenant]
        if (
            old["url"] != f"http://127.0.0.1:{8043 + offset}"
            or new["url"] != f"http://127.0.0.1:{8048 + offset}"
        ):
            raise ValueError(
                "Copy only accepts exact configured synthetic loopback profiles"
            )
        options = {"follow_redirects": False, "trust_env": False, "timeout": 30}
        with (
            httpx.Client(
                base_url=old["url"], auth=(old["username"], old["password"]), **options
            ) as origin,
            httpx.Client(
                base_url=new["url"], auth=(new["username"], new["password"]), **options
            ) as destination,
        ):
            before = metadata(origin, "/system")
            after = metadata(destination, "/system")
            if (
                before["Name"] != "CARE Imaging synthetic enterprise " + tenant
                or after["Name"] != "CARE Imaging synthetic SeaweedFS " + tenant
                or before["Version"] != "1.13.1"
                or after["Version"] != "1.13.1"
            ):
                raise ValueError("Unexpected synthetic archive identity/version")
            identifiers = sorted(metadata(origin, "/instances"))
            if not 0 < len(identifiers) <= MAX_INSTANCES:
                raise ValueError("Source inventory count exceeds policy")
            # Validate every name before writing any target instance.
            for identifier in identifiers:
                tags = metadata(origin, "/instances/" + identifier + "/simplified-tags")
                if "SYNTHETIC" not in str(tags.get("PatientName", "")).upper():
                    raise ValueError("Refusing any object without a synthetic marker")
            total = 0
            copied = 0
            reused = 0
            records = []
            for identifier in identifiers:
                with tempfile.TemporaryFile(dir=OUT) as instance:
                    digest = hashlib.sha256()
                    size = 0
                    with origin.stream(
                        "GET", "/instances/" + identifier + "/file"
                    ) as response:
                        response.raise_for_status()
                        for chunk in response.iter_bytes(64 * 1024):
                            size += len(chunk)
                            if size > MAX_INSTANCE or total + size > MAX_TOTAL:
                                raise ValueError(
                                    "Source bytes exceed bounded copy policy"
                                )
                            digest.update(chunk)
                            instance.write(chunk)
                    instance.seek(0)
                    dicom = pydicom.dcmread(
                        instance, stop_before_pixels=True, defer_size=1024
                    )
                    if "SYNTHETIC" not in str(dicom.get("PatientName", "")).upper():
                        raise ValueError(
                            "Synthetic metadata differs from original object"
                        )
                    expected = digest.hexdigest()
                    existing = destination.get("/instances/" + identifier)
                    if existing.status_code == 404:
                        instance.seek(0)
                        stored = destination.post(
                            "/instances",
                            content=chunks(instance),
                            headers={
                                "Content-Type": "application/dicom",
                                "Content-Length": str(size),
                            },
                        )
                        stored.raise_for_status()
                        ack = stored.json()
                        if ack.get("ID") != identifier or ack.get("Status") not in {
                            "Success",
                            "AlreadyStored",
                        }:
                            raise ValueError("Archive identifiers are not preserved")
                        copied += 1
                    else:
                        existing.raise_for_status()
                        reused += 1
                    actual, actual_size = digest_remote(destination, identifier)
                    if actual != expected or actual_size != size:
                        raise ValueError(
                            "Original-byte hash conflict; no overwrite permitted"
                        )
                    total += size
                    records.append(
                        {
                            "archive_instance_id": identifier,
                            "sha256": expected,
                            "byte_count": size,
                            "sop_uid": str(dicom.SOPInstanceUID),
                        }
                    )
            if identifiers != sorted(metadata(origin, "/instances")):
                raise ValueError(
                    "Source inventory changed during copy; repeat in a stable window"
                )
            if not set(identifiers).issubset(set(metadata(destination, "/instances"))):
                raise ValueError("Target inventory is incomplete")
            report["tenants"][tenant] = {
                "source_count": len(identifiers),
                "new_copies": copied,
                "existing_identical": reused,
                "original_hashes_verified": len(records),
                "deterministic_archive_ids_preserved": True,
                "source_inventory_stable": True,
                "total_bytes": total,
            }
            private["tenants"][tenant] = records
    path = OUT / "copy-manifest.json"
    path.write_text(json.dumps(private, indent=2) + "\n")
    path.chmod(0o600)
    (OUT / "copy-proof.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, httpx.HTTPError, KeyError) as error:
        raise SystemExit(
            "Synthetic archive copy refused: "
            + type(error).__name__
            + " (source retained; inspect code and local inputs)"
        ) from None
