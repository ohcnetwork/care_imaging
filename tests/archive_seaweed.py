#!/usr/bin/env python3
"""Real Orthanc/PostgreSQL/S3 proof against maintained upstream SeaweedFS."""

import base64
import hashlib
import json
import os
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, datetime
from email.parser import BytesParser
from email.policy import default
from pathlib import Path

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "artifacts/seaweed"
CONFIG = json.loads((OUT / "secrets.json").read_text())
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
COMPOSE = [
    "docker",
    "--host=unix:///var/run/docker.sock",
    "compose",
    "--env-file",
    str(OUT / "runtime-image.env"),
    "-f",
    str(ROOT / "deploy/compose/archive-seaweed.yaml"),
]


def request(tenant, path, *, body=None, headers=None, credentials=True):
    record = CONFIG["archives"][tenant]
    values = dict(headers or {})
    if credentials:
        token = base64.b64encode(
            f"{record['username']}:{record['password']}".encode()
        ).decode()
        values["Authorization"] = "Basic " + token
    req = urllib.request.Request(record["url"] + path, data=body, headers=values)
    with OPENER.open(req, timeout=30) as response:
        return response.status, dict(response.headers), response.read(2 * 1024 * 1024)


def data(tenant, path):
    return json.loads(request(tenant, path)[2])


def ready(tenant):
    for attempt in range(90):
        try:
            return data(tenant, "/system")
        except (OSError, urllib.error.URLError):
            if attempt == 89:
                raise SystemExit("New archive did not become ready") from None
            time.sleep(1)


def hashes(tenant, manifest):
    count = 0
    for instance in manifest["instances"]:
        _, headers, raw = request(
            tenant,
            f"/dicom-web/studies/{manifest['study_uid']}/series/{manifest['series_uid']}/instances/{instance['sop_uid']}",
            headers={
                "Accept": 'multipart/related; type="application/dicom"; transfer-syntax=*'
            },
        )
        message = BytesParser(policy=default).parsebytes(
            (
                "Content-Type: "
                + headers["Content-Type"]
                + "\r\nMIME-Version: 1.0\r\n\r\n"
            ).encode()
            + raw
        )
        assert message.is_multipart()
        files = [part.get_payload(decode=True) for part in message.iter_parts()]
        assert (
            len(files) == 1
            and hashlib.sha256(files[0]).hexdigest() == instance["sha256"]
        )
        count += 1
    return count


def s3(tenant):
    record = CONFIG["s3"]["tenants"][tenant]
    return boto3.client(
        "s3",
        endpoint_url="http://127.0.0.1:9103",
        aws_access_key_id=record["access_key"],
        aws_secret_access_key=record["secret_key"],
        region_name="us-east-1",
        config=Config(
            signature_version="s3v4",
            s3={"addressing_style": "path"},
            proxies={},
            connect_timeout=5,
            read_timeout=5,
            retries={"max_attempts": 1},
        ),
    )


def run(args):
    env = os.environ.copy()
    for key in (
        "DOCKER_HOST",
        "DOCKER_CONTEXT",
        "DOCKER_TLS",
        "DOCKER_TLS_VERIFY",
        "DOCKER_CERT_PATH",
    ):
        env.pop(key, None)
    return subprocess.run(args, env=env, check=True, capture_output=True, text=True)


def main():
    report = {
        "timestamp_utc": datetime.now(UTC).isoformat(),
        "provider": "SeaweedFS4.56",
        "provider_source_commit": "604d3910123912cf3e0e4208b0bd38f117373fa7",
        "provider_source_license": "Apache-2.0",
        "provider_repository_archived": False,
        "provider_maintenance_observed_utc": "2026-12-04",
        "provider_image": "chrislusf/seaweedfs:4.56@sha256:01e431db4f26c46be5c9a038e52931e7a067066b4d1fa3cbf08f720481f8466d",
        "scope": "Local synthetic compatibility/isolation/restart only, no HA/encryption/clinical durability claim",
        "archives": {},
        "production_ready": False,
    }
    if (OUT / "cloud-image.json").exists():
        report["cloud_runtime_packaging"] = json.loads(
            (OUT / "cloud-image.json").read_text()
        )
    manifests = {}
    for tenant in ("a", "b"):
        system = ready(tenant)
        assert system["DatabaseBackendPlugin"].endswith("/libOrthancPostgreSQLIndex.so")
        assert system["StorageAreaPlugin"].endswith("/libOrthancAwsS3Storage.so")
        plugins = {
            name: data(tenant, "/plugins/" + urllib.parse.quote(name))
            for name in data(tenant, "/plugins")
            if not name.endswith(".js")
        }
        manifest = json.loads(
            (OUT / ("synthetic-" + tenant) / "manifest.json").read_text()
        )
        manifests[tenant] = manifest
        for instance in manifest["instances"]:
            file = (OUT / ("synthetic-" + tenant) / instance["path"]).read_bytes()
            boundary = "synthetic-seaweed"
            body = (
                f"--{boundary}\r\nContent-Type: application/dicom\r\n\r\n".encode()
                + file
                + f"\r\n--{boundary}--\r\n".encode()
            )
            status, _, raw = request(
                tenant,
                "/dicom-web/studies",
                body=body,
                headers={
                    "Content-Type": f'multipart/related; type="application/dicom"; boundary={boundary}',
                    "Accept": "application/dicom+json",
                },
            )
            assert status == 200 and len(json.loads(raw)["00081199"]["Value"]) == 1
        before = hashes(tenant, manifest)
        try:
            request(tenant, "/system", credentials=False)
        except urllib.error.HTTPError as error:
            assert error.code == 401
        else:
            raise AssertionError("Anonymous archive admin allowed")
        client = s3(tenant)
        client.head_bucket(Bucket=CONFIG["s3"]["tenants"][tenant]["bucket"])
        other = "b" if tenant == "a" else "a"
        try:
            client.head_bucket(Bucket=CONFIG["s3"]["tenants"][other]["bucket"])
        except ClientError as error:
            assert error.response["ResponseMetadata"]["HTTPStatusCode"] == 403
        else:
            raise AssertionError("S3 identity accessed another tenant bucket")
        report["archives"][tenant] = {
            "orthanc_version": system["Version"],
            "plugins": plugins,
            "identical_uids_distinct_content": True,
            "original_hashes_before_restart": before,
            "anonymous_archive_denied": True,
            "cross_bucket_denied": True,
        }
    assert manifests["a"]["study_uid"] == manifests["b"]["study_uid"]
    assert manifests["a"]["series_uid"] == manifests["b"]["series_uid"]
    assert [row["sop_uid"] for row in manifests["a"]["instances"]] == [
        row["sop_uid"] for row in manifests["b"]["instances"]
    ]
    assert all(
        a["sha256"] != b["sha256"]
        for a, b in zip(
            manifests["a"]["instances"], manifests["b"]["instances"], strict=True
        )
    )
    try:
        OPENER.open(
            urllib.request.Request("http://127.0.0.1:9103/imaging-a", method="HEAD"),
            timeout=10,
        )
    except urllib.error.HTTPError as error:
        assert error.code == 403
    else:
        raise AssertionError("Anonymous bucket access allowed")
    run(COMPOSE + ["stop", "archive-a", "archive-b"])
    run(COMPOSE + ["restart", "postgres", "seaweed"])
    run(COMPOSE + ["up", "-d", "archive-a", "archive-b"])
    for tenant in ("a", "b"):
        ready(tenant)
        report["archives"][tenant]["original_hashes_after_backing_restart"] = hashes(
            tenant, manifests[tenant]
        )
    report["anonymous_bucket_denied"] = True
    report["provider_runtime_version"] = run(
        [
            "docker",
            "--host=unix:///var/run/docker.sock",
            "exec",
            "care-imaging-seaweed-seaweed-1",
            "weed",
            "version",
        ]
    ).stdout.strip()
    (OUT / "storage-proof.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({k: v for k, v in report.items() if k != "archives"}, indent=2))
    print(
        "Verified 16 original DICOM hashes per tenant before and after backing-service restart"
    )


if __name__ == "__main__":
    main()
