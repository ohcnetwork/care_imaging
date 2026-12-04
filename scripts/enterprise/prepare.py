#!/usr/bin/env python3
"""Generate synthetic-only per-tenant archive configuration and isolated credentials."""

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

OUT = ROOT / "artifacts/enterprise"
OUT.mkdir(parents=True, exist_ok=True, mode=0o700)
OUT.chmod(0o700)
secret_path = OUT / "secrets.json"
if secret_path.exists():
    config = json.loads(secret_path.read_text())
else:
    password = lambda: secrets.token_urlsafe(32)
    config = {
        "postgres": {"password": password(), "tenants": {}},
        "minio": {
            "root_user": "imaging-root",
            "root_password": password(),
            "tenants": {},
        },
        "archives": {},
    }
    for i, tenant in enumerate(("a", "b")):
        config["postgres"]["tenants"][tenant] = {
            "database": "imaging_" + tenant,
            "username": "imaging_" + tenant,
            "password": password(),
        }
        config["minio"]["tenants"][tenant] = {
            "bucket": "imaging-" + tenant,
            "access_key": "imaging-" + tenant,
            "secret_key": password(),
        }
        config["archives"][tenant] = {
            "url": f"http://127.0.0.1:{8043 + i}",
            "username": "archive-" + tenant,
            "password": password(),
        }
    secret_path.write_text(json.dumps(config, indent=2) + "\n")
    secret_path.chmod(0o600)


def private_write(name, data):
    path = OUT / name
    path.write_text(data)
    path.chmod(0o600)


private_write("postgres-password", config["postgres"]["password"])
private_write(
    "minio.env",
    f"MINIO_ROOT_USER={config['minio']['root_user']}\nMINIO_ROOT_PASSWORD={config['minio']['root_password']}\nMINIO_REGION_NAME=us-east-1\nMINIO_BROWSER=off\nMINIO_UPDATE=off\n",
)
init = []
for tenant in ("a", "b"):
    db = config["postgres"]["tenants"][tenant]
    user = config["archives"][tenant]
    s3 = config["minio"]["tenants"][tenant]
    init.extend(
        [
            f"DO $$ BEGIN IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '{db['username']}') THEN CREATE ROLE {db['username']} LOGIN PASSWORD '{db['password']}'; END IF; END $$;",
            f"SELECT 'CREATE DATABASE {db['database']} OWNER {db['username']}' WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = '{db['database']}')\\gexec",
            f"REVOKE CONNECT ON DATABASE {db['database']} FROM PUBLIC;",
        ]
    )
    archive = {
        "Name": "CARE Imaging synthetic enterprise " + tenant,
        "Plugins": [
            "/usr/local/share/orthanc/plugins/" + p
            for p in (
                "libOrthancDicomWeb.so",
                "libOrthancPostgreSQLIndex.so",
                "libOrthancAwsS3Storage.so",
            )
        ],
        "StorageDirectory": "/var/lib/orthanc/db",
        "IndexDirectory": "/var/lib/orthanc/db",
        "AuthenticationEnabled": True,
        "RegisteredUsers": {user["username"]: user["password"]},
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
            "MaximumConnectionRetries": 20,
            "ConnectionRetryInterval": 2,
        },
        "AwsS3Storage": {
            "BucketName": s3["bucket"],
            "Region": "us-east-1",
            "Endpoint": "http://minio:9000",
            "AccessKey": s3["access_key"],
            "SecretKey": s3["secret_key"],
            "VirtualAddressing": False,
            "StorageStructure": "flat",
            "HybridMode": "Disabled",
            "EnableAwsSdkLogs": False,
        },
    }
    private_write("archive-" + tenant + ".json", json.dumps(archive, indent=2) + "\n")
    quarantine = OUT / ("quarantine-" + tenant)
    quarantine.mkdir(exist_ok=True, mode=0o700)
    values = {
        "CARE_IMAGING_TENANT_ID": "synthetic-" + tenant,
        "CARE_IMAGING_TENANT_NAME": "Synthetic " + tenant.upper(),
        "CARE_IMAGING_ARCHIVE_ID": "orthanc-" + tenant,
        "CARE_IMAGING_ARCHIVE_URL": user["url"],
        "CARE_IMAGING_ARCHIVE_USERNAME": user["username"],
        "CARE_IMAGING_ARCHIVE_PASSWORD": user["password"],
        "CARE_IMAGING_ARCHIVE_ALLOWLIST": user["url"],
        "CARE_IMAGING_QUARANTINE_ROOT": str(quarantine),
    }
    private_write(
        "care-" + tenant + ".env",
        "\n".join(
            "export " + key + "=" + shlex.quote(value) for key, value in values.items()
        )
        + "\n",
    )
    policy = {
        "Version": "2012-10-17",
        "Statement": [
            {
                "Effect": "Allow",
                "Action": [
                    "s3:GetBucketLocation",
                    "s3:ListBucket",
                    "s3:ListBucketMultipartUploads",
                ],
                "Resource": ["arn:aws:s3:::" + s3["bucket"]],
            },
            {
                "Effect": "Allow",
                "Action": [
                    "s3:GetObject",
                    "s3:PutObject",
                    "s3:DeleteObject",
                    "s3:AbortMultipartUpload",
                    "s3:ListMultipartUploadParts",
                ],
                "Resource": ["arn:aws:s3:::" + s3["bucket"] + "/*"],
            },
        ],
    }
    private_write("policy-" + tenant + ".json", json.dumps(policy) + "\n")
    folder = OUT / ("synthetic-" + tenant)
    fresh_fixture = not (folder / "manifest.json").exists()
    manifest = generate(folder)
    if tenant == "b" and fresh_fixture:
        for instance in manifest["instances"]:
            path = folder / instance["path"]
            ds = pydicom.dcmread(path)
            pixels = bytearray(ds.PixelData)
            pixels[0:2] = b"\x01\x00"
            ds.PixelData = bytes(pixels)
            ds.save_as(path, enforce_file_format=True)
            instance["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
            instance["size"] = path.stat().st_size
        (folder / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
private_write("init-postgres.sql", "\n".join(init) + "\n")
(OUT / "init-postgres.sql").chmod(0o644)
print(
    "Prepared isolated synthetic enterprise archive configuration (credentials omitted)"
)
