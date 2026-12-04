#!/usr/bin/env python3
"""Install the exact official Helm test CLI in ignored user-owned artifacts."""

import hashlib
import io
import json
from pathlib import Path
import platform
import tarfile
import urllib.request


def install():
    root = Path(__file__).resolve().parents[2]
    lock = json.loads(Path(__file__).with_name("helm.lock.json").read_text())
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        raise RuntimeError(
            "This verified CLI archive is Linux amd64; supply HELM_BIN on other platforms"
        )
    with urllib.request.urlopen(lock["url"], timeout=60) as response:
        data = response.read()
    if hashlib.sha256(data).hexdigest() != lock["sha256"]:
        raise RuntimeError("Official Helm archive checksum mismatch")
    with tarfile.open(fileobj=io.BytesIO(data)) as archive:
        binary = archive.extractfile("linux-amd64/helm").read()
    output = root / "artifacts/tools/helm"
    output.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    output.write_bytes(binary)
    output.chmod(0o700)
    print(f"Installed verified Helm {lock['version']} at {output}")


if __name__ == "__main__":
    install()
