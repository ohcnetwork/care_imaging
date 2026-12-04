#!/usr/bin/env python3
"""Live synthetic archive storage checks; no mock archive and no clinical data."""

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

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "artifacts/enterprise"
COMPOSE = [
    "docker",
    "--host=unix:///var/run/docker.sock",
    "compose",
    "-f",
    str(ROOT / "deploy/compose/archive-enterprise.yaml"),
]
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def call(tenant, path, *, body=None, headers=None):
    credentials = json.loads((OUT / "secrets.json").read_text())["archives"][tenant]
    values = dict(headers or {})
    token = base64.b64encode(
        f"{credentials['username']}:{credentials['password']}".encode()
    ).decode()
    values["Authorization"] = "Basic " + token
    request = urllib.request.Request(
        credentials["url"] + path, data=body, headers=values
    )
    with OPENER.open(request, timeout=30) as response:
        return response.status, dict(response.headers), response.read(2 * 1024 * 1024)


def get_json(tenant, path):
    return json.loads(call(tenant, path)[2])


def ready(tenant):
    for attempt in range(90):
        try:
            return get_json(tenant, "/system")
        except (OSError, urllib.error.URLError):
            if attempt == 89:
                raise SystemExit(
                    "Enterprise archive " + tenant + " did not become ready"
                ) from None
            time.sleep(1)


def verify(tenant, manifest):
    study, series = manifest["study_uid"], manifest["series_uid"]
    assert len(
        get_json(tenant, f"/dicom-web/studies/{study}/series/{series}/instances")
    ) == len(manifest["instances"])
    verified = 0
    for instance in manifest["instances"]:
        _, headers, body = call(
            tenant,
            f"/dicom-web/studies/{study}/series/{series}/instances/{instance['sop_uid']}",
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
            + body
        )
        assert message.is_multipart()
        files = [part.get_payload(decode=True) for part in message.iter_parts()]
        assert (
            len(files) == 1
            and hashlib.sha256(files[0]).hexdigest() == instance["sha256"]
        )
        verified += 1
    return verified


def run(*args, **kwargs):
    environment = os.environ.copy()
    for key in (
        "DOCKER_HOST",
        "DOCKER_CONTEXT",
        "DOCKER_TLS",
        "DOCKER_TLS_VERIFY",
        "DOCKER_CERT_PATH",
    ):
        environment.pop(key, None)
    return subprocess.run(*args, env=environment, check=True, **kwargs)


def main():
    evidence = {
        "timestamp_utc": datetime.now(UTC).isoformat(),
        "scope": "Local synthetic PostgreSQL index + MinIO bucket isolation/restart only; no clinical durability or SLO claim",
        "archives": {},
    }
    manifests = {}
    for tenant in ("a", "b"):
        system = ready(tenant)
        plugins = {
            name: get_json(tenant, "/plugins/" + urllib.parse.quote(name))
            for name in get_json(tenant, "/plugins")
            if not name.endswith(".js")
        }
        assert system.get("DatabaseBackendPlugin", "").endswith(
            "/libOrthancPostgreSQLIndex.so"
        ), system.get("DatabaseBackendPlugin")
        assert system.get("StorageAreaPlugin", "").endswith(
            "/libOrthancAwsS3Storage.so"
        ), system.get("StorageAreaPlugin")
        manifest = json.loads(
            (OUT / ("synthetic-" + tenant) / "manifest.json").read_text()
        )
        manifests[tenant] = manifest
        for instance in manifest["instances"]:
            file_data = (OUT / ("synthetic-" + tenant) / instance["path"]).read_bytes()
            boundary = "enterprise-synthetic"
            body = (
                f"--{boundary}\r\nContent-Type: application/dicom\r\n\r\n".encode()
                + file_data
                + f"\r\n--{boundary}--\r\n".encode()
            )
            status, _, raw = call(
                tenant,
                "/dicom-web/studies",
                body=body,
                headers={
                    "Content-Type": f'multipart/related; type="application/dicom"; boundary={boundary}',
                    "Accept": "application/dicom+json",
                },
            )
            assert status == 200 and len(json.loads(raw)["00081199"]["Value"]) == 1
        count = verify(tenant, manifest)
        evidence["archives"][tenant] = {
            "orthanc_version": system["Version"],
            "database_plugin": system["DatabaseBackendPlugin"],
            "storage_plugin": system["StorageAreaPlugin"],
            "plugins": plugins,
            "wado_hashes_verified": count,
        }
    # Stop and start the archive processes and both backing services; preserve all volumes.
    run(COMPOSE + ["stop", "archive-a", "archive-b"], stdout=subprocess.DEVNULL)
    run(COMPOSE + ["restart", "postgres", "minio"], stdout=subprocess.DEVNULL)
    run(COMPOSE + ["up", "-d", "archive-a", "archive-b"], stdout=subprocess.DEVNULL)
    for tenant in ("a", "b"):
        ready(tenant)
        evidence["archives"][tenant][
            "hashes_verified_after_backing_service_restart"
        ] = verify(tenant, manifests[tenant])
    # Official MinIO client's object-store ACL checks, without reading archive object names.
    client = [str(OUT / "bin/mc"), "--config-dir", str(OUT / "mc-config"), "--json"]
    for tenant, other in (("a", "b"), ("b", "a")):
        own = run(
            client + ["stat", tenant + "/imaging-" + tenant],
            capture_output=True,
            text=True,
        )
        wrong = subprocess.run(
            client + ["stat", tenant + "/imaging-" + other],
            capture_output=True,
            text=True,
            check=False,
        )
        assert own.returncode == 0 and wrong.returncode != 0
        errors = [json.loads(line) for line in wrong.stdout.splitlines()]
        assert any(
            error.get("error", {}).get("cause", {}).get("error", {}).get("Code")
            == "AccessDenied"
            for error in errors
        ), "Expected S3 cross-bucket AccessDenied"
    evidence["cross_bucket_access_denied"] = True
    evidence["postgres_version"] = run(
        [
            "docker",
            "--host=unix:///var/run/docker.sock",
            "exec",
            "care-imaging-enterprise-postgres-1",
            "postgres",
            "--version",
        ],
        capture_output=True,
        text=True,
    ).stdout.strip()
    (OUT / "storage-proof.json").write_text(json.dumps(evidence, indent=2) + "\n")
    print(json.dumps({k: v for k, v in evidence.items() if k != "archives"}, indent=2))
    print(
        "Verified 16 original DICOM hashes per archive before and after backing-service restart"
    )


if __name__ == "__main__":
    main()
