#!/usr/bin/env python3
"""Start an isolated synthetic CARE Django development process with PID tracking."""

import json
import os
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit


def start():
    root = Path(__file__).resolve().parents[1]
    host = Path(os.environ["CARE_HOST_DIR"])
    env = dict(os.environ)
    tenant = env.get("CARE_IMAGING_TENANT", "synthetic-a")
    if tenant not in {"synthetic-a", "synthetic-b"}:
        raise RuntimeError(
            "Choose the explicit synthetic-a or synthetic-b local deployment"
        )
    suffix = "b" if tenant == "synthetic-b" else "a"
    validation = subprocess.run(
        [
            sys.executable,
            str(root / "scripts/host_signing_keys.py"),
            "check-env",
            tenant,
        ],
        env=env,
        capture_output=True,
    )
    if validation.returncode:
        raise RuntimeError("Private tenant signing-key validation failed")
    expected_database = "/care_imaging_b" if suffix == "b" else "/care_imaging"
    database = urlsplit(env.get("DATABASE_URL", ""))
    expected_role = "care_imaging_b_app" if suffix == "b" else "care_imaging_app"
    if (
        database.scheme not in {"postgres", "postgresql"}
        or database.hostname != "127.0.0.1"
        or database.port != 55432
        or database.username != expected_role
        or database.path != expected_database
    ):
        raise RuntimeError(
            "Synthetic CARE runtime database does not match its deployment tenant"
        )
    for variable, index in (
        ("REDIS_URL", "2" if suffix == "b" else "0"),
        ("CELERY_BROKER_URL", "3" if suffix == "b" else "1"),
    ):
        endpoint = urlsplit(env.get(variable, ""))
        if (
            endpoint.scheme != "redis"
            or endpoint.hostname != "127.0.0.1"
            or endpoint.port != 56379
            or endpoint.path != "/" + index
        ):
            raise RuntimeError(
                "Synthetic CARE cache/broker does not match its deployment tenant"
            )
    port = int(env.get("CARE_HOST_PORT", "9002" if suffix == "b" else "9000"))
    env["CARE_IMAGING_TENANT_ID"] = tenant
    env["CARE_IMAGING_TENANT_NAME"] = f"Synthetic Imaging Tenant {suffix.upper()}"
    env["ADDITIONAL_PLUGS"] = json.dumps(
        [{"name": "care_imaging", "package_name": "care-imaging", "version": "==0.1.0"}]
    )
    profile = env.get("CARE_IMAGING_ARCHIVE_PROFILE", "m0")
    if profile in {"enterprise", "seaweed"}:
        provider_directory = "seaweed" if profile == "seaweed" else "enterprise"
        config = json.loads(
            (root / f"artifacts/{provider_directory}/secrets.json").read_text()
        )["archives"][suffix]
        archive_url = config["url"]
    elif profile == "m0" and suffix == "a":
        config = json.loads((root / "artifacts/runtime/credentials.json").read_text())
        archive_url = "http://127.0.0.1:8042"
    else:
        raise RuntimeError("Tenant B requires the separate enterprise archive profile")
    env.update(
        {
            "CARE_IMAGING_ARCHIVE_ID": f"orthanc-{suffix}",
            "CARE_IMAGING_ARCHIVE_URL": archive_url,
            "CARE_IMAGING_ARCHIVE_ALLOWLIST": archive_url,
            "CARE_IMAGING_ARCHIVE_USERNAME": config["username"],
            "CARE_IMAGING_ARCHIVE_PASSWORD": config["password"],
            "CARE_IMAGING_QUARANTINE_ROOT": str(
                root / "artifacts/runtime" / f"quarantine-{suffix}"
            ),
            "CARE_IMAGING_PROTOCOLS_FILE": str(
                root / "artifacts/integration" / f"protocols-{suffix}.json"
            ),
            # Trusted deployment configuration for the synthetic modality
            # worklist. This issuer is never accepted from a browser header.
            "CARE_IMAGING_PATIENT_ID_ISSUER": f"CARE-SYNTHETIC-{suffix.upper()}",
        }
    )
    runtime = root / "artifacts/runtime"
    runtime.mkdir(parents=True, exist_ok=True)
    (runtime / "care_integration_settings.py").write_text(
        "from config.settings.local import *  # noqa\n"
        "SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')\n"
        "ALLOWED_HOSTS = ['localhost', '127.0.0.1', 'testserver']\n"
    )
    env["DJANGO_SETTINGS_MODULE"] = "care_integration_settings"
    env["PYTHONPATH"] = str(runtime) + os.pathsep + env.get("PYTHONPATH", "")
    env["CARE_IMAGING_ACCEL_PREFIX"] = "/_care_imaging_archive/"
    env["CARE_IMAGING_OHIF_SOURCE_NAMESPACE"] = (
        "@care-imaging/ohif-extension.dataSourcesModule.scopedDicomweb"
    )
    env["CARE_IMAGING_VIEWER_BOOTSTRAP_CONFIG"] = "true"
    quarantine = Path(env["CARE_IMAGING_QUARANTINE_ROOT"])
    quarantine.mkdir(mode=0o700, parents=True, exist_ok=True)
    pidfile = runtime / f"host-{tenant}.pid"
    if pidfile.exists():
        pid = int(pidfile.read_text())
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            pass
        else:
            process_state = Path(f"/proc/{pid}/stat")
            if (
                not process_state.exists()
                or process_state.read_text().split()[2] != "Z"
            ):
                raise RuntimeError(f"Recorded CARE process {pid} is still running")
    with (runtime / f"host-{tenant}.log").open("ab") as log:
        process = subprocess.Popen(
            [
                str(host / ".venv/bin/python"),
                "manage.py",
                "runserver",
                f"127.0.0.1:{port}",
                "--noreload",
            ],
            cwd=host,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    pidfile.write_text(str(process.pid) + "\n")
    print(
        f"Started local synthetic CARE {tenant} on 127.0.0.1:{port} (pid {process.pid})"
    )


if __name__ == "__main__":
    try:
        start()
    except (RuntimeError, KeyError, FileNotFoundError) as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(1)
