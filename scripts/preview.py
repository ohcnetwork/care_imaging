#!/usr/bin/env python3
"""Run the synthetic CARE preview with a private authorized streaming location.

This is a user-owned local development ingress, not production provisioning.
Only the viewer port is previewed; the archive API remains loopback/private.
"""

import argparse
import base64
import hashlib
import json
import os
import re
import signal
import subprocess
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / "artifacts/preview"


def executable():
    path = ROOT / "artifacts/toolchain/nginx/root/usr/sbin/nginx"
    if path.exists():
        return path
    entry = json.loads((ROOT / "deploy/preview/toolchain.lock.json").read_text())[
        "nginx"
    ]
    target = ROOT / "artifacts/toolchain/nginx"
    target.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(entry["url"], timeout=60) as response:
        data = response.read(4 * 1024 * 1024)
    if hashlib.sha256(data).hexdigest() != entry["sha256"]:
        raise RuntimeError("Preview toolchain checksum mismatch")
    package = target / "nginx.deb"
    package.write_bytes(data)
    subprocess.run(["dpkg-deb", "-x", str(package), str(target / "root")], check=True)
    return path


def configuration():
    active = ROOT / "artifacts/runtime/active-storage.json"
    profile = (
        json.loads(active.read_text())["profile"] if active.exists() else "enterprise"
    )
    if profile not in {"enterprise", "seaweed"}:
        raise RuntimeError("Unknown fixed local storage deployment")
    provider_directory = "seaweed" if profile == "seaweed" else "enterprise"
    secrets = json.loads(
        (ROOT / f"artifacts/{provider_directory}/secrets.json").read_text()
    )
    archive = secrets["archives"]["a"]
    token = base64.b64encode(
        (archive["username"] + ":" + archive["password"]).encode()
    ).decode()
    archive_url = archive["url"].rstrip("/")
    ohif = Path(
        os.environ.get(
            "CARE_OHIF_DIST",
            str(ROOT.parent / "integration/ohif-upstream/platform/app/dist"),
        )
    )
    if not (ohif / "index.html").exists():
        raise RuntimeError("Build the configured upstream OHIF workstation first")
    core_dist = ROOT.parent / "integration/care_fe/build"
    core_route = (
        f'root "{core_dist}"; try_files $uri $uri/ /index.html;'
        if (core_dist / "index.html").exists()
        else "proxy_pass http://127.0.0.1:4000; proxy_http_version 1.1; proxy_set_header Host 127.0.0.1:4000; proxy_set_header Upgrade $http_upgrade; proxy_set_header Connection $connection_upgrade;"
    )
    template = r"""worker_processes 2;
pid "RUNTIME/nginx.pid";
error_log "RUNTIME/error.log" crit;
events { worker_connections 256; }
http {
  types {
    text/html html; text/css css; application/javascript js mjs;
    application/json json map webmanifest; application/wasm wasm;
    image/png png; image/jpeg jpg jpeg; image/svg+xml svg;
    image/x-icon ico; image/webp webp; font/woff woff;
    font/woff2 woff2; font/ttf ttf; application/octet-stream bin;
  }
  default_type application/octet-stream;
  access_log off;
  client_body_temp_path "RUNTIME/client-body";
  proxy_temp_path "RUNTIME/proxy-temp";
  fastcgi_temp_path "RUNTIME/fastcgi-temp";
  uwsgi_temp_path "RUNTIME/uwsgi-temp";
  scgi_temp_path "RUNTIME/scgi-temp";
  map $http_upgrade $connection_upgrade { default upgrade; '' close; }
  map $http_x_forwarded_proto $care_scheme { default $scheme; https https; }
  map $http_referer $care_viewer_session {
    default '';
    "~^https?://[^/]+/imaging-viewer/(?<session_match>[0-9a-f-]{36})/" $session_match;
  }
  map "$http_x_accel_redirect$http_x_archive_url$http_x_imaging_upstream$http_x_care_imaging_tenant" $forbidden_routing {
    default 1; '' 0;
  }
  server {
    listen 0.0.0.0:3000;
    server_name _;
    client_max_body_size 128m;
    add_header Cache-Control "private, no-store" always;
    add_header X-Content-Type-Options nosniff always;
    add_header Referrer-Policy same-origin always;
    add_header Cross-Origin-Opener-Policy same-origin always;
    add_header Cross-Origin-Embedder-Policy require-corp always;
    # Edge runtime credentials require a dedicated trusted ingress that binds
    # the peer identity. The browser preview must not hide a device peer behind
    # its own loopback address. Administrative enrollment remains a CARE API.
    location ^~ /api/care_imaging/edge/ { return 403; }
    location /api/ {
      if ($forbidden_routing) { return 403; }
      proxy_pass http://127.0.0.1:9000;
      proxy_set_header Host 127.0.0.1:9000;
      proxy_set_header X-Forwarded-Proto $care_scheme;
      proxy_set_header X-Accel-Redirect '';
      proxy_set_header X-Archive-URL '';
      proxy_set_header X-Imaging-Upstream '';
      proxy_set_header X-Care-Imaging-Tenant '';
      proxy_request_buffering off;
      proxy_buffering off;
      proxy_read_timeout 120s;
    }
    location /_care_imaging_archive/ {
      internal;
      # Orthanc implements these retrieval routes as GET. Nginx retains the
      # original client HEAD semantics and suppresses its response body.
      proxy_method GET;
      proxy_pass ARCHIVE/dicom-web/;
      proxy_set_header Host ARCHIVE_HOST;
      proxy_set_header Authorization "Basic TOKEN";
      proxy_set_header Cookie '';
      proxy_set_header X-Accel-Redirect '';
      proxy_set_header X-Archive-URL '';
      proxy_set_header X-Imaging-Upstream '';
      proxy_set_header X-Care-Imaging-Tenant '';
      proxy_ignore_headers X-Accel-Redirect;
      proxy_hide_header Set-Cookie;
      proxy_hide_header Cache-Control;
      proxy_hide_header Expires;
      proxy_hide_header Access-Control-Allow-Origin;
      proxy_hide_header Location;
      proxy_intercept_errors on;
      error_page 301 302 303 307 308 = @rejected_archive_redirect;
      proxy_buffering off;
      proxy_max_temp_file_size 0;
      proxy_read_timeout 120s;
    }
    location @rejected_archive_redirect { return 502; }
    location /plugs/care_imaging_fe/ {
      proxy_pass http://127.0.0.1:4173/;
      proxy_set_header Host 127.0.0.1:4173;
    }
    location = /imaging-viewer/app-config.js {
      if ($care_viewer_session = '') { return 403; }
      proxy_pass http://127.0.0.1:9000/api/care_imaging/viewer/$care_viewer_session/config.js;
      proxy_set_header Host 127.0.0.1:9000;
      proxy_set_header X-Forwarded-Proto $care_scheme;
    }
    location ~ "^/imaging-viewer/[0-9a-f-]{36}/viewer(?:/.*)?$" {
      add_header Cache-Control "private, no-store" always;
      add_header X-Content-Type-Options nosniff always;
      add_header Referrer-Policy same-origin always;
      add_header Cross-Origin-Opener-Policy same-origin always;
      add_header Cross-Origin-Embedder-Policy require-corp always;
      add_header Content-Security-Policy "default-src 'self' blob:; script-src 'self' 'wasm-unsafe-eval'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; connect-src 'self' blob:; worker-src 'self' blob:; font-src 'self' data:; object-src 'none'; base-uri 'self'; frame-ancestors 'self'" always;
      root "OHIF";
      try_files /index.html =503;
    }
    location /imaging-viewer/ {
      alias "OHIF/";
    }
    location / { CORE_ROUTE }
  }
}
"""
    from urllib.parse import urlsplit

    replacements = {
        "RUNTIME": str(RUNTIME),
        "ARCHIVE_HOST": urlsplit(archive_url).netloc,
        "ARCHIVE": archive_url,
        "TOKEN": token,
        "OHIF": str(ohif),
        "CORE_ROUTE": core_route,
    }
    pattern = "|".join(
        re.escape(key) for key in sorted(replacements, key=len, reverse=True)
    )
    template = re.sub(pattern, lambda match: replacements[match.group()], template)
    # The loopback-only second ingress exercises a real independent deployment.
    # Fixed endpoints and private credentials belong to each server; client
    # headers and query parameters cannot select an archive.
    archive_b = secrets["archives"]["b"]
    token_b = base64.b64encode(
        (archive_b["username"] + ":" + archive_b["password"]).encode()
    ).decode()
    url_b = archive_b["url"].rstrip("/")
    server_a = template[template.index("  server {") : template.rfind("}")].rstrip()
    server_b = server_a.replace("listen 0.0.0.0:3000;", "listen 127.0.0.1:3002;")
    server_b = server_b.replace("127.0.0.1:9000", "127.0.0.1:9002")
    server_b = server_b.replace(archive_url, url_b)
    server_b = server_b.replace(urlsplit(archive_url).netloc, urlsplit(url_b).netloc)
    server_b = server_b.replace(token, token_b)
    return template[: template.rfind("}")] + server_b + "\n}\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["start", "reload", "stop", "check"])
    args = parser.parse_args()
    RUNTIME.mkdir(mode=0o700, parents=True, exist_ok=True)
    for directory in (
        "client-body",
        "proxy-temp",
        "fastcgi-temp",
        "uwsgi-temp",
        "scgi-temp",
    ):
        (RUNTIME / directory).mkdir(mode=0o700, exist_ok=True)
    pidfile = RUNTIME / "nginx.pid"
    if args.action == "stop":
        if pidfile.exists():
            os.kill(int(pidfile.read_text()), signal.SIGQUIT)
        return
    binary = executable()
    config = RUNTIME / "nginx.conf"
    config.write_text(configuration())
    config.chmod(0o600)
    command = [str(binary), "-p", str(RUNTIME) + "/", "-c", str(config)]
    subprocess.run([*command, "-t"], check=True)
    if args.action == "check":
        return
    if args.action == "reload":
        subprocess.run([*command, "-s", "reload"], check=True)
    else:
        with (RUNTIME / "process.log").open("ab") as log:
            subprocess.Popen(
                [*command, "-g", "daemon off;"],
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
        time.sleep(0.2)
        if not pidfile.exists():
            raise RuntimeError(
                "Preview ingress did not start; inspect artifacts/preview/process.log"
            )
    print("CARE synthetic preview ingress ready on port 3000")


if __name__ == "__main__":
    main()
