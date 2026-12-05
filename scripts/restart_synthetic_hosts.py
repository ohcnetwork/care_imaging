#!/usr/bin/env python3
"""Restart only this task's tracked synthetic CARE web processes.

No databases, archive objects, passwords, fixture states or other services are
changed. Changing archive provider requires a verified synthetic copy first.
"""

import argparse
import json
import os
import signal
import subprocess
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / "artifacts/runtime"


def owned_pid(suffix):
    pidfile = RUNTIME / f"host-synthetic-{suffix}.pid"
    if not pidfile.exists():
        return None
    pid = int(pidfile.read_text())
    path = Path(f"/proc/{pid}/cmdline")
    if not path.exists():
        return None
    command = path.read_bytes()
    if not command:
        return None
    expected = str(ROOT.parent / "integration/care/.venv/bin/python").encode()
    if (
        expected not in command
        or b"manage.py" not in command
        or b"runserver" not in command
    ):
        raise RuntimeError("Recorded PID is not the managed synthetic CARE server")
    return pid


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", choices=["enterprise", "seaweed"], required=True)
    parser.add_argument("--revoke-viewers-reason")
    args = parser.parse_args()
    active = RUNTIME / "active-storage.json"
    previous = (
        json.loads(active.read_text())["profile"] if active.exists() else "enterprise"
    )
    if previous != args.profile:
        proof = ROOT / "artifacts/seaweed/care-audit.json"
        if args.profile != "seaweed" or not proof.exists():
            raise RuntimeError(
                "Provider change requires a verified synthetic archive copy and reviewed cutover"
            )
        result = json.loads(proof.read_text())
        requirements = (
            "synthetic_only",
            "source_preserved",
            "source_inventory_stable",
            "receipt_hash_and_uid_membership_verified",
            "clinical_identity_sets_unchanged",
            "quarantine_states_unchanged",
        )
        if result.get("status") != "passed" or not all(
            result.get(key) is True for key in requirements
        ):
            raise RuntimeError("Synthetic archive copy has not passed")
    for suffix in ("a", "b"):
        pid = owned_pid(suffix)
        if pid:
            os.kill(pid, signal.SIGTERM)
            for _ in range(100):
                if owned_pid(suffix) is None:
                    break
                time.sleep(0.05)
            else:
                raise RuntimeError(
                    "Managed CARE process did not stop; no other process was signalled"
                )
        (RUNTIME / f"host-synthetic-{suffix}.pid").unlink(missing_ok=True)
    if previous != args.profile or args.revoke_viewers_reason:
        for suffix in ("a", "b"):
            env = dict(os.environ)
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
                    "CARE_IMAGING_TENANT": "synthetic-" + suffix,
                    "CARE_IMAGING_TENANT_ID": "synthetic-" + suffix,
                    "ADDITIONAL_PLUGS": json.dumps(
                        [
                            {
                                "name": "care_imaging",
                                "package_name": "care-imaging",
                                "version": "==0.1.0",
                            }
                        ]
                    ),
                }
            )
            subprocess.run(
                [
                    "bash",
                    str(ROOT / "scripts/host_manage.sh"),
                    "revoke_imaging_viewers",
                    "--reason",
                    args.revoke_viewers_reason
                    or "Verified synthetic-only maintained object-store cutover",
                ],
                cwd=ROOT,
                env=env,
                check=True,
            )
    # This marker is operator configuration, never a request-controlled selector.
    active.write_text(json.dumps({"profile": args.profile}) + "\n")
    active.chmod(0o600)
    for suffix in ("a", "b"):
        env = dict(os.environ)
        for name in (
            "DATABASE_URL",
            "REDIS_URL",
            "CELERY_BROKER_URL",
            "DJANGO_SECRET_KEY",
            "DJANGO_SETTINGS_MODULE",
        ):
            env.pop(name, None)
        env["CARE_IMAGING_TENANT"] = "synthetic-" + suffix
        env["CARE_IMAGING_ARCHIVE_PROFILE"] = args.profile
        subprocess.run(
            ["bash", str(ROOT / "scripts/host_start.sh")], cwd=ROOT, env=env, check=True
        )
    for suffix, port in (("a", 9000), ("b", 9002)):
        for _ in range(60):
            try:
                with urllib.request.urlopen(
                    f"http://127.0.0.1:{port}/ping/", timeout=2
                ) as response:
                    if response.status == 200:
                        break
            except OSError:
                pass
            time.sleep(0.5)
        else:
            raise RuntimeError(f"Synthetic CARE {suffix} did not become ready")
    subprocess.run(
        ["python", str(ROOT / "scripts/preview.py"), "reload"], cwd=ROOT, check=True
    )
    print(
        "Both managed synthetic CARE processes are healthy; fixture records and credentials are preserved"
    )


if __name__ == "__main__":
    main()
