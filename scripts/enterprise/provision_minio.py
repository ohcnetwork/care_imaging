#!/usr/bin/env python3
"""Idempotently provision two dedicated S3 identities/buckets through official mc."""

import json
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "artifacts/enterprise"
config = json.loads((OUT / "secrets.json").read_text())
client = OUT / "bin/mc"
client_config = OUT / "mc-config"
client_config.mkdir(exist_ok=True, mode=0o700)
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
for attempt in range(90):
    try:
        with opener.open(
            "http://127.0.0.1:9102/minio/health/ready", timeout=3
        ) as response:
            assert response.status == 200
        break
    except (OSError, urllib.error.URLError):
        if attempt == 89:
            raise SystemExit(
                "MinIO did not become ready (see local service logs)"
            ) from None
        time.sleep(1)


def mc(*args):
    result = subprocess.run(
        [str(client), "--config-dir", str(client_config), "--json", *args],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode:
        # mc errors can contain credentials/URLs; never echo raw command or stderr.
        raise SystemExit("MinIO provisioning command failed: " + args[0])


mc(
    "alias",
    "set",
    "root",
    "http://127.0.0.1:9102",
    config["minio"]["root_user"],
    config["minio"]["root_password"],
)
for tenant, s3 in config["minio"]["tenants"].items():
    mc("mb", "--ignore-existing", "root/" + s3["bucket"])
    mc("admin", "user", "add", "root", s3["access_key"], s3["secret_key"])
    mc(
        "admin",
        "policy",
        "create",
        "root",
        "imaging-" + tenant,
        str(OUT / ("policy-" + tenant + ".json")),
    )
    mc(
        "admin",
        "policy",
        "attach",
        "root",
        "imaging-" + tenant,
        "--user",
        s3["access_key"],
    )
    mc(
        "alias",
        "set",
        tenant,
        "http://127.0.0.1:9102",
        s3["access_key"],
        s3["secret_key"],
    )
print("Provisioned separate buckets and credentials with bucket-specific S3 policies")
