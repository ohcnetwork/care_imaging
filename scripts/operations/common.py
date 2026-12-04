"""Helpers for the synthetic operator backup/restore drill only."""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import time

import requests

ROOT = Path(__file__).resolve().parents[2]
LAB = Path(
    os.environ.get("CARE_IMAGING_RESTORE_LAB_DIR", str(ROOT / "artifacts/restore-lab"))
).resolve()
if (ROOT / "artifacts").resolve() not in LAB.parents:
    raise RuntimeError(
        "Restore drill output must be a fresh directory under artifacts/"
    )
LAB.mkdir(mode=0o700, parents=True, exist_ok=True)
DOCKER = ["docker", "--host=unix:///var/run/docker.sock"]
ENV = {
    k: v
    for k, v in os.environ.items()
    if k
    not in {
        "DOCKER_HOST",
        "DOCKER_CONTEXT",
        "DOCKER_TLS",
        "DOCKER_TLS_VERIFY",
        "DOCKER_CERT_PATH",
    }
}
SECRETS = json.loads((ROOT / "artifacts/enterprise/secrets.json").read_text())


def command(args, *, label, output=None, input=None, stdin=None, env=None):
    started = time.monotonic()
    result = subprocess.run(
        args,
        input=input,
        stdin=stdin,
        stdout=output or subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env or ENV,
    )
    record = {
        "operation": label,
        "exit_code": result.returncode,
        "elapsed_seconds": round(time.monotonic() - started, 3),
    }
    with (LAB / "commands.jsonl").open("a") as log:
        log.write(json.dumps(record) + "\n")
    if result.returncode:
        # Commands/config can include credentials; never emit their raw errors.
        raise RuntimeError(f"Operator command failed: {label}")
    return result.stdout if output is None else None


def private_json(path, value):
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")
    path.chmod(0o600)


def archive_hashes(config):
    session = requests.Session()
    session.trust_env = False
    session.auth = (config["username"], config["password"])
    response = session.get(config["url"] + "/instances", timeout=30)
    response.raise_for_status()
    hashes = {}
    for instance in response.json():
        digest = hashlib.sha256()
        with session.get(
            config["url"] + f"/instances/{instance}/file", stream=True, timeout=30
        ) as data:
            data.raise_for_status()
            for block in data.iter_content(1024 * 1024):
                digest.update(block)
        hashes[instance] = digest.hexdigest()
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
        }
    )
    evidence = ROOT / "scripts/operations/orm_evidence.py"
    command(
        [
            "bash",
            str(ROOT / "scripts/host_manage.sh"),
            "shell",
            "--command",
            f"exec(compile(open({str(evidence)!r}).read(), {str(evidence)!r}, 'exec'))",
        ],
        label="CARE ORM read-only clinical/link evidence",
        env=env,
    )


def mc(*args, label):
    return command(
        [
            str(ROOT / "artifacts/enterprise/bin/mc"),
            "--config-dir",
            str(ROOT / "artifacts/enterprise/mc-config"),
            "--json",
            *args,
        ],
        label=label,
    )
