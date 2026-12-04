#!/usr/bin/env python3
"""Cloud-VFS-only lossless image flattening; preserves upstream filesystem/provenance."""

import hashlib
import json
import os
import subprocess
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "artifacts/seaweed"
SOURCE = "chrislusf/seaweedfs:4.56@sha256:01e431db4f26c46be5c9a038e52931e7a067066b4d1fa3cbf08f720481f8466d"
TARGET = "care-imaging-seaweedfs-flat:4.56"
DOCKER = ["docker", "--host=unix:///var/run/docker.sock"]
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


def run(*args):
    return subprocess.check_output(DOCKER + list(args), env=ENV, text=True).strip()


def binary_hash(container):
    process = subprocess.Popen(
        DOCKER + ["cp", container + ":/usr/bin/weed", "-"],
        env=ENV,
        stdout=subprocess.PIPE,
    )
    with tarfile.open(fileobj=process.stdout, mode="r|*") as archive:
        entry = next(item for item in archive if item.isfile())
        with archive.extractfile(entry) as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
    assert process.wait() == 0
    return digest


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    info = json.loads(run("image", "inspect", SOURCE))[0]
    config = info["Config"]
    temporary = "care-imaging-seaweed-flatten-source"
    run(
        "create",
        "--name",
        temporary,
        "--network",
        "none",
        "--entrypoint",
        "/bin/true",
        SOURCE,
    )
    try:
        expected = binary_hash(temporary)
        changes = []
        for key in ("Entrypoint", "Cmd"):
            if config.get(key):
                changes += ["-c", key.upper() + " " + json.dumps(config[key])]
        if config.get("WorkingDir"):
            changes += ["-c", "WORKDIR " + config["WorkingDir"]]
        for value in config.get("Env", []):
            changes += ["-c", "ENV " + value]
        for name in config.get("Volumes", {}):
            changes += ["-c", "VOLUME " + json.dumps([name])]
        for key, value in config.get("Labels", {}).items():
            changes += ["-c", "LABEL " + key + "=" + json.dumps(value)]
        changes += ["-c", "LABEL care-imaging.source-manifest=" + json.dumps(SOURCE)]
        exported = subprocess.Popen(
            DOCKER + ["export", temporary], env=ENV, stdout=subprocess.PIPE
        )
        imported = subprocess.run(
            DOCKER + ["import", *changes, "-", TARGET],
            stdin=exported.stdout,
            env=ENV,
            capture_output=True,
            text=True,
            check=True,
        )
        exported.stdout.close()
        assert exported.wait() == 0
        target_id = imported.stdout.strip()
    finally:
        run("rm", "-v", temporary)
    check = "care-imaging-seaweed-flatten-check"
    run(
        "create",
        "--name",
        check,
        "--network",
        "none",
        "--entrypoint",
        "/bin/true",
        TARGET,
    )
    try:
        assert binary_hash(check) == expected
    finally:
        run("rm", "-v", check)
    version = run(
        "run",
        "--rm",
        "--network",
        "none",
        "--entrypoint",
        "/usr/bin/weed",
        TARGET,
        "version",
    )
    assert "4.56" in version
    report = {
        "source_manifest": SOURCE,
        "source_image_id": info["Id"],
        "runtime_image_id": target_id,
        "runtime_image_tag": TARGET,
        "operation": "Docker export/import of unused pristine upstream image; no source or filesystem modifications",
        "weed_binary_sha256": expected,
        "same_binary_sha256_verified": True,
        "runtime_version": version,
        "reason": "Managed Cloud VFS layer amplification; normal hosts use original official digest",
    }
    (OUT / "cloud-image.json").write_text(json.dumps(report, indent=2) + "\n")
    (OUT / "runtime-image.env").write_text(
        "CARE_IMAGING_SEAWEED_IMAGE=" + target_id + "\n"
    )
    # Only this task's now-unused pristine source image, never a global prune.
    run("image", "rm", SOURCE)
    print(
        "Verified lossless task-owned Cloud image flattening; upstream binary hash/version unchanged"
    )


if __name__ == "__main__":
    main()
