#!/usr/bin/env python3
"""Private, persistent signing keys for the two isolated synthetic deployments."""

import argparse
import hmac
import os
from pathlib import Path
import re
import secrets
import stat
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
TENANTS = {"synthetic-a", "synthetic-b"}


def key_path(tenant, root=ROOT):
    if tenant not in TENANTS:
        raise RuntimeError("Unknown synthetic signing-key tenant")
    for relative in ("artifacts", "artifacts/runtime", "artifacts/runtime/signing"):
        if (root / relative).is_symlink():
            raise RuntimeError("Signing-key paths cannot contain symlinks")
    return root / "artifacts/runtime/signing" / (tenant + ".key")


def checked_directory(path):
    info = path.lstat()
    if (
        not stat.S_ISDIR(info.st_mode)
        or info.st_uid != os.geteuid()
        or stat.S_IMODE(info.st_mode) != 0o700
    ):
        raise RuntimeError("Signing-key directory must be owned and mode 0700")


def read_key(tenant, root=ROOT):
    path = key_path(tenant, root)
    checked_directory(path.parent)
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        info = os.fstat(descriptor)
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.geteuid()
            or stat.S_IMODE(info.st_mode) != 0o600
        ):
            raise RuntimeError("Signing key must be an owned regular mode 0600 file")
        value = os.read(descriptor, 256).decode("ascii")
    finally:
        os.close(descriptor)
    if not re.fullmatch(r"[A-Za-z0-9_-]{86}\n", value):
        raise RuntimeError("Signing-key file has an invalid format")
    return value.rstrip("\n")


def provision(tenant, root=ROOT):
    path = key_path(tenant, root)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    checked_directory(path.parent)
    if not path.exists() and not path.is_symlink():
        descriptor, temporary = tempfile.mkstemp(dir=path.parent)
        try:
            with os.fdopen(descriptor, "w") as stream:
                stream.write(secrets.token_urlsafe(64) + "\n")
                stream.flush()
                os.fsync(stream.fileno())
            try:
                os.link(temporary, path, follow_symlinks=False)
                directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
                try:
                    os.fsync(directory)
                finally:
                    os.close(directory)
            except FileExistsError:
                pass
        finally:
            os.unlink(temporary)
    read_key(tenant, root)
    return path


def validate_environment(tenant, root=ROOT):
    actual = os.environ.get("DJANGO_SECRET_KEY", "")
    if not actual or not hmac.compare_digest(actual, read_key(tenant, root)):
        raise RuntimeError(
            "Inherited signing key does not match the private tenant key"
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("provision", "check-env"))
    parser.add_argument("tenant", choices=sorted(TENANTS))
    args = parser.parse_args()
    try:
        if args.action == "provision":
            print(provision(args.tenant))  # File path only; key bytes never printed.
        else:
            validate_environment(args.tenant)
    except (OSError, RuntimeError, UnicodeError):
        print("Private tenant signing-key validation failed", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
