#!/usr/bin/env python3
"""Safe local synthetic integration setup/up/status; never a production deployer."""

import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[1]
INTEGRATION = ROOT.parent / "integration"
RUNTIME = ROOT / "artifacts/integration-runtime"
HOST = INTEGRATION / "care"
PYTHON = HOST / ".venv/bin/python"
DOCKER = ["docker", "--host=unix:///var/run/docker.sock"]
PLUGIN = '[{"name":"care_imaging","package_name":"care-imaging","version":"==0.1.0"}]'
DATABASES = {
    "a": "postgres://care_imaging_app:synthetic_a_only@127.0.0.1:55432/care_imaging",
    "b": "postgres://care_imaging_b_app:synthetic_b_only@127.0.0.1:55432/care_imaging_b",
}


def guard_environment():
    """Reject inherited production/unknown routing before any mutation."""
    if os.environ.get("DJANGO_SECRET_KEY"):
        validation = subprocess.run(
            [
                sys.executable,
                str(ROOT / "scripts/host_signing_keys.py"),
                "check-env",
                os.environ.get("CARE_IMAGING_TENANT", "synthetic-a"),
            ],
            capture_output=True,
        )
        if validation.returncode:
            raise RuntimeError(
                "Inherited signing key does not match the private tenant key"
            )
    if value := os.environ.get("DATABASE_URL"):
        parsed = urllib.parse.urlsplit(value)
        expected = {
            (urllib.parse.urlsplit(url).username, urllib.parse.urlsplit(url).path)
            for url in DATABASES.values()
        }
        if (
            parsed.hostname not in {"127.0.0.1", "localhost"}
            or parsed.port != 55432
            or (parsed.username, parsed.path) not in expected
        ):
            raise RuntimeError(
                "Refusing unknown DATABASE_URL; unset it for the isolated synthetic profile"
            )
    for key in ["REDIS_URL", "CELERY_BROKER_URL"]:
        if value := os.environ.get(key):
            parsed = urllib.parse.urlsplit(value)
            if (
                parsed.hostname not in {"127.0.0.1", "localhost"}
                or parsed.port != 56379
            ):
                raise RuntimeError(
                    f"Refusing unknown {key}; only the isolated local Redis profile is allowed"
                )
    if (
        os.environ.get("CARE_HOST_DIR")
        and Path(os.environ["CARE_HOST_DIR"]).resolve() != HOST.resolve()
    ):
        raise RuntimeError("Only the isolated integration/care worktree is allowed")


def base_environment():
    env = dict(os.environ)
    for key in list(env):
        if key.startswith("CARE_IMAGING_"):
            env.pop(key)
    for key in [
        "DOCKER_HOST",
        "DOCKER_CONTEXT",
        "DOCKER_TLS",
        "DOCKER_TLS_VERIFY",
        "DOCKER_CERT_PATH",
        "DATABASE_URL",
        "REDIS_URL",
        "CELERY_BROKER_URL",
        "DJANGO_SECRET_KEY",
        "DJANGO_SETTINGS_MODULE",
        "ADDITIONAL_PLUGS",
        "CARE_IMAGING_TENANT",
        "CARE_IMAGING_TENANT_ID",
        "SENTRY_DSN",
        "SENTRY_AUTH_TOKEN",
        "REACT_SENTRY_DSN",
        "REACT_SENTRY_ENVIRONMENT",
        "CARE_OHIF_DIST",
        "OHIF_SOURCE",
        "OHIF_DIST",
    ]:
        env.pop(key, None)
    env["CARE_HOST_DIR"] = str(HOST)
    env["AWS_EC2_METADATA_DISABLED"] = "true"
    return env


def provider(historical=False, required=True):
    if historical:
        return {
            "provider": "historical-minio-lab",
            "runtime_profile": "enterprise",
            "start_script": "scripts/enterprise/start.sh",
            "validation": "historical-local-only",
            "secrets_path": "artifacts/enterprise/secrets.json",
            "fixture_dirs": {
                "a": "artifacts/enterprise/synthetic-a",
                "b": "artifacts/enterprise/synthetic-b",
            },
        }
    path = ROOT / "scripts/storage/profile.json"
    if path.exists():
        data = json.loads(path.read_text())
        if (
            data.get("provider") == "seaweedfs"
            and data.get("validation") == "validated-local"
        ):
            if not (ROOT / data["start_script"]).is_file():
                raise RuntimeError(
                    "Validated maintained provider start script is missing"
                )
            return {**data, "runtime_profile": "seaweed"}
    if required:
        raise RuntimeError(
            "Maintained Seaweed profile has not passed local validation; default setup is blocked. Historical MinIO requires explicit --historical-minio-lab and remains a lab fixture."
        )
    return None


def host_process(tenant):
    path = ROOT / f"artifacts/runtime/host-synthetic-{tenant}.pid"
    if not path.exists():
        return {"running": False}
    try:
        pid = int(path.read_text())
        argv = Path(f"/proc/{pid}/cmdline").read_bytes()
        if str(PYTHON).encode() not in argv or b"runserver" not in argv:
            return {"running": False, "pid_record_invalid": True}
        # Read only the selected non-secret routing field of our tracked process.
        fields = Path(f"/proc/{pid}/environ").read_bytes().split(b"\0")
        url = next(
            (
                item.split(b"=", 1)[1].decode()
                for item in fields
                if item.startswith(b"CARE_IMAGING_ARCHIVE_URL=")
            ),
            "",
        )
        return {"running": True, "pid": pid, "archive_url": url}
    except (OSError, ValueError):
        return {"running": False}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def http_status(url, auth=None):
    request = urllib.request.Request(url)
    if auth:
        request.add_header(
            "Authorization",
            "Basic "
            + base64.b64encode(
                (auth["username"] + ":" + auth["password"]).encode()
            ).decode(),
        )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    try:
        with opener.open(request, timeout=3) as response:
            return response.status
    except urllib.error.HTTPError as error:
        return error.code
    except (OSError, urllib.error.URLError):
        return None


def active_profile(processes):
    urls = {tenant: processes[tenant].get("archive_url") for tenant in ["a", "b"]}
    if not any(urls.values()):
        path = ROOT / "artifacts/runtime/active-storage.json"
        if path.exists():
            value = json.loads(path.read_text()).get("profile")
            return {"seaweed": "seaweedfs", "enterprise": "historical-minio-lab"}.get(
                value, value
            )
        return None
    for name, path in [
        ("historical-minio-lab", "artifacts/enterprise/secrets.json"),
        ("seaweedfs", "artifacts/seaweed/secrets.json"),
    ]:
        file = ROOT / path
        if file.exists():
            archives = json.loads(file.read_text())["archives"]
            if all(
                not urls[tenant] or urls[tenant] == archives[tenant]["url"]
                for tenant in ["a", "b"]
            ):
                return name
    return "unknown-or-mixed"


def status():
    processes = {tenant: host_process(tenant) for tenant in ["a", "b"]}
    components = {
        "care_a": http_status("http://127.0.0.1:9000/ping/") == 200,
        "care_b": http_status("http://127.0.0.1:9002/ping/") == 200,
        "frontend_remote": http_status("http://127.0.0.1:4173/assets/remoteEntry.js")
        == 200,
        "preview_a": http_status("http://127.0.0.1:3000/") == 200,
        "preview_b": http_status("http://127.0.0.1:3002/") == 200,
        "preview_api_a": http_status("http://127.0.0.1:3000/api/care_imaging/config/")
        in {401, 403},
        "preview_api_b": http_status("http://127.0.0.1:3002/api/care_imaging/config/")
        in {401, 403},
    }
    active = active_profile(processes)
    path = {
        "historical-minio-lab": "artifacts/enterprise/secrets.json",
        "seaweedfs": "artifacts/seaweed/secrets.json",
    }.get(active)
    if path:
        config = json.loads((ROOT / path).read_text())
        for tenant in ["a", "b"]:
            archive = config["archives"][tenant]
            parsed = urllib.parse.urlsplit(archive["url"])
            if parsed.hostname not in {"127.0.0.1", "localhost"} or parsed.port not in {
                8043,
                8044,
                8048,
                8049,
            }:
                raise RuntimeError(
                    "Archive health destination is not a known loopback synthetic endpoint"
                )
            components["archive_" + tenant] = (
                http_status(archive["url"] + "/system", archive) == 200
            )
    return {
        "mode": "status",
        "active_runtime_profile": active,
        "maintained_default_validated": provider(required=False) is not None,
        "components": components,
        "all_healthy": all(components.values()) and bool(path),
        "host_pids": {t: p.get("pid") for t, p in processes.items()},
        "seed_manifests_present": {
            t: (ROOT / f"artifacts/integration/seed-{t}.json").exists()
            for t in ["a", "b"]
        },
        "fresh_setup_completed_by_orchestrator": (
            RUNTIME / "setup-state.json"
        ).exists(),
    }


def run(args, label, cwd=ROOT, env=None):
    RUNTIME.mkdir(mode=0o700, parents=True, exist_ok=True)
    RUNTIME.chmod(0o700)
    log = RUNTIME / (label + ".log")
    with log.open("ab") as output:
        result = subprocess.run(
            args,
            cwd=cwd,
            env=env or base_environment(),
            stdin=subprocess.DEVNULL,
            stdout=output,
            stderr=subprocess.STDOUT,
        )
    log.chmod(0o600)
    if result.returncode:
        raise RuntimeError(
            f"Stage {label} failed; inspect its private log under artifacts/integration-runtime"
        )


def tenant_environment(tenant, selected):
    config = json.loads((ROOT / selected["secrets_path"]).read_text())["archives"][
        tenant
    ]
    env = base_environment()
    env.update(
        {
            "CARE_IMAGING_TENANT": "synthetic-" + tenant,
            "CARE_IMAGING_TENANT_ID": "synthetic-" + tenant,
            "CARE_IMAGING_ARCHIVE_PROFILE": selected["runtime_profile"],
            "CARE_IMAGING_ARCHIVE_ID": "orthanc-" + tenant,
            "CARE_IMAGING_ARCHIVE_URL": config["url"],
            "CARE_IMAGING_ARCHIVE_ALLOWLIST": config["url"],
            "CARE_IMAGING_ARCHIVE_USERNAME": config["username"],
            "CARE_IMAGING_ARCHIVE_PASSWORD": config["password"],
            "CARE_IMAGING_QUARANTINE_ROOT": str(
                ROOT / f"artifacts/runtime/quarantine-{tenant}"
            ),
            "CARE_IMAGING_PROTOCOLS_FILE": str(
                ROOT / f"artifacts/integration/protocols-{tenant}.json"
            ),
            "DATABASE_URL": DATABASES[tenant],
            "ADDITIONAL_PLUGS": PLUGIN,
            "DJANGO_SETTINGS_MODULE": "config.settings.local",
        }
    )
    return env


def port_free(port):
    try:
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", port))
        return True
    except OSError:
        return False


def wait_for(url, expected=200):
    for _ in range(60):
        if http_status(url) == expected:
            return
        time.sleep(0.5)
    raise RuntimeError(
        "A started local service did not become ready; inspect private runtime logs"
    )


def up(selected):
    initial = status()
    if initial["active_runtime_profile"] not in {None, selected["provider"]}:
        raise RuntimeError(
            "Active CARE provider differs from the requested profile; an explicit reviewed synthetic cutover is required"
        )
    actions = []
    config_path = ROOT / selected["secrets_path"]
    if not config_path.exists():
        raise RuntimeError("Archive configuration is not prepared; run setup first")
    config = json.loads(config_path.read_text())
    # up never rebuilds/restarts an archive; provider startup is a setup stage.
    for tenant in ["a", "b"]:
        archive = config["archives"][tenant]
        if http_status(archive["url"] + "/system", archive) != 200:
            raise RuntimeError(
                "Selected archive profile is not healthy; run its reviewed startup script before up"
            )
    for tenant, port in [("a", 9000), ("b", 9002)]:
        if http_status(f"http://127.0.0.1:{port}/ping/") == 200:
            if not host_process(tenant).get("running"):
                raise RuntimeError(
                    "A healthy CARE port is not the tracked isolated process; refusing adoption"
                )
            continue
        if not port_free(port):
            raise RuntimeError(
                "CARE port is occupied by an unknown/unhealthy process; nothing was stopped"
            )
        if not PYTHON.exists():
            raise RuntimeError("Host dependencies are missing; run setup first")
        run(
            ["bash", str(ROOT / "scripts/host_start.sh")],
            "start-care-" + tenant,
            env=tenant_environment(tenant, selected),
        )
        wait_for(f"http://127.0.0.1:{port}/ping/")
        actions.append("started-care-" + tenant)
    if http_status("http://127.0.0.1:4173/assets/remoteEntry.js") != 200:
        if (
            not port_free(4173)
            or not (ROOT / "frontend/dist/assets/remoteEntry.js").exists()
        ):
            raise RuntimeError(
                "Remote build missing or port occupied; run setup without stopping unknown services"
            )
        RUNTIME.mkdir(mode=0o700, parents=True, exist_ok=True)
        with (RUNTIME / "frontend-remote.log").open("ab") as log:
            process = subprocess.Popen(
                ["npm", "run", "preview"],
                cwd=ROOT / "frontend",
                env=base_environment(),
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
        (RUNTIME / "frontend-remote.pid").write_text(str(process.pid) + "\n")
        wait_for("http://127.0.0.1:4173/assets/remoteEntry.js")
        actions.append("started-frontend-remote")
    if not (
        initial["components"]["preview_a"]
        and initial["components"]["preview_b"]
        and initial["components"]["preview_api_a"]
        and initial["components"]["preview_api_b"]
    ):
        if not port_free(3000) or not port_free(3002):
            raise RuntimeError(
                "Preview ports are occupied by an unknown/unhealthy process; nothing was stopped"
            )
        active = ROOT / "artifacts/runtime/active-storage.json"
        active.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        active.write_text(json.dumps({"profile": selected["runtime_profile"]}) + "\n")
        active.chmod(0o600)
        run(
            [sys.executable, str(ROOT / "scripts/preview.py"), "start"], "start-preview"
        )
        wait_for("http://127.0.0.1:3000/")
        wait_for("http://127.0.0.1:3002/")
        actions.append("started-preview")
    result = status()
    if not result["all_healthy"]:
        raise RuntimeError("Prepared integration is not fully healthy; inspect status")
    return {
        **result,
        "mode": "up",
        "actions": actions,
        "fresh_bootstrap_validation": False,
        "note": "Prepared runtime startup/health only; setup/build/clinical acceptance are separate evidence",
    }


def fingerprint():
    digest = hashlib.sha256()
    files = []
    for folder in [
        "backend/src",
        "frontend/src",
        "viewer/upstream-build/extension",
        "viewer/upstream-build/mode",
        "host-changes",
    ]:
        files += [
            path
            for path in (ROOT / folder).rglob("*")
            if path.is_file()
            and "__pycache__" not in path.parts
            and "node_modules" not in path.parts
        ]
    for name in [
        "hosts.lock.json",
        "requirements-proof.lock",
        "backend/pyproject.toml",
        "backend/LICENSE",
        "frontend/package-lock.json",
        "viewer/upstream-build/pnpm-lock.yaml",
        "contracts/openapi.yaml",
    ]:
        if (ROOT / name).exists():
            files.append(ROOT / name)
    for path in sorted(set(files)):
        digest.update(str(path.relative_to(ROOT)).encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()


def setup(selected):
    state = RUNTIME / "setup-state.json"
    current = fingerprint()
    if state.exists():
        previous = json.loads(state.read_text())
        if (
            previous.get("fingerprint") == current
            and previous.get("provider") == selected["provider"]
        ):
            return {**up(selected), "mode": "setup", "reused_complete_setup": True}
    if any(host_process(tenant).get("running") for tenant in ["a", "b"]):
        raise RuntimeError(
            "Setup builds/installs dependencies; coordinate a stable window and stop owned web processes before a changed build. Use up/status for non-mutating replay."
        )
    if any(
        (ROOT / f"artifacts/integration/seed-{tenant}.json").exists()
        for tenant in ["a", "b"]
    ):
        active = active_profile({t: host_process(t) for t in ["a", "b"]})
        if active != selected["provider"]:
            raise RuntimeError(
                "Existing seed manifests have a different or unproven storage binding; no automatic data/provider cutover is allowed"
            )
    version = subprocess.check_output(["node", "--version"], text=True).strip()
    if not version.startswith("v24."):
        raise RuntimeError("The inspected frontend hosts require Node 24")
    run(
        [
            sys.executable,
            "scripts/fetch_hosts.py",
            str(ROOT.parent / "host-references"),
        ],
        "fetch-pinned-hosts",
    )
    run(
        [sys.executable, "scripts/apply_host_patches.py"], "apply-reviewed-host-patches"
    )
    if not (ROOT / ".venv/bin/python").exists():
        run(["uv", "venv", str(ROOT / ".venv")], "create-proof-environment")
    run(
        [
            "uv",
            "pip",
            "install",
            "--python",
            str(ROOT / ".venv/bin/python"),
            "--require-hashes",
            "-r",
            "requirements-proof.lock",
        ],
        "install-proof-lock",
    )
    run(["bash", "scripts/host_bootstrap.sh"], "bootstrap-isolated-care")
    packages = ROOT / "artifacts/packages"
    packages.mkdir(mode=0o700, parents=True, exist_ok=True)
    run(
        [
            "uv",
            "build",
            "--wheel",
            "--python",
            str(PYTHON),
            "--out-dir",
            str(packages),
            "backend",
        ],
        "build-backend-wheel",
    )
    wheels = sorted(
        packages.glob("care_imaging-*.whl"), key=lambda path: path.stat().st_mtime
    )
    if not wheels:
        raise RuntimeError("Backend wheel was not produced")
    with zipfile.ZipFile(wheels[-1]) as archive:
        if not any(name.endswith("/licenses/LICENSE") for name in archive.namelist()):
            raise RuntimeError("Backend wheel is missing its license notice")
    run(
        ["uv", "pip", "install", "--python", str(PYTHON), str(wheels[-1])],
        "install-backend-wheel",
    )
    run(
        ["bash", str(ROOT / selected["start_script"])], "start-selected-archive-profile"
    )
    for tenant in ["a", "b"]:
        env = tenant_environment(tenant, selected)
        run(
            ["bash", "scripts/host_manage.sh", "migrate", "--noinput"],
            "migrate-plugin-" + tenant,
            env=env,
        )
        run(
            ["bash", "scripts/host_manage.sh", "sync_permissions_roles"],
            "register-plugin-permissions-" + tenant,
            env=env,
        )
        run(
            ["bash", "scripts/host_manage.sh", "sync_valueset"],
            "register-host-valuesets-" + tenant,
            env=env,
        )
        manifest = ROOT / f"artifacts/integration/seed-{tenant}.json"
        if not manifest.exists():
            # Fail rather than modify a populated deployment whose manifest was lost.
            query = "from care.emr.models import Patient; from care.users.models import User; assert not Patient.objects.exists() and not User.objects.exists(), 'Refusing seed in a populated deployment without its manifest'"
            run(
                ["bash", "scripts/host_manage.sh", "shell", "--command", query],
                "check-empty-synthetic-db-" + tenant,
                env=env,
            )
            env["CARE_IMAGING_ALLOW_SYNTHETIC_SEED"] = "true"
            run(
                [
                    "bash",
                    "scripts/host_manage.sh",
                    "seed_imaging_synthetic",
                    "--fixture-dir",
                    str(ROOT / selected["fixture_dirs"][tenant]),
                    "--output",
                    str(manifest),
                    "--backend-url",
                    "http://127.0.0.1:" + ("9000" if tenant == "a" else "9002"),
                ],
                "seed-new-synthetic-tenant-" + tenant,
                env=env,
            )
    frontend_env = base_environment()
    frontend_env.update(
        {
            "REACT_CARE_API_URL": "",
            "REACT_ENABLED_APPS": "care/care_imaging_fe@/plugs/care_imaging_fe/assets/remoteEntry.js",
            "REACT_SENTRY_DSN": "",
            "REACT_SENTRY_ENVIRONMENT": "",
            "REACT_ALLOWED_LOCALES": "en",
        }
    )
    for directory, stage in [
        (ROOT / "frontend", "remote"),
        (ROOT / "frontend/tools/schema", "schema-tools"),
        (INTEGRATION / "care_fe", "host-fe"),
    ]:
        run(["npm", "ci"], "npm-ci-" + stage, cwd=directory, env=frontend_env)
    run(
        ["npm", "run", "generate:api"],
        "generate-typed-api",
        cwd=ROOT / "frontend",
        env=frontend_env,
    )
    run(
        ["npm", "run", "build"],
        "build-frontend-remote",
        cwd=ROOT / "frontend",
        env=frontend_env,
    )
    run(
        ["npm", "run", "build"],
        "build-care-frontend",
        cwd=INTEGRATION / "care_fe",
        env=frontend_env,
    )
    viewer_env = base_environment()
    viewer_env["OHIF_SOURCE"] = str(INTEGRATION / "ohif-upstream")
    run(
        ["bash", "viewer/upstream-build/build.sh"],
        "build-reviewed-no-ai-viewer",
        env=viewer_env,
    )
    result = up(selected)
    state.write_text(
        json.dumps(
            {
                "fingerprint": fingerprint(),
                "provider": selected["provider"],
                "fresh_setup_completed": True,
            },
            indent=2,
        )
        + "\n"
    )
    state.chmod(0o600)
    return {**result, "mode": "setup", "fresh_setup_completed": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["setup", "up", "status"])
    parser.add_argument(
        "--historical-minio-lab",
        action="store_true",
        help="Explicitly use the archived MinIO laboratory fixture; never a shipping default",
    )
    args = parser.parse_args()
    guard_environment()
    if args.mode == "status":
        result = status()
    else:
        selected = provider(args.historical_minio_lab)
        result = setup(selected) if args.mode == "setup" else up(selected)
    RUNTIME.mkdir(mode=0o700, parents=True, exist_ok=True)
    evidence = RUNTIME / (args.mode + "-result.json")
    evidence.write_text(json.dumps(result, indent=2) + "\n")
    evidence.chmod(0o600)
    print(json.dumps(result, indent=2))
    return 0 if result["all_healthy"] else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (RuntimeError, OSError, ValueError) as error:
        print(f"Integration stopped safely: {error}", file=sys.stderr)
        sys.exit(1)
