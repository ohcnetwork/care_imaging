#!/usr/bin/env python3
"""User-owned libpq headers for this Debian 13 x86_64 Cloud environment.

Used only when pg_config is absent. No system package files are changed.
On other hosts install libpq-dev through the normal package manager instead.
"""

import hashlib
from pathlib import Path
import platform
import subprocess
import urllib.request


def prepare():
    if platform.machine() != "x86_64":
        raise RuntimeError("Install matching libpq-dev; this helper is Debian13 x86_64 only")
    version = subprocess.check_output(
        ["dpkg-query", "-W", "-f=${Version}", "libpq5"], text=True
    )
    if version != "17.12-0+deb13u1":
        raise RuntimeError(f"Install headers matching system libpq {version}")
    root = Path(__file__).resolve().parents[2] / "integration/toolchain"
    root.mkdir(parents=True, exist_ok=True)
    url = (
        "https://deb.debian.org/debian/pool/main/p/postgresql-17/"
        "libpq-dev_17.12-0+deb13u1_amd64.deb"
    )
    with urllib.request.urlopen(url, timeout=60) as response:
        data = response.read()
    if hashlib.sha256(data).hexdigest() != (
        "1b85e44447cb99c8de59995be228d6f3763ca3200c1234caba72f1f74b86acf6"
    ):
        raise RuntimeError("libpq-dev archive checksum mismatch")
    package = root / "libpq-dev.deb"
    package.write_bytes(data)
    subprocess.run(["dpkg-deb", "-x", str(package), str(root)], check=True)
    pg_config = root / "usr/bin/pg_config"
    pg_config.write_text(
        pg_config.read_text()
        .replace("/usr/include/postgresql", str(root / "usr/include/postgresql"))
        .replace("/usr/lib/x86_64-linux-gnu", str(root / "usr/lib/x86_64-linux-gnu"))
    )
    library = root / "usr/lib/x86_64-linux-gnu/libpq.so.5.17"
    if not library.exists():
        library.symlink_to("/usr/lib/x86_64-linux-gnu/libpq.so.5.17")
    (root / "bin").mkdir(exist_ok=True)
    executable = root / "bin/pg_config"
    if not executable.exists():
        executable.symlink_to(pg_config)
    print(root / "bin")


if __name__ == "__main__":
    prepare()
