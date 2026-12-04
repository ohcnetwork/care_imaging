#!/usr/bin/env python3
"""Prepare only a private synthetic Orthanc edge and exact upstream plugin."""

import argparse
import hashlib
import json
import secrets
import urllib.request
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("--lease-gateway", action="store_true")
options = parser.parse_args()
ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "artifacts/edge"
OUT.mkdir(parents=True, exist_ok=True, mode=0o700)
for name in ("protocols-care_commit.json", "storage-commitment.json"):
    target = OUT / name
    if not target.exists():
        target.touch(mode=0o600)
secret_path = OUT / "credentials.json"
if not secret_path.exists():
    secret_path.write_text(
        json.dumps(
            {"username": "synthetic-edge", "password": secrets.token_urlsafe(32)}
        )
        + "\n"
    )
    secret_path.chmod(0o600)
secret = json.loads(secret_path.read_text())
plugin = OUT / "libOrthancWorklists.so"
if not plugin.exists():
    urllib.request.urlretrieve(
        "https://orthanc.uclouvain.be/downloads/linux-standard-base/orthanc-worklists/1.0.0/libOrthancWorklists.so",
        plugin,
    )
with plugin.open("rb") as stream:
    assert (
        hashlib.file_digest(stream, "sha256").hexdigest()
        == "70369af1b16e4d385890ef18a5ae4e73b0c7525638ef672bafe40dfcf09da045"
    )
plugin.chmod(0o644)
config = {
    "Name": "Synthetic facility edge",
    "Plugins": ["/opt/edge/libOrthancWorklists.so"],
    "StorageDirectory": "/var/lib/orthanc/db",
    "IndexDirectory": "/var/lib/orthanc/db",
    "AuthenticationEnabled": True,
    "RegisteredUsers": {secret["username"]: secret["password"]},
    "RemoteAccessAllowed": True,
    "OrthancExplorerEnabled": False,
    "HttpDescribeErrors": False,
    "MaximumStorageSize": 1,
    "MaximumStorageMode": "Reject",
    "MaximumStorageCacheSize": 16,
    "OverwriteInstances": False,
    "DicomAet": "CARE_EDGE",
    "DicomPort": 4242,
    "DicomCheckCalledAet": True,
    "DicomCheckModalityHost": True,
    "DicomAlwaysAllowEcho": False,
    "DicomAlwaysAllowStore": False,
    "DicomAlwaysAllowFind": False,
    "DicomModalities": {
        "synthetic-host": {
            "AET": "CARE_SYNTH",
            "Host": "172.28.50.1",
            "Port": 11113,
            "AllowEcho": True,
            "AllowStore": True,
            "AllowFindWorklist": True,
            "AllowStorageCommitment": True,
        },
        "synthetic-simulator": {
            "AET": "CARE_COMMIT",
            "Host": "172.28.50.3",
            "Port": 11113,
            "AllowEcho": True,
            "AllowStore": True,
            "AllowFindWorklist": True,
            "AllowStorageCommitment": True,
        },
    },
    "Worklists": {
        "Enable": True,
        "SaveInOrthancDatabase": True,
        "FilterIssuerAet": True,
        "SetStudyInstanceUidIfMissing": True,
        "DeleteWorklistsOnStableStudy": False,
        "DeleteWorklistsDelay": 0,
    },
    "StorageCommitmentReportsSize": 20,
}
if options.lease_gateway:
    for modality in config["DicomModalities"].values():
        modality["AllowFindWorklist"] = False
    config["DicomModalities"]["lease-agent"] = {
        "AET": "CARE_AGENT",
        "Host": "172.28.50.1",
        "Port": 11115,
        "AllowEcho": False,
        "AllowStore": False,
        "AllowFindWorklist": True,
        "AllowStorageCommitment": False,
    }
    config["Worklists"]["FilterIssuerAet"] = False
p = OUT / "orthanc.json"
p.write_text(json.dumps(config, indent=2) + "\n")
p.chmod(0o600)
print(
    "Prepared private synthetic edge with upstream Worklists 1.0.0 and explicit AE/host checks"
)
