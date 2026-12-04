#!/usr/bin/env python3
"""Encrypted, consistent restore drill for the task's maintained S3 profile.

Only fixed synthetic loopback source deployments are supported. Source clinical
tables and archive objects are not interpreted for backup: native database dumps
and AWS CLI whole-bucket sync preserve the complete operator namespace. Restores
always create new databases/roles, a new bucket/store and a new archive.
"""

import argparse
import hashlib
import importlib.util
import json
import os
import secrets
import signal
import socket
import subprocess
import tarfile
import time
import uuid
from pathlib import Path

import boto3
import psycopg
import pydicom
import requests
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

ROOT = Path(__file__).resolve().parents[2]
LAB = Path(
    os.environ.get(
        "CARE_IMAGING_SWRESTORE_LAB_DIR", ROOT / "artifacts/seaweed-restore-lab"
    )
).resolve()
ENV = {
    key: value
    for key, value in os.environ.items()
    if key
    not in {
        "DOCKER_HOST",
        "DOCKER_CONTEXT",
        "DOCKER_TLS",
        "DOCKER_TLS_VERIFY",
        "DOCKER_CERT_PATH",
    }
}
DOCKER = ["docker", "--host=unix:///var/run/docker.sock"]
SOURCE = ROOT / "artifacts/seaweed"
NETWORK = "care-imaging-seaweed_archive"
ORTHANC_IMAGE = "jodogne/orthanc-plugins:1.13.1@sha256:fcce4cfa93f6e98da82457a43c70b580b3ae6d07e9bbbcb837aee656309e03fa"
SEAWEED_IMAGE = "chrislusf/seaweedfs:4.56@sha256:01e431db4f26c46be5c9a038e52931e7a067066b4d1fa3cbf08f720481f8466d"
AWS_CLI = ["uvx", "--from", "awscli==1.46.3", "aws"]


def private_json(path, value):
    path.write_text(json.dumps(value, sort_keys=True, indent=2) + "\n")
    path.chmod(0o600)


def command(args, *, label, output=None, input=None, stdin=None, env=None):
    started = time.monotonic()
    result = subprocess.run(
        args,
        check=False,
        input=input,
        stdin=stdin,
        stdout=output or subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env or ENV,
    )
    with (LAB / "commands.jsonl").open("a") as log:
        log.write(
            json.dumps(
                {
                    "operation": label,
                    "exit_code": result.returncode,
                    "elapsed_seconds": round(time.monotonic() - started, 3),
                }
            )
            + "\n"
        )
    if result.returncode:
        # Record no raw credential-bearing command/errors in the evidence log.
        (LAB / "last-command-error.private").write_bytes(result.stderr)
        (LAB / "last-command-error.private").chmod(0o600)
        raise RuntimeError(f"Operator command failed: {label}")
    return result.stdout if output is None else None


def source_config():
    marker = json.loads((ROOT / "artifacts/runtime/active-storage.json").read_text())
    config = json.loads((SOURCE / "secrets.json").read_text())
    if marker.get("profile") != "seaweed" or config.get("provider") != "seaweedfs":
        raise RuntimeError(
            "This drill requires the explicitly active maintained synthetic provider"
        )
    if {key: config["archives"][key]["url"] for key in ("a", "b")} != {
        "a": "http://127.0.0.1:8048",
        "b": "http://127.0.0.1:8049",
    }:
        raise RuntimeError("Refusing an unknown archive deployment")
    return config


def archive_session(config):
    session = requests.Session()
    session.trust_env = False
    session.auth = (config["username"], config["password"])
    return session


def archive_hashes(config, synthetic_guard=False):
    hashes = {}
    generated_performance = {}
    if synthetic_guard:
        # The performance helper can be interrupted before its final manifest.
        # Include only exact retained originals with all task-specific markers;
        # a name alone is not sufficient provenance for this exception.
        for path in (ROOT / "artifacts/performance").glob("*/ct-*.dcm"):
            data = pydicom.dcmread(path, stop_before_pixels=True)
            if (
                str(getattr(data, "PatientName", "")) == "TEST^PERFORMANCE"
                and str(getattr(data, "IssuerOfPatientID", ""))
                == "PERFORMANCE-SYNTHETIC-REQUIRES-REVIEW"
                and str(getattr(data, "StudyDescription", ""))
                == "Generated 20 MiB software performance phantom"
                and data.Rows == data.Columns == 512
            ):
                with path.open("rb") as original:
                    generated_performance[str(data.SOPInstanceUID)] = (
                        hashlib.file_digest(original, "sha256").hexdigest()
                    )
    with archive_session(config) as session:
        response = session.get(
            config["url"] + "/instances", timeout=30, allow_redirects=False
        )
        response.raise_for_status()
        for instance in response.json():
            expected_generated_hash = None
            if synthetic_guard:
                tags = session.get(
                    config["url"] + f"/instances/{instance}/simplified-tags",
                    timeout=30,
                    allow_redirects=False,
                )
                tags.raise_for_status()
                values = tags.json()
                if "SYNTHETIC" not in str(values.get("PatientName", "")).upper():
                    expected_generated_hash = generated_performance.get(
                        values.get("SOPInstanceUID")
                    )
                    if expected_generated_hash is None:
                        raise RuntimeError(
                            "Refusing unproven non-synthetic archive data"
                        )
            digest = hashlib.sha256()
            with session.get(
                config["url"] + f"/instances/{instance}/file",
                stream=True,
                timeout=30,
                allow_redirects=False,
            ) as data:
                data.raise_for_status()
                for block in data.iter_content(1024 * 1024):
                    digest.update(block)
            hashes[instance] = digest.hexdigest()
            if expected_generated_hash and hashes[instance] != expected_generated_hash:
                raise RuntimeError(
                    "Archive bytes differ from the known generated performance original"
                )
    return hashes


def clinical_evidence(database_url, output):
    env = dict(ENV)
    env.update(
        {
            "DATABASE_URL": database_url,
            "CARE_IMAGING_TENANT": "synthetic-a",
            "CARE_IMAGING_TENANT_ID": "synthetic-a",
            "RESTORE_EVIDENCE_OUTPUT": str(output),
            "ADDITIONAL_PLUGS": '[{"name":"care_imaging","package_name":"care-imaging","version":"==0.1.0"}]',
            "PGOPTIONS": "-c default_transaction_read_only=on",
        }
    )
    evidence = ROOT / "scripts/operations/orm_evidence.py"
    code = (
        "from care.emr.models import Patient; "
        "assert not Patient.objects.exclude(name__icontains='Synthetic').exists(), 'Non-synthetic patient'; "
        f"exec(compile(open({str(evidence)!r}).read(), {str(evidence)!r}, 'exec'))"
    )
    command(
        ["bash", str(ROOT / "scripts/host_manage.sh"), "shell", "--command", code],
        label="Read-only CARE ORM identity/receipt/link evidence",
        env=env,
    )


def aws_env(identity):
    env = dict(ENV)
    env.update(
        {
            "AWS_ACCESS_KEY_ID": identity["access_key"],
            "AWS_SECRET_ACCESS_KEY": identity["secret_key"],
            "AWS_DEFAULT_REGION": "us-east-1",
            "AWS_EC2_METADATA_DISABLED": "true",
        }
    )
    env["NO_PROXY"] = ",".join(
        filter(None, [env.get("NO_PROXY", ""), "127.0.0.1", "localhost"])
    )
    return env


def aws(endpoint, identity, *args, label):
    return command(
        [*AWS_CLI, "--endpoint-url", endpoint, *args],
        label=label,
        env=aws_env(identity),
    )


def snapshot():
    config = source_config()
    stage = LAB / "snapshot-plain"
    if stage.exists() or (LAB / "tenant-a-backup.cms").exists():
        raise RuntimeError("Refusing to mix or overwrite an existing snapshot")
    # Check this before stopping any service or creating backup staging.
    preflight_a = archive_hashes(config["archives"]["a"], synthetic_guard=True)
    expected_b = archive_hashes(config["archives"]["b"], synthetic_guard=True)
    pidfile = ROOT / "artifacts/runtime/host-synthetic-a.pid"
    pid = int(pidfile.read_text())
    argv = Path(f"/proc/{pid}/cmdline").read_bytes()
    if (
        b"/workspace/integration/care/.venv/bin/python" not in argv
        or b"runserver" not in argv
    ):
        raise RuntimeError("Tracked PID is not the isolated synthetic CARE A server")
    process_env = dict(
        item.split(b"=", 1)
        for item in Path(f"/proc/{pid}/environ").read_bytes().split(b"\0")
        if b"=" in item
    )
    if process_env.get(b"CARE_IMAGING_ARCHIVE_URL") != b"http://127.0.0.1:8048":
        raise RuntimeError("CARE A does not point to the selected archive")
    b_pidfile = ROOT / "artifacts/runtime/host-synthetic-b.pid"
    b_pid = int(b_pidfile.read_text())
    b_start = Path(f"/proc/{b_pid}/stat").read_text().split()[21]
    stage.mkdir(mode=0o700)
    private_json(LAB / "archive-b-before.json", expected_b)
    started = time.monotonic()
    stopped = False
    os.kill(pid, signal.SIGTERM)
    try:
        for _ in range(100):
            state = Path(f"/proc/{pid}/stat")
            if not state.exists() or state.read_text().split()[2] == "Z":
                break
            time.sleep(0.1)
        else:
            raise RuntimeError("CARE A did not stop; no consistent capture possible")
        # The first attempted capture exposed a preflight-to-quiesce race.
        # Authoritative inventory is taken only after web stops. Two stable
        # polls also detect an external importer still writing to the archive.
        expected_a = archive_hashes(config["archives"]["a"], synthetic_guard=True)
        time.sleep(1)
        stable_a = archive_hashes(config["archives"]["a"], synthetic_guard=True)
        if stable_a != expected_a:
            raise RuntimeError("Archive A still has writers after web quiescence")
        private_json(stage / "archive-a-hashes.json", expected_a)
        private_json(
            stage / "quiescence-evidence.json",
            {
                "authoritative_inventory_after_web_stop": True,
                "two_stable_archive_polls": True,
                "preflight_instances": len(preflight_a),
                "captured_instances": len(expected_a),
                "b_pid": b_pid,
                "b_process_start_ticks": b_start,
            },
        )
        command(
            [*DOCKER, "stop", "--time", "30", "care-imaging-seaweed-archive-a-1"],
            label="Quiesce only archive A",
        )
        stopped = True
        clinical_evidence(
            "postgres://care_imaging_app:synthetic_a_only@127.0.0.1:55432/care_imaging",
            stage / "clinical-evidence.json",
        )
        for container, admin, database, filename in (
            ("care-imaging-host-db-1", "care_imaging", "care_imaging", "clinical.dump"),
            (
                "care-imaging-seaweed-postgres-1",
                "imaging_admin",
                "imaging_a",
                "archive-index.dump",
            ),
        ):
            with (stage / filename).open("wb") as out:
                command(
                    [
                        *DOCKER,
                        "exec",
                        container,
                        "pg_dump",
                        "-U",
                        admin,
                        "--format=custom",
                        "--no-owner",
                        "--no-acl",
                        database,
                    ],
                    label="Capture complete " + filename,
                    output=out,
                )
        aws(
            "http://127.0.0.1:9103",
            config["s3"]["admin"],
            "s3",
            "sync",
            "s3://" + config["s3"]["tenants"]["a"]["bucket"],
            str(stage / "opaque-bucket"),
            "--only-show-errors",
            label="AWS CLI whole opaque bucket snapshot",
        )
        private_json(
            stage / "source-archive-config.json",
            json.loads((SOURCE / "archive-a.json").read_text()),
        )
        private_json(
            stage / "versions.json",
            {
                "provider": "SeaweedFS4.56",
                "provider_image": SEAWEED_IMAGE,
                "archive_image": ORTHANC_IMAGE,
                "awscli": command(
                    [*AWS_CLI, "--version"],
                    label="Record standard operator CLI version",
                )
                .decode()
                .strip(),
                "care_commit": command(
                    ["git", "-C", "/workspace/integration/care", "rev-parse", "HEAD"],
                    label="Record CARE commit",
                )
                .decode()
                .strip(),
            },
        )
    finally:
        if stopped:
            command(
                [*DOCKER, "start", "care-imaging-seaweed-archive-a-1"],
                label="Resume source archive A",
            )
        pidfile.unlink(missing_ok=True)
        env = dict(ENV)
        for name in (
            "DATABASE_URL",
            "REDIS_URL",
            "CELERY_BROKER_URL",
            "DJANGO_SECRET_KEY",
            "DJANGO_SETTINGS_MODULE",
        ):
            env.pop(name, None)
        env.update(
            {
                "CARE_IMAGING_TENANT": "synthetic-a",
                "CARE_IMAGING_ARCHIVE_PROFILE": "seaweed",
            }
        )
        command(
            ["bash", str(ROOT / "scripts/host_start.sh")],
            label="Resume source CARE A",
            env=env,
        )
    for _ in range(60):
        try:
            if (
                requests.get("http://127.0.0.1:9000/ping/", timeout=2).status_code
                == 200
            ):
                break
        except requests.RequestException:
            pass
        time.sleep(0.5)
    else:
        raise RuntimeError("CARE A did not return to readiness")
    if archive_hashes(config["archives"]["b"]) != expected_b:
        raise RuntimeError("Tenant B changed during capture")
    if (
        int(b_pidfile.read_text()) != b_pid
        or Path(f"/proc/{b_pid}/stat").read_text().split()[21] != b_start
    ):
        raise RuntimeError("Tenant B process was restarted during capture")
    private_json(
        LAB / "snapshot-result.json",
        {
            "success": True,
            "provider": "seaweedfs",
            "quiescent_capture_seconds": round(time.monotonic() - started, 3),
            "tenant_a_resumed": True,
            "tenant_b_unchanged": True,
            "tenant_b_instances": len(expected_b),
            "source_instances": len(expected_a),
            "authoritative_inventory_after_web_stop": True,
            "two_stable_archive_polls": True,
            "tenant_b_process_unchanged": True,
            "operator_whole_namespace_backup": True,
        },
    )


def encrypt():
    spec = importlib.util.spec_from_file_location(
        "seaweed_cms", ROOT / "scripts/operations/encrypt_backup.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.LAB, module.ENV, module.command, module.private_json = (
        LAB,
        ENV,
        command,
        private_json,
    )
    module.encrypt()


def sql(container, admin, statement, label):
    return command(
        [
            *DOCKER,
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


def s3_client(endpoint, identity):
    return boto3.client(
        "s3",
        endpoint_url=endpoint,
        region_name="us-east-1",
        aws_access_key_id=identity["access_key"],
        aws_secret_access_key=identity["secret_key"],
        config=Config(
            signature_version="s3v4",
            s3={"addressing_style": "path"},
            proxies={},
            connect_timeout=5,
            read_timeout=10,
        ),
    )


def restore():
    config = source_config()
    if (LAB / "restore-result.json").exists() or (LAB / "lab-secrets.json").exists():
        raise RuntimeError("Existing restore resources will not be overwritten")
    for port in (8050, 9104):
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", port))
    started = time.monotonic()
    manifest = json.loads((LAB / "backup-manifest.json").read_text())
    ciphertext = LAB / "tenant-a-backup.cms"
    with ciphertext.open("rb") as data:
        if (
            hashlib.file_digest(data, "sha256").hexdigest()
            != manifest["ciphertext_sha256"]
        ):
            raise RuntimeError("Ciphertext checksum mismatch")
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
        label="Authenticate/decrypt maintained-provider backup",
    )
    unpack = LAB / "restored-plain"
    unpack.mkdir(mode=0o700)
    with tarfile.open(tar_path) as archive:
        archive.extractall(unpack, filter="data")
    tar_path.unlink()
    source = unpack / "snapshot"
    run = uuid.uuid4().hex[:10]
    lab = {
        "clinical": {
            "database": "care_swrestore_" + run,
            "username": "care_swrestore_" + run,
            "password": secrets.token_urlsafe(32),
        },
        "index": {
            "database": "archive_swrestore_" + run,
            "username": "archive_swrestore_" + run,
            "password": secrets.token_urlsafe(32),
        },
        "s3": {
            "bucket": "imaging-swrestore-" + run,
            "access_key": "swrestore-" + run,
            "secret_key": secrets.token_urlsafe(32),
        },
        "admin": {
            "access_key": "labadmin-" + run,
            "secret_key": secrets.token_urlsafe(32),
        },
        "archive": {
            "url": "http://127.0.0.1:8050",
            "username": "restored-synthetic",
            "password": secrets.token_urlsafe(32),
        },
        "seaweed_container": "care-imaging-swrestore-store-" + run,
        "archive_container": "care-imaging-swrestore-archive-" + run,
        "data_volume": "care-imaging-swrestore-store-" + run,
        "archive_volume": "care-imaging-swrestore-archive-" + run,
    }
    private_json(LAB / "lab-secrets.json", lab)
    for kind, container, admin in (
        ("clinical", "care-imaging-host-db-1", "care_imaging"),
        ("index", "care-imaging-seaweed-postgres-1", "imaging_admin"),
    ):
        role = lab[kind]
        sql(
            container,
            admin,
            f"CREATE ROLE {role['username']} LOGIN PASSWORD '{role['password']}' NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;\n"
            f"CREATE DATABASE {role['database']} OWNER {role['username']};\nREVOKE CONNECT ON DATABASE {role['database']} FROM PUBLIC;\n",
            "Create NEW isolated " + kind + " restore database/role",
        )
        with (
            source / ("clinical.dump" if kind == "clinical" else "archive-index.dump")
        ).open("rb") as data:
            command(
                [
                    *DOCKER,
                    "exec",
                    "-i",
                    container,
                    "pg_restore",
                    "-U",
                    admin,
                    "--role=" + role["username"],
                    "--no-owner",
                    "--no-acl",
                    "--exit-on-error",
                    "--dbname=" + role["database"],
                ],
                label="Restore whole " + kind + " DB into NEW resource",
                stdin=data,
            )
    identities = [
        {
            "name": "labadmin",
            "credentials": [
                {
                    "accessKey": lab["admin"]["access_key"],
                    "secretKey": lab["admin"]["secret_key"],
                }
            ],
            "actions": ["Admin", "Read", "List", "Tagging", "Write"],
        },
        {
            "name": "restored-archive",
            "credentials": [
                {
                    "accessKey": lab["s3"]["access_key"],
                    "secretKey": lab["s3"]["secret_key"],
                }
            ],
            "actions": [
                action + ":" + lab["s3"]["bucket"]
                for action in ("Read", "List", "Tagging", "Write")
            ],
        },
    ]
    private_json(LAB / "lab-s3.json", {"identities": identities})
    image = SEAWEED_IMAGE
    cloud = SOURCE / "cloud-image.json"
    if cloud.exists():
        provenance = json.loads(cloud.read_text())
        if (
            not provenance.get("same_binary_sha256_verified")
            or provenance.get("source_manifest") != SEAWEED_IMAGE
        ):
            raise RuntimeError("Unverified local provider artifact")
        image = provenance["runtime_image_id"]
    command(
        [
            *DOCKER,
            "run",
            "-d",
            "--name",
            lab["seaweed_container"],
            "--network",
            NETWORK,
            "-p",
            "127.0.0.1:9104:8333",
            "--mount",
            f"type=bind,src={LAB / 'lab-s3.json'},dst=/etc/seaweedfs/s3.json,readonly",
            "--mount",
            f"type=volume,src={lab['data_volume']},dst=/data",
            image,
            "server",
            "-dir=/data",
            "-ip=" + lab["seaweed_container"],
            "-ip.bind=0.0.0.0",
            "-filer",
            "-s3",
            "-s3.port=8333",
            "-s3.config=/etc/seaweedfs/s3.json",
            "-s3.iam.readOnly=true",
            "-s3.port.iceberg=0",
            "-s3.port.lance=0",
            "-master.volumeSizeLimitMB=16",
            "-volume.max=8",
        ],
        label="Start NEW private maintained object store",
    )
    client = s3_client("http://127.0.0.1:9104", lab["admin"])
    for _ in range(90):
        try:
            client.list_buckets()
            break
        except (BotoCoreError, ClientError):
            time.sleep(0.5)
    else:
        raise RuntimeError("New lab S3 store did not become ready")
    client.create_bucket(Bucket=lab["s3"]["bucket"])
    aws(
        "http://127.0.0.1:9104",
        lab["admin"],
        "s3",
        "sync",
        str(source / "opaque-bucket"),
        "s3://" + lab["s3"]["bucket"],
        "--only-show-errors",
        label="Restore complete opaque backup to NEW bucket",
    )
    archive = json.loads((source / "source-archive-config.json").read_text())
    archive["Name"] = "CARE Imaging maintained-provider isolated synthetic restore"
    archive["RegisteredUsers"] = {
        lab["archive"]["username"]: lab["archive"]["password"]
    }
    archive["PostgreSQL"].update(
        {
            "Database": lab["index"]["database"],
            "Username": lab["index"]["username"],
            "Password": lab["index"]["password"],
        }
    )
    archive["AwsS3Storage"].update(
        {
            "BucketName": lab["s3"]["bucket"],
            "AccessKey": lab["s3"]["access_key"],
            "SecretKey": lab["s3"]["secret_key"],
            "Endpoint": "http://" + lab["seaweed_container"] + ":8333",
        }
    )
    private_json(LAB / "lab-archive.json", archive)
    command(
        [
            *DOCKER,
            "run",
            "-d",
            "--name",
            lab["archive_container"],
            "--network",
            NETWORK,
            "-p",
            "127.0.0.1:8050:8042",
            "-e",
            "AWS_EC2_METADATA_DISABLED=true",
            "--mount",
            f"type=bind,src={LAB / 'lab-archive.json'},dst=/etc/orthanc/restore.json,readonly",
            "--mount",
            f"type=volume,src={lab['archive_volume']},dst=/var/lib/orthanc/db",
            ORTHANC_IMAGE,
            "/etc/orthanc/restore.json",
        ],
        label="Start NEW private restored Orthanc",
    )
    for _ in range(90):
        try:
            hashes = archive_hashes(lab["archive"])
            break
        except requests.RequestException:
            time.sleep(0.5)
    else:
        raise RuntimeError("Restored archive did not become ready")
    expected = json.loads((source / "archive-a-hashes.json").read_text())
    if hashes != expected:
        raise RuntimeError("Restored original DICOM hashes or index membership differ")
    role = lab["clinical"]
    clinical_evidence(
        f"postgres://{role['username']}:{role['password']}@127.0.0.1:55432/{role['database']}",
        LAB / "restored-clinical-evidence.json",
    )
    evidence = json.loads((LAB / "restored-clinical-evidence.json").read_text())
    if evidence != json.loads((source / "clinical-evidence.json").read_text()):
        raise RuntimeError(
            "Restored clinical identities, receipt hashes or report links differ"
        )
    if any(
        hashes.get(row["archive_instance_id"]) != row["checksum"]
        for row in evidence["receipts"]
    ):
        raise RuntimeError("A restored receipt does not match restored original bytes")
    if archive_hashes(config["archives"]["b"]) != json.loads(
        (LAB / "archive-b-before.json").read_text()
    ):
        raise RuntimeError("Tenant B changed during restore")
    private_json(
        LAB / "restore-result.json",
        {
            "success": True,
            "provider": "SeaweedFS4.56",
            "new_resources_only": True,
            "all_original_hashes_equal": True,
            "restored_archive_instances": len(hashes),
            "clinical_links_and_receipts_equal": True,
            "clinical_counts": {key: len(rows) for key, rows in evidence.items()},
            "tenant_b_unchanged": True,
            "restore_seconds": round(time.monotonic() - started, 3),
            "production_rpo_rto_claim": False,
            "archive_url": lab["archive"]["url"],
            "s3_url": "http://127.0.0.1:9104",
            "runtime_provider_image": image,
        },
    )
    print(
        json.dumps(
            {
                "restore_success": True,
                "original_dicom_instances": len(hashes),
                "clinical_links_equal": True,
                "tenant_b_unchanged": True,
            }
        )
    )


def verify():
    source = source_config()
    lab = json.loads((LAB / "lab-secrets.json").read_text())
    denials = {}
    for kind, port, databases in (
        ("clinical", 55432, ("care_imaging", "care_imaging_b")),
        ("index", 5546, ("imaging_a", "imaging_b")),
    ):
        role = lab[kind]
        with psycopg.connect(
            host="127.0.0.1",
            port=port,
            dbname=role["database"],
            user=role["username"],
            password=role["password"],
            connect_timeout=5,
        ):
            pass
        for database in databases:
            try:
                with psycopg.connect(
                    host="127.0.0.1",
                    port=port,
                    dbname=database,
                    user=role["username"],
                    password=role["password"],
                    connect_timeout=5,
                ):
                    raise RuntimeError("Restored role can connect to a source database")
            except psycopg.OperationalError as error:
                if (
                    error.sqlstate != "42501"
                    and "permission denied for database" not in str(error)
                ):
                    raise RuntimeError("Unexpected database denial cause") from None
            denials[kind + ":" + database] = "permission_denied"
    s3_client("http://127.0.0.1:9104", lab["s3"]).head_bucket(
        Bucket=lab["s3"]["bucket"]
    )
    for endpoint in ("http://127.0.0.1:9103", "http://127.0.0.1:9104"):
        client = s3_client(endpoint, lab["s3"])
        for tenant in ("a", "b"):
            try:
                client.head_bucket(Bucket=source["s3"]["tenants"][tenant]["bucket"])
                raise RuntimeError(
                    "Restore credential can access a source tenant bucket"
                )
            except ClientError as error:
                if error.response["ResponseMetadata"]["HTTPStatusCode"] != 403:
                    raise RuntimeError("Unexpected S3 denial cause") from None
            denials[endpoint + ":" + tenant] = "permission_denied"
    private_json(
        LAB / "restore-isolation.json",
        {"success": True, "source_access_denials": denials},
    )
    print(
        json.dumps({"restore_isolation": True, "source_access_denials": len(denials)})
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action", choices=("snapshot", "encrypt", "restore", "verify", "all")
    )
    args = parser.parse_args()
    LAB.mkdir(mode=0o700, parents=True, exist_ok=True)
    LAB.chmod(0o700)
    if args.action == "all":
        for function in (snapshot, encrypt, restore, verify):
            function()
    else:
        globals()[args.action]()


if __name__ == "__main__":
    main()
