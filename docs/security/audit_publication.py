#!/usr/bin/env python3
"""Read-only reachable-history and publishable-worktree audit.

Generated secret values are compared in memory and are never printed, hashed or
written to the report. Findings contain only source locations and rule names.
The caller must review deliberate public development fixtures separately. This
complements an independent scanner; it does not certify absence of all secrets
or identify arbitrary clinical prose reliably.
"""

import argparse
import base64
from collections import Counter
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import quote, unquote, urlsplit


PATTERNS = {
    "private-key": re.compile(
        rb"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----"
    ),
    "github-token": re.compile(
        rb"(?:gh[pousr]_[A-Za-z0-9_]{20,}|github_pat_[A-Za-z0-9_]{50,})"
    ),
    "aws-access-key": re.compile(rb"(?:AKIA|ASIA)[A-Z0-9]{16}"),
    "jwt": re.compile(
        rb"eyJ[A-Za-z0-9_-]{12,}\.eyJ[A-Za-z0-9_-]{12,}\.[A-Za-z0-9_-]{16,}"
    ),
}
SECRET_KEY = re.compile(
    r"password|passphrase|secret|token|credential|private.?key|signing.?key|access.?key",
    re.I,
)
REFERENCE_KEY = re.compile(
    r"(?:_hash|_sha256|_checksum|_path|_file|_ref|_id|_url)$", re.I
)
ARTIFACT_PATH = re.compile(
    r"(?:^|/)(?:artifacts|node_modules|\.venv|dist|__pycache__|\.env)(?:/|$)|\.(?:dcm|dicom|pem|p12|pfx|sqlite3?|db|dump|bak|tgz|tar|gz|zip|whl|png|jpg|jpeg|mp4|pyc)$",
    re.I,
)
PRIVATE_CLOUD_SUFFIXES = (
    ".usercontent.goog",
    ".oaiusercontent.com",
    ".cloudusercontent.com",
    ".modal.run",
    ".proxy.run",
    ".appsandbox.dev",
)


def git(repo, *args, input_bytes=None):
    return subprocess.check_output(["git", "-C", str(repo), *args], input=input_bytes)


def catalog_generated_secrets(root):
    values = {}
    files_examined = 0

    def add(value, source, key):
        if not isinstance(value, str) or len(value) < 8:
            return
        encoded = value.encode()
        variants = {
            "raw": encoded,
            "urlencoded": quote(value, safe="").encode(),
            "base64": base64.b64encode(encoded),
            "base64url": base64.urlsafe_b64encode(encoded).rstrip(b"="),
            "hex": encoded.hex().encode(),
        }
        for encoding, candidate in variants.items():
            values.setdefault(candidate, set()).add((source, key + ":" + encoding))

    def visit(value, source, key=""):
        if isinstance(value, dict):
            # Native reverse-proxy configurations may contain Basic credentials
            # encoded rather than the original archive password.
            if isinstance(value.get("username"), str) and isinstance(
                value.get("password"), str
            ):
                basic = base64.b64encode(
                    (value["username"] + ":" + value["password"]).encode()
                )
                values.setdefault(basic, set()).add((source, key + ":basic-auth"))
            for name, item in value.items():
                path = key + "." + name if key else name
                if SECRET_KEY.search(name) and not REFERENCE_KEY.search(name):
                    add(item, source, path)
                if isinstance(item, str) and (
                    name.upper().endswith("_URL") or name.endswith("url")
                ):
                    try:
                        password = urlsplit(item).password
                        if password:
                            add(unquote(password), source, path + ":url-password")
                    except ValueError:
                        pass
                visit(item, source, path)
        elif isinstance(value, list):
            for index, item in enumerate(value):
                visit(item, source, f"{key}[{index}]")

    for current, dirs, files in os.walk(root):
        dirs[:] = [
            name
            for name in dirs
            if name
            not in {
                "publication-audit",
                "node_modules",
                ".git",
                ".venv",
                "site-packages",
                "dist",
                "fresh-host-references",
                "frontend",
                "supply-chain",
                "patch-reproduction",
            }
        ]
        for name in files:
            path = Path(current) / name
            if path.is_symlink() or path.stat().st_size > 4 * 1024 * 1024:
                continue
            # Read generated private configuration/key files, not copied host
            # source, dependency manifests, locale keys or browser build output.
            if not (
                path.suffix.lower() in {".json", ".env", ".pem", ".key"}
                or re.search(
                    r"password|passphrase|secret|credential|signing|^seed-|^staff-|archive.*\.json$|^s3\.json$|^config\.json$",
                    name,
                    re.I,
                )
            ):
                continue
            files_examined += 1
            source = str(path.relative_to(root.parent))
            raw = path.read_bytes()
            try:
                text = raw.decode()
            except UnicodeDecodeError:
                continue
            try:
                visit(json.loads(text), source)
            except (ValueError, TypeError):
                pass
            for line in text.splitlines():
                match = re.match(r"(?:export\s+)?([A-Z][A-Z0-9_]*)=(.*)", line)
                if match:
                    key, value = match.groups()
                    value = value.strip().strip("\"'")
                    if SECRET_KEY.search(key) and not REFERENCE_KEY.search(key):
                        add(value, source, key)
                    if key.endswith("_URL"):
                        try:
                            password = urlsplit(value).password
                            if password:
                                add(unquote(password), source, key + ":url-password")
                        except ValueError:
                            pass
            for match in PATTERNS["jwt"].finditer(raw):
                add(match[0].decode(), source, "captured-jwt")
            if PATTERNS["private-key"].search(raw):
                # Match full PEM plus long encoded body lines without recording
                # either key contents or a secret-value fingerprint.
                values.setdefault(raw.strip(), set()).add((source, "private-key-pem"))
                for line in raw.splitlines():
                    if len(line) >= 32 and re.fullmatch(rb"[A-Za-z0-9+/=]+", line):
                        values.setdefault(line, set()).add(
                            (source, "private-key-fragment")
                        )
            if re.search(r"pass(?:word|phrase)", name, re.I):
                add(text.strip(), source, "private-password-file")
            if (
                path.suffix.lower() in {".key", ".secret"}
                or path.parent.name == "signing"
            ):
                add(text.strip(), source, "private-signing-key-file")
    return values, files_examined


def inspect_content(raw, location, secrets):
    findings = []
    for secret, sources in secrets.items():
        if re.search(
            rb"(?<![A-Za-z0-9_-])" + re.escape(secret) + rb"(?![A-Za-z0-9_-])", raw
        ):
            findings.append(
                {
                    "rule": "exact-generated-secret",
                    **location,
                    "catalog_sources": [
                        {"file": file, "field": key} for file, key in sorted(sources)
                    ],
                }
            )
    for rule, pattern in PATTERNS.items():
        for match in pattern.finditer(raw):
            findings.append(
                {
                    "rule": rule,
                    **location,
                    "line": raw.count(b"\n", 0, match.start()) + 1,
                }
            )
    for match in re.finditer(rb"https?://[^\s\"'<>\\)]+", raw):
        try:
            host = urlsplit(match[0].decode()).hostname or ""
            if host.endswith(PRIVATE_CLOUD_SUFFIXES):
                findings.append(
                    {
                        "rule": "private-cloud-url",
                        **location,
                        "line": raw.count(b"\n", 0, match.start()) + 1,
                    }
                )
        except (UnicodeDecodeError, ValueError):
            pass
    return findings


def binary_kind(raw):
    if len(raw) > 132 and raw[128:132] == b"DICM":
        return "DICOM"
    if b"\0" in raw:
        return "binary-NUL"
    try:
        raw.decode()
    except UnicodeDecodeError:
        return "non-UTF8"
    return None


def run(args):
    repo = args.repo.resolve()
    secrets, files_examined = catalog_generated_secrets(args.secret_root.resolve())
    rows = git(repo, "rev-list", "--objects", "--all").decode().splitlines()
    names = {
        row.split(" ", 1)[0]: row.split(" ", 1)[1] if " " in row else "" for row in rows
    }
    headers = (
        git(
            repo,
            "cat-file",
            "--batch-check=%(objectname) %(objecttype) %(objectsize)",
            input_bytes=("\n".join(names) + "\n").encode(),
        )
        .decode()
        .splitlines()
    )
    blobs = [
        (oid, int(size))
        for oid, kind, size in (header.split() for header in headers)
        if kind == "blob"
    ]
    history_findings, history_binaries = [], []
    metadata_findings = []
    for oid, size in blobs:
        raw = git(repo, "cat-file", "blob", oid)
        assert len(raw) == size
        location = {"blob": oid, "representative_path": names[oid]}
        history_findings.extend(inspect_content(raw, location, secrets))
        kind = binary_kind(raw)
        if kind:
            history_binaries.append({**location, "kind": kind, "bytes": size})
    for header in headers:
        oid, kind, _ = header.split()
        if kind in {"commit", "tag"}:
            metadata_findings.extend(
                inspect_content(
                    git(repo, "cat-file", kind, oid),
                    {"object": oid, "object_kind": kind},
                    secrets,
                )
            )
    historical_names = sorted(
        set(git(repo, "log", "--all", "--format=", "--name-only").decode().splitlines())
        - {""}
    )
    files = sorted(
        set(
            path.decode()
            for path in git(
                repo, "ls-files", "--cached", "--others", "--exclude-standard", "-z"
            ).split(b"\0")
            if path
        )
    )
    worktree_findings, worktree_binaries, symlinks = [], [], []
    for name in files:
        path = repo / name
        if path.is_symlink():
            symlinks.append(name)
            continue
        if not path.is_file():
            continue
        raw = path.read_bytes()
        worktree_findings.extend(inspect_content(raw, {"path": name}, secrets))
        kind = binary_kind(raw)
        if kind:
            worktree_binaries.append({"path": name, "kind": kind, "bytes": len(raw)})
    report = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "head": git(repo, "rev-parse", "HEAD").decode().strip(),
        "refs": git(repo, "for-each-ref", "--format=%(refname) %(objectname)")
        .decode()
        .splitlines(),
        "reachable_commits": int(git(repo, "rev-list", "--all", "--count")),
        "reachable_objects": len(names),
        "reachable_blobs": len(blobs),
        "reachable_blob_bytes": sum(size for _, size in blobs),
        "history_pattern_findings": history_findings,
        "history_commit_and_tag_findings": metadata_findings,
        "history_binary_blobs": history_binaries,
        "historical_artifact_like_paths": [
            name for name in historical_names if ARTIFACT_PATH.search(name)
        ],
        "worktree_files": len(files),
        "worktree_pattern_findings": worktree_findings,
        "worktree_binary_files": worktree_binaries,
        "worktree_symlinks_not_followed": symlinks,
        "worktree_artifact_like_paths": [
            name for name in files if ARTIFACT_PATH.search(name)
        ],
        "generated_secret_source_files_examined": files_examined,
        "unique_in_memory_secret_values_and_encodings": len(secrets),
        "finding_rule_counts": dict(
            Counter(
                item["rule"]
                for item in history_findings + metadata_findings + worktree_findings
            )
        ),
        "secret_values_or_secret_value_hashes_recorded": False,
        "limits": [
            "Only Git-reachable objects are publishable-history scope; unreachable/reflog-only objects are excluded.",
            "Exact matching covers generated values found in the selected ignored secret root, not unknown credentials from outside that root.",
            "Source/text provenance review is needed for clinical-data claims; arbitrary clinical prose cannot be excluded reliably by these patterns.",
        ],
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w") as stream:
        json.dump(report, stream, indent=2)
        stream.write("\n")
    os.chmod(args.output, 0o600)
    print(
        json.dumps(
            {
                key: report[key]
                for key in [
                    "head",
                    "reachable_commits",
                    "reachable_objects",
                    "reachable_blobs",
                    "reachable_blob_bytes",
                    "worktree_files",
                    "generated_secret_source_files_examined",
                    "unique_in_memory_secret_values_and_encodings",
                    "finding_rule_counts",
                ]
            },
            indent=2,
        )
    )
    print(
        json.dumps(
            {
                "history_binary_blobs": len(history_binaries),
                "worktree_binary_files": len(worktree_binaries),
                "artifact_like_history_paths": report["historical_artifact_like_paths"],
            },
            indent=2,
        )
    )


def main():
    repo = Path(__file__).resolve().parents[2]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=repo)
    parser.add_argument("--secret-root", type=Path, default=repo / "artifacts")
    parser.add_argument(
        "--output",
        type=Path,
        default=repo / "artifacts/publication-audit/custom-report.json",
    )
    run(parser.parse_args())


if __name__ == "__main__":
    main()
