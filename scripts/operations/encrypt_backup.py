#!/usr/bin/env python3
"""Stream the operator snapshot into authenticated standard CMS encryption."""

import hashlib
import json
import secrets
import shutil
import subprocess
import tarfile
import time

from common import LAB, ENV, command, private_json


def encrypt():
    started = time.monotonic()
    source = LAB / "snapshot-plain"
    if not source.is_dir() or (LAB / "tenant-a-backup.cms").exists():
        raise RuntimeError(
            "Expected one fresh plaintext snapshot and no existing ciphertext"
        )
    password = LAB / "backup-passphrase"
    private_key = LAB / "backup-private.pem"
    certificate = LAB / "backup-cert.pem"
    if not private_key.exists():
        password.write_text(secrets.token_urlsafe(48))
        password.chmod(0o600)
        command(
            [
                "openssl",
                "req",
                "-new",
                "-x509",
                "-newkey",
                "rsa:3072",
                "-keyout",
                str(private_key),
                "-out",
                str(certificate),
                "-days",
                "30",
                "-subj",
                "/CN=CARE Imaging synthetic backup lab/",
                "-passout",
                "file:" + str(password),
            ],
            label="Generate encrypted lab backup recipient key",
        )
    private_key.chmod(0o600)
    ciphertext = LAB / "tenant-a-backup.cms"
    process = subprocess.Popen(
        [
            "openssl",
            "cms",
            "-encrypt",
            "-aes-256-gcm",
            "-binary",
            "-stream",
            "-outform",
            "DER",
            "-recip",
            str(certificate),
            "-out",
            str(ciphertext),
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        env=ENV,
    )
    with tarfile.open(fileobj=process.stdin, mode="w|") as archive:
        archive.add(source, arcname="snapshot")
    process.stdin.close()
    if process.wait() != 0:
        raise RuntimeError("CMS AES-256-GCM backup encryption failed")
    ciphertext.chmod(0o600)
    cipher_hash = hashlib.file_digest(ciphertext.open("rb"), "sha256").hexdigest()
    summary = json.loads((source / "clinical-evidence.json").read_text())
    private_json(
        LAB / "backup-manifest.json",
        {
            "format": "OpenSSL CMS AuthEnvelopedData DER streaming AES-256-GCM",
            "ciphertext_sha256": cipher_hash,
            "ciphertext_bytes": ciphertext.stat().st_size,
            "clinical_counts": {key: len(value) for key, value in summary.items()},
            "archive_instances": len(
                json.loads((source / "archive-a-hashes.json").read_text())
            ),
            "encryption_seconds": round(time.monotonic() - started, 3),
            "recipient_key_separate_from_ciphertext": True,
        },
    )
    # Confirm authenticated decryption and reject a modified ciphertext before
    # deleting the operator's private, temporary plaintext snapshot.
    restored = LAB / "decrypt-verification.tar"
    base = [
        "openssl",
        "cms",
        "-decrypt",
        "-binary",
        "-inform",
        "DER",
        "-recip",
        str(certificate),
        "-inkey",
        str(private_key),
        "-passin",
        "file:" + str(password),
    ]
    command(
        base + ["-in", str(ciphertext), "-out", str(restored)],
        label="Authenticate and decrypt CMS backup",
    )
    with tarfile.open(restored) as archive:
        member = archive.extractfile("snapshot/clinical-evidence.json")
        if member.read() != (source / "clinical-evidence.json").read_bytes():
            raise RuntimeError("Decrypted clinical evidence differs")
    restored.unlink()
    tampered = LAB / "tampered-backup.cms"
    shutil.copyfile(ciphertext, tampered)
    with tampered.open("r+b") as data:
        data.seek(tampered.stat().st_size // 2)
        original = data.read(1)
        data.seek(-1, 1)
        data.write(bytes([original[0] ^ 1]))
    result = subprocess.run(
        base + ["-in", str(tampered), "-out", str(restored)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    if result.returncode == 0:
        raise RuntimeError("Modified backup unexpectedly authenticated")
    tampered.unlink()
    restored.unlink(missing_ok=True)
    if source.parent != LAB or source.name != "snapshot-plain":
        raise RuntimeError("Refuse to remove an unexpected staging path")
    shutil.rmtree(source)
    manifest = json.loads((LAB / "backup-manifest.json").read_text())
    manifest.update(
        {
            "tampered_ciphertext_rejected": True,
            "temporary_plaintext_snapshot_removed": True,
        }
    )
    private_json(LAB / "backup-manifest.json", manifest)
    print(
        json.dumps(
            {
                "encrypted_backup": True,
                "tamper_rejected": True,
                "ciphertext_bytes": ciphertext.stat().st_size,
            }
        )
    )


if __name__ == "__main__":
    encrypt()
