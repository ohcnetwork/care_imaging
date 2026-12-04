#!/usr/bin/env python3
"""Create local-only disposable proof credentials and configs (never committed)."""

import base64
import json
import secrets
from pathlib import Path

from generate_synthetic import generate

ROOT = Path(__file__).resolve().parents[1]
fixture_manifest = generate(ROOT / "artifacts/synthetic")
study_uid = fixture_manifest["study_uid"]
runtime = ROOT / "artifacts/runtime"
runtime.mkdir(parents=True, exist_ok=True)
runtime.chmod(0o700)
(ROOT / "viewer/app-config.js").chmod(0o644)
credentials_path = runtime / "credentials.json"
if credentials_path.exists():
    credentials = json.loads(credentials_path.read_text())
else:
    credentials = {"username": "m0-synthetic", "password": secrets.token_urlsafe(32)}
    credentials_path.write_text(json.dumps(credentials))
    credentials_path.chmod(0o600)
auth = base64.b64encode(
    f"{credentials['username']}:{credentials['password']}".encode()
).decode()
config = {
    "Name": "CARE Imaging M0 synthetic proof",
    "Plugins": ["/usr/local/share/orthanc/plugins/libOrthancDicomWeb.so"],
    "StorageDirectory": "/var/lib/orthanc/db",
    "IndexDirectory": "/var/lib/orthanc/db",
    "AuthenticationEnabled": True,
    "RegisteredUsers": {credentials["username"]: credentials["password"]},
    "RemoteAccessAllowed": True,
    "DicomServerEnabled": False,
    "OrthancExplorerEnabled": False,
    "HttpDescribeErrors": False,
    "OverwriteInstances": False,
    "DicomWeb": {
        "Enable": True,
        "Root": "/dicom-web/",
        "EnableWado": False,
        "Host": "127.0.0.1:3000",
        "Ssl": False,
    },
}
config_path = runtime / "orthanc.json"
config_path.write_text(json.dumps(config, indent=2) + "\n")
config_path.chmod(0o600)
# This fixed study allowlist is a synthetic demonstration, NOT a viewer-session authorizer.
nginx = r"""map $args $synthetic_qido_allowed {
  default 0;
  ~^00100020=CARE-IMAGING-SYNTHETIC-001&limit=101&offset=0&fuzzymatching=false&includefield=00081030%2C00080060$ 1;
  ~^(?:limit=[0-9]+&)?(?:offset=[0-9]+&)?(?:fuzzymatching=false&)?(?:includefield=[A-Fa-f0-9%,]+&)?StudyInstanceUID=STUDY$ 1;
}
server {
  listen 80;
  server_name _;
  root /usr/share/nginx/html;
  access_log off;
  client_max_body_size 1m;
  add_header Cache-Control "no-store" always;
  add_header Cross-Origin-Opener-Policy "same-origin" always;
  add_header Cross-Origin-Embedder-Policy "require-corp" always;
  add_header X-Content-Type-Options "nosniff" always;
  add_header Content-Security-Policy "default-src 'self' blob:; script-src 'self' 'unsafe-eval' 'sha256-RUJKPsAHcLA3YS8dWuPEiqEPTlkfTEHKow0zXWj7MBE=' 'sha256-YGQALmFLH0ots68+CN8MF4DamHt77VywRO0d1cRTm3Y='; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; connect-src 'self' blob:; worker-src 'self' blob:; font-src 'self' data:; object-src 'none'; frame-ancestors 'none'" always;
  location = /dicom-web/studies {
    if ($synthetic_qido_allowed = 0) { return 403; }
    limit_except GET { deny all; }
    # All supported QIDO shapes execute this single fixed study filter.
    set $args "StudyInstanceUID=FIXED_UID";
    proxy_pass http://archive:8042;
    proxy_set_header Authorization "Basic AUTH";
    proxy_set_header Host 127.0.0.1:3000;
    proxy_buffering off;
    proxy_hide_header Access-Control-Allow-Origin;
  }
  location ~ ^/dicom-web/studies/STUDY(?:/|$) {
    limit_except GET { deny all; }
    proxy_pass http://archive:8042;
    proxy_set_header Authorization "Basic AUTH";
    proxy_set_header Host 127.0.0.1:3000;
    proxy_buffering off;
    proxy_hide_header Access-Control-Allow-Origin;
  }
  location /dicom-web { return 403; }
  location /wado { return 403; }
  location /system { return 403; }
  location /plugins { return 403; }
  location /instances { return 403; }
  location /app-config.js { try_files $uri =404; }
  location / { try_files $uri $uri/ /index.html; }
}
"""
nginx_path = runtime / "nginx.conf"
nginx_path.write_text(
    nginx.replace("FIXED_UID", study_uid)
    .replace("STUDY", study_uid.replace(".", r"\."))
    .replace("AUTH", auth)
)
nginx_path.chmod(0o600)
print(
    "Prepared deterministic synthetic CT and loopback-only configuration; credentials omitted"
)
