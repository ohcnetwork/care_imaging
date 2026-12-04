#!/usr/bin/env python3
"""Restore tenant A into NEW lab resources, never overwrite either source tenant."""

import hashlib
import json
import os
import secrets
import socket
import tarfile
import time
import uuid

from common import (
    LAB,
    DOCKER,
    SECRETS,
    command,
    private_json,
    archive_hashes,
    clinical_evidence,
    mc,
)


def sql(container, admin, statement, label):
    return command(
        DOCKER
        + [
            "exec",
            "-i",
            container,
            "psql",
            "-U",
            admin,
            "-d",
            "postgres",
            "-v",
            "ON_ERROR_STOP=1",
        ],
        input=statement.encode(),
        label=label,
    )


def restore():
    started = time.monotonic()
    if (LAB / "restore-result.json").exists():
        raise RuntimeError("An existing completed lab restore will not be overwritten")
    port = int(os.environ.get("CARE_IMAGING_RESTORE_PORT", "8047"))
    if port < 1024 or port > 65535:
        raise RuntimeError("Select an unprivileged unused restore lab port")
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", port))
    manifest = json.loads((LAB / "backup-manifest.json").read_text())
    ciphertext = LAB / "tenant-a-backup.cms"
    with ciphertext.open("rb") as data:
        if (
            hashlib.file_digest(data, "sha256").hexdigest()
            != manifest["ciphertext_sha256"]
        ):
            raise RuntimeError("Backup ciphertext checksum mismatch")
    tar_path = LAB / "restore-plain.tar"
    command(
        [
            "openssl",
            "cms",
            "-decrypt",
            "-binary",
            "-inform",
            "DER",
            "-in",
            str(ciphertext),
            "-recip",
            str(LAB / "backup-cert.pem"),
            "-inkey",
            str(LAB / "backup-private.pem"),
            "-passin",
            "file:" + str(LAB / "backup-passphrase"),
            "-out",
            str(tar_path),
        ],
        label="Authenticate and decrypt backup before lab restore",
    )
    unpack = LAB / "restored-plain"
    unpack.mkdir(mode=0o700)
    with tarfile.open(tar_path) as archive:
        archive.extractall(unpack, filter="data")
    tar_path.unlink()
    source = unpack / "snapshot"
    run = uuid.uuid4().hex[:10]
    clinical_db = "care_restore_" + run
    index_db = "archive_restore_" + run
    bucket = "imaging-restore-" + run
    lab = {
        "clinical": {
            "database": clinical_db,
            "username": clinical_db,
            "password": secrets.token_urlsafe(32),
        },
        "index": {
            "database": index_db,
            "username": index_db,
            "password": secrets.token_urlsafe(32),
        },
        "s3": {
            "bucket": bucket,
            "access_key": "restore-" + run,
            "secret_key": secrets.token_urlsafe(32),
        },
        "archive": {
            "url": f"http://127.0.0.1:{port}",
            "username": "restore-archive",
            "password": secrets.token_urlsafe(32),
        },
        "container": "care-imaging-restore-" + run,
        "volume": "care-imaging-restore-local-" + run,
    }
    private_json(LAB / "lab-secrets.json", lab)
    for kind, container, admin in [
        ("clinical", "care-imaging-host-db-1", "care_imaging"),
        ("index", "care-imaging-enterprise-postgres-1", "imaging_admin"),
    ]:
        config = lab[kind]
        # New fixed-format random identifiers; secrets go through stdin, never logs.
        statement = (
            f"CREATE ROLE {config['username']} LOGIN PASSWORD '{config['password']}' NOSUPERUSER NOCREATEDB NOCREATEROLE;\n"
            f"CREATE DATABASE {config['database']} OWNER {config['username']};\n"
            f"REVOKE CONNECT ON DATABASE {config['database']} FROM PUBLIC;\n"
        )
        sql(
            container,
            admin,
            statement,
            "Create NEW isolated " + kind + " lab DB and role",
        )
        dump = source / (
            "clinical.dump" if kind == "clinical" else "archive-index.dump"
        )
        with dump.open("rb") as data:
            command(
                DOCKER
                + [
                    "exec",
                    "-i",
                    container,
                    "pg_restore",
                    "-U",
                    admin,
                    "--role=" + config["username"],
                    "--no-owner",
                    "--no-acl",
                    "--exit-on-error",
                    "--dbname=" + config["database"],
                ],
                stdin=data,
                label="pg_restore whole " + kind + " dump into NEW lab DB",
            )
    mc("mb", "root/" + bucket, label="Create NEW isolated restore bucket")
    mc(
        "admin",
        "user",
        "add",
        "root",
        lab["s3"]["access_key"],
        lab["s3"]["secret_key"],
        label="Create independent lab S3 identity",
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
                "Resource": ["arn:aws:s3:::" + bucket],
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
                "Resource": ["arn:aws:s3:::" + bucket + "/*"],
            },
        ],
    }
    private_json(LAB / "lab-policy.json", policy)
    mc(
        "admin",
        "policy",
        "create",
        "root",
        "restore-" + run,
        str(LAB / "lab-policy.json"),
        label="Create bucket-specific restore IAM policy",
    )
    mc(
        "admin",
        "policy",
        "attach",
        "root",
        "restore-" + run,
        "--user",
        lab["s3"]["access_key"],
        label="Bind independent lab identity to its bucket only",
    )
    mc(
        "mirror",
        str(source / "opaque-bucket"),
        "root/" + bucket,
        label="mc mirror complete opaque bucket backup into NEW bucket",
    )
    config = json.loads((source / "source-archive-config.json").read_text())
    config["Name"] = "CARE Imaging isolated synthetic restore lab"
    config["RegisteredUsers"] = {lab["archive"]["username"]: lab["archive"]["password"]}
    config["PostgreSQL"].update(
        {
            "Database": index_db,
            "Username": index_db,
            "Password": lab["index"]["password"],
        }
    )
    config["AwsS3Storage"].update(
        {
            "BucketName": bucket,
            "AccessKey": lab["s3"]["access_key"],
            "SecretKey": lab["s3"]["secret_key"],
        }
    )
    private_json(LAB / "lab-archive.json", config)
    command(
        DOCKER
        + [
            "run",
            "-d",
            "--name",
            lab["container"],
            "--network",
            "care-imaging-enterprise_archive",
            "-p",
            f"127.0.0.1:{port}:8042",
            "-e",
            "AWS_EC2_METADATA_DISABLED=true",
            "--mount",
            f"type=bind,src={LAB / 'lab-archive.json'},dst=/etc/orthanc/restore.json,readonly",
            "--mount",
            f"type=volume,src={lab['volume']},dst=/var/lib/orthanc/db",
            "jodogne/orthanc-plugins:1.13.1@sha256:fcce4cfa93f6e98da82457a43c70b580b3ae6d07e9bbbcb837aee656309e03fa",
            "/etc/orthanc/restore.json",
        ],
        label="Start NEW isolated restored Orthanc on loopback lab port",
    )
    restored_hashes = None
    for _ in range(60):
        try:
            restored_hashes = archive_hashes(lab["archive"])
            break
        except Exception:
            time.sleep(0.5)
    if restored_hashes is None:
        raise RuntimeError("Restored archive did not become ready")
    expected_hashes = json.loads((source / "archive-a-hashes.json").read_text())
    if restored_hashes != expected_hashes:
        raise RuntimeError(
            "Restored DICOM bytes/index membership differ from quiescent source"
        )
    credential = lab["clinical"]
    database_url = f"postgres://{credential['username']}:{credential['password']}@127.0.0.1:55432/{credential['database']}"
    clinical_evidence(database_url, LAB / "restored-clinical-evidence.json")
    expected = json.loads((source / "clinical-evidence.json").read_text())
    actual = json.loads((LAB / "restored-clinical-evidence.json").read_text())
    if expected != actual:
        raise RuntimeError("Restored CARE orders/studies/reports/receipt links differ")
    for receipt in actual["receipts"]:
        if restored_hashes.get(receipt["archive_instance_id"]) != receipt["checksum"]:
            raise RuntimeError(
                "Restored durable receipt does not match restored DICOM bytes"
            )
    b = archive_hashes(SECRETS["archives"]["b"])
    if b != json.loads((LAB / "archive-b-before.json").read_text()):
        raise RuntimeError("Tenant B archive changed during isolated restore")
    private_json(
        LAB / "restore-result.json",
        {
            "success": True,
            "new_resources_only": True,
            "restored_archive_instances": len(restored_hashes),
            "clinical_counts": {key: len(value) for key, value in actual.items()},
            "all_dicom_sha256_equal": True,
            "clinical_links_equal": True,
            "all_durable_receipt_hashes_verified": True,
            "tenant_b_hashes_unchanged": True,
            "tenant_b_instances": len(b),
            "restore_seconds": round(time.monotonic() - started, 3),
            "restored_archive_url": lab["archive"]["url"],
            "clinical_database": clinical_db,
            "index_database": index_db,
            "bucket": bucket,
            "production_rpo_rto_claim": False,
        },
    )
    # Only task-created private plaintext recovery staging is removed. Source
    # tenant resources and the newly restored lab are deliberately retained.
    import shutil

    shutil.rmtree(unpack)
    (LAB / "restored-clinical-evidence.json").unlink()
    print(json.dumps(json.loads((LAB / "restore-result.json").read_text())))


if __name__ == "__main__":
    restore()
