#!/usr/bin/env python3
"""Generate isolated credentials/resources for a maintained S3-provider proof."""

import hashlib
import json
import secrets
import shlex
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import pydicom
from generate_synthetic import generate

OUT = ROOT / "artifacts/seaweed"
OUT.mkdir(parents=True, exist_ok=True, mode=0o700)
OUT.chmod(0o700)
runtime_image = OUT / "runtime-image.env"
if not runtime_image.exists():
    runtime_image.write_text(
        "CARE_IMAGING_SEAWEED_IMAGE=chrislusf/seaweedfs:4.56@sha256:01e431db4f26c46be5c9a038e52931e7a067066b4d1fa3cbf08f720481f8466d\n"
    )
secret_path = OUT / "secrets.json"
if secret_path.exists():
    config = json.loads(secret_path.read_text())
else:

    def password():
        return secrets.token_urlsafe(32)

    config = {
        "provider": "seaweedfs",
        "postgres": {"password": password(), "tenants": {}},
        "s3": {
            "admin": {"access_key": "imaging-seaweed-admin", "secret_key": password()},
            "tenants": {},
        },
        "archives": {},
    }
    for offset, tenant in enumerate(("a", "b")):
        config["postgres"]["tenants"][tenant] = {
            "database": "imaging_" + tenant,
            "username": "imaging_" + tenant,
            "password": password(),
        }
        config["s3"]["tenants"][tenant] = {
            "bucket": "imaging-" + tenant,
            "access_key": "imaging-" + tenant,
            "secret_key": password(),
        }
        config["archives"][tenant] = {
            "url": f"http://127.0.0.1:{8048 + offset}",
            "username": "archive-" + tenant,
            "password": password(),
        }
    secret_path.write_text(json.dumps(config, indent=2) + "\n")
    secret_path.chmod(0o600)


def private(name, data):
    path = OUT / name
    path.write_text(data)
    path.chmod(0o600)


private("postgres-password", config["postgres"]["password"])
admin = config["s3"]["admin"]
identities = [
    {
        "name": "imaging-admin",
        "credentials": [
            {"accessKey": admin["access_key"], "secretKey": admin["secret_key"]}
        ],
        "actions": ["Admin", "Read", "List", "Tagging", "Write"],
    }
]
init = []
for tenant in ("a", "b"):
    db = config["postgres"]["tenants"][tenant]
    s3 = config["s3"]["tenants"][tenant]
    archive = config["archives"][tenant]
    init.extend(
        [
            f"DO $$ BEGIN IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '{db['username']}') THEN CREATE ROLE {db['username']} LOGIN PASSWORD '{db['password']}'; END IF; END $$;",
            f"SELECT 'CREATE DATABASE {db['database']} OWNER {db['username']}' WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = '{db['database']}')\\gexec",
            f"REVOKE CONNECT ON DATABASE {db['database']} FROM PUBLIC;",
        ]
    )
    identities.append(
        {
            "name": "imaging-" + tenant,
            "credentials": [
                {"accessKey": s3["access_key"], "secretKey": s3["secret_key"]}
            ],
            "actions": [
                action + ":" + s3["bucket"]
                for action in ("Read", "List", "Tagging", "Write")
            ],
        }
    )
    value = {
        "Name": "CARE Imaging synthetic SeaweedFS " + tenant,
        "Plugins": [
            "/usr/local/share/orthanc/plugins/" + name
            for name in (
                "libOrthancDicomWeb.so",
                "libOrthancPostgreSQLIndex.so",
                "libOrthancAwsS3Storage.so",
            )
        ],
        "StorageDirectory": "/var/lib/orthanc/db",
        "IndexDirectory": "/var/lib/orthanc/db",
        "AuthenticationEnabled": True,
        "RegisteredUsers": {archive["username"]: archive["password"]},
        "RemoteAccessAllowed": True,
        "DicomServerEnabled": False,
        "OrthancExplorerEnabled": False,
        "HttpDescribeErrors": False,
        "OverwriteInstances": False,
        "DicomWeb": {"Enable": True, "Root": "/dicom-web/", "EnableWado": False},
        "PostgreSQL": {
            "EnableIndex": True,
            "EnableStorage": False,
            "Host": "postgres",
            "Port": 5432,
            "Database": db["database"],
            "Username": db["username"],
            "Password": db["password"],
            "Lock": True,
            "EnableSsl": False,
            "IndexConnectionsCount": 4,
        },
        "AwsS3Storage": {
            "BucketName": s3["bucket"],
            "Region": "us-east-1",
            "Endpoint": "http://seaweed:8333",
            "AccessKey": s3["access_key"],
            "SecretKey": s3["secret_key"],
            "VirtualAddressing": False,
            "StorageStructure": "flat",
            "HybridMode": "Disabled",
            "EnableAwsSdkLogs": False,
        },
    }
    private("archive-" + tenant + ".json", json.dumps(value, indent=2) + "\n")
    folder = OUT / ("synthetic-" + tenant)
    fresh_fixture = not (folder / "manifest.json").exists()
    manifest = generate(folder)
    if tenant == "b" and fresh_fixture:
        for instance in manifest["instances"]:
            path = folder / instance["path"]
            ds = pydicom.dcmread(path)
            pixels = bytearray(ds.PixelData)
            pixels[:2] = b"\x01\x00"
            ds.PixelData = bytes(pixels)
            ds.save_as(path, enforce_file_format=True)
            instance["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
            instance["size"] = path.stat().st_size
        (folder / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    values = {
        "CARE_IMAGING_TENANT_ID": "synthetic-" + tenant,
        "CARE_IMAGING_TENANT_NAME": "Synthetic " + tenant.upper(),
        "CARE_IMAGING_ARCHIVE_ID": "orthanc-" + tenant,
        "CARE_IMAGING_ARCHIVE_URL": archive["url"],
        "CARE_IMAGING_ARCHIVE_USERNAME": archive["username"],
        "CARE_IMAGING_ARCHIVE_PASSWORD": archive["password"],
        "CARE_IMAGING_ARCHIVE_ALLOWLIST": archive["url"],
        "CARE_IMAGING_QUARANTINE_ROOT": str(
            ROOT / "artifacts/runtime" / ("quarantine-" + tenant)
        ),
    }
    private(
        "care-" + tenant + ".env",
        "\n".join(
            "export " + key + "=" + shlex.quote(value) for key, value in values.items()
        )
        + "\n",
    )
private("init-postgres.sql", "\n".join(init) + "\n")
(OUT / "init-postgres.sql").chmod(0o644)
private("s3.json", json.dumps({"identities": identities}, indent=2) + "\n")
print("Prepared separate maintained-provider archive profiles; no credentials logged")
