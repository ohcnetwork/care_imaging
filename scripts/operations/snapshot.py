#!/usr/bin/env python3
"""Quiesce synthetic tenant A only, take a complete operator snapshot, resume."""

import json
import os
import signal
import time
from pathlib import Path

from common import (
    DOCKER,
    ENV,
    LAB,
    ROOT,
    SECRETS,
    archive_hashes,
    clinical_evidence,
    command,
    mc,
    private_json,
)


def snapshot():
    active = ROOT / "artifacts/runtime/active-storage.json"
    if (
        active.exists()
        and json.loads(active.read_text()).get("profile") != "enterprise"
    ):
        raise RuntimeError(
            "This historical MinIO drill cannot snapshot the active maintained provider; "
            "refuse to combine its old index/objects with the current clinical database"
        )
    stage = LAB / "snapshot-plain"
    if stage.exists():
        raise RuntimeError(
            "A snapshot staging directory already exists; refuse to mix snapshots"
        )
    stage.mkdir(mode=0o700)
    # Baselines use supported Orthanc REST retrieval, never archive SQL/object keys.
    private_json(
        stage / "archive-a-hashes.json", archive_hashes(SECRETS["archives"]["a"])
    )
    private_json(
        LAB / "archive-b-before.json", archive_hashes(SECRETS["archives"]["b"])
    )
    pidfile = ROOT / "artifacts/runtime/host-synthetic-a.pid"
    pid = int(pidfile.read_text())
    argv = Path(f"/proc/{pid}/cmdline").read_bytes()
    if (
        b"/workspace/integration/care/.venv/bin/python" not in argv
        or b"runserver" not in argv
    ):
        raise RuntimeError("PID does not identify the synthetic CARE A process")
    started = time.monotonic()
    stopped_archive = False
    os.kill(pid, signal.SIGTERM)
    try:
        for _ in range(100):
            state = Path(f"/proc/{pid}/stat")
            if not state.exists() or state.read_text().split()[2] == "Z":
                break
            time.sleep(0.1)
        else:
            raise RuntimeError("CARE A did not stop; refuse inconsistent snapshot")
        command(
            DOCKER + ["stop", "--time", "30", "care-imaging-enterprise-archive-a-1"],
            label="Quiesce archive A cleanly; tenant B stays running",
        )
        stopped_archive = True
        clinical_evidence(
            "postgres://care_imaging_app:synthetic_a_only@127.0.0.1:55432/care_imaging",
            stage / "clinical-evidence.json",
        )
        for container, admin, database, name in [
            ("care-imaging-host-db-1", "care_imaging", "care_imaging", "clinical.dump"),
            (
                "care-imaging-enterprise-postgres-1",
                "imaging_admin",
                "imaging_a",
                "archive-index.dump",
            ),
        ]:
            with (stage / name).open("wb") as out:
                command(
                    DOCKER
                    + [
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
                    label="pg_dump " + name,
                    output=out,
                )
        mc(
            "mirror",
            "root/imaging-a",
            str(stage / "opaque-bucket"),
            label="mc mirror entire quiesced tenant A bucket, opaque namespace",
        )
        source = json.loads((ROOT / "artifacts/enterprise/archive-a.json").read_text())
        private_json(stage / "source-archive-config.json", source)
        private_json(
            stage / "source-tenant-secrets.json",
            {
                "archive": SECRETS["archives"]["a"],
                "postgres": SECRETS["postgres"]["tenants"]["a"],
                "s3": SECRETS["minio"]["tenants"]["a"],
            },
        )
        private_json(
            stage / "versions.json",
            {
                "care": command(
                    ["git", "-C", "/workspace/integration/care", "rev-parse", "HEAD"],
                    label="Record exact CARE integration commit",
                )
                .decode()
                .strip(),
                "archive_image": "jodogne/orthanc-plugins:1.13.1@sha256:fcce4cfa93f6e98da82457a43c70b580b3ae6d07e9bbbcb837aee656309e03fa",
                "snapshot_mode": "application web stopped; archive A stopped cleanly; no workers/importers writing",
            },
        )
    finally:
        if stopped_archive:
            command(
                DOCKER + ["start", "care-imaging-enterprise-archive-a-1"],
                label="Resume archive A",
            )
        env = dict(ENV)
        env["CARE_IMAGING_ARCHIVE_PROFILE"] = "enterprise"
        command(
            ["bash", str(ROOT / "scripts/host_start.sh")],
            label="Resume CARE web A",
            env=env,
        )
    elapsed = round(time.monotonic() - started, 3)
    for _ in range(60):
        try:
            import requests

            response = requests.get("http://127.0.0.1:9000/ping/", timeout=2)
            if response.status_code == 200:
                break
        except requests.RequestException:
            pass
        time.sleep(0.5)
    else:
        raise RuntimeError("CARE A did not resume readiness")
    after_b = archive_hashes(SECRETS["archives"]["b"])
    if after_b != json.loads((LAB / "archive-b-before.json").read_text()):
        raise RuntimeError("Tenant B changed during the snapshot window")
    private_json(
        LAB / "snapshot-result.json",
        {
            "quiescent_capture_seconds": elapsed,
            "tenant_a_resumed": True,
            "tenant_b_unchanged": True,
            "tenant_b_instances": len(after_b),
            "plaintext_staging_private": True,
        },
    )
    print(
        json.dumps(
            {
                "snapshot_complete": True,
                "tenant_a_resumed": True,
                "tenant_b_unchanged": True,
                "capture_seconds": elapsed,
            }
        )
    )


if __name__ == "__main__":
    snapshot()
