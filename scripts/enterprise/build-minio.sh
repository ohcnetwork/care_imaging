#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
mkdir -p artifacts/enterprise/bin artifacts/enterprise/image/empty
# Official MinIO stopped publishing community container binaries; build exact upstream modules.
python3 - <<'PY'
import hashlib
from pathlib import Path
import tarfile
import urllib.request
root = Path('artifacts/enterprise')
archive = root / 'go1.24.8.linux-amd64.tar.gz'
expected = '6842c516ca66c89d648a7f1dbe28e28c47b61b59f8f06633eb2ceb1188e9251d'
if not archive.exists():
    urllib.request.urlretrieve('https://go.dev/dl/go1.24.8.linux-amd64.tar.gz', archive)
with archive.open('rb') as stream:
    assert hashlib.file_digest(stream, 'sha256').hexdigest() == expected
if not (root / 'go/bin/go').exists():
    with tarfile.open(archive) as package:
        package.extractall(root, filter='data')
print('Verified upstream Go1.24.8 toolchain')
PY
export GOTOOLCHAIN=local CGO_ENABLED=0
export GOBIN="$PWD/artifacts/enterprise/bin"
if [ ! -x artifacts/enterprise/bin/minio ]; then
  artifacts/enterprise/go/bin/go install -trimpath -ldflags='-s -w' github.com/minio/minio@v0.0.0-20251015172955-9e49d5e7a648
fi
if [ ! -x artifacts/enterprise/bin/mc ]; then
  artifacts/enterprise/go/bin/go install -trimpath -ldflags='-s -w' github.com/minio/mc@v0.0.0-20250813083541-7394ce0dd2a8
fi
cp artifacts/enterprise/bin/minio artifacts/enterprise/image/minio
chmod 755 artifacts/enterprise/image/minio
unset DOCKER_HOST DOCKER_CONTEXT DOCKER_TLS DOCKER_TLS_VERIFY DOCKER_CERT_PATH
docker --host=unix:///var/run/docker.sock build -f deploy/compose/enterprise/minio.Dockerfile -t care-imaging-minio:2025-10-15-source artifacts/enterprise/image
python3 - <<'PY'
from pathlib import Path
import hashlib, json, subprocess
root = Path('artifacts/enterprise')
report = {'minio_source_commit': '9e49d5e7a648f00e26f2246f4dc28e6b07f8c84a', 'mc_source_commit': '7394ce0dd2a80935aded936b09fa12cbb3cb8096', 'go': '1.24.8', 'binaries': {}}
expected = {'minio': ('github.com/minio/minio', 'v0.0.0-20251015172955-9e49d5e7a648'), 'mc': ('github.com/minio/mc', 'v0.0.0-20250813083541-7394ce0dd2a8')}
for name in ('minio', 'mc'):
    metadata = subprocess.check_output([str(root/'go/bin/go'), 'version', '-m', str(root/'bin'/name)], text=True)
    path, version = expected[name]
    assert any(line.strip().split()[:3] == ['mod', path, version] for line in metadata.splitlines()), 'Unexpected cached upstream binary source'
    with (root / 'bin' / name).open('rb') as stream:
        report['binaries'][name] = {'sha256': hashlib.file_digest(stream, 'sha256').hexdigest(), 'go_module_metadata': subprocess.check_output([str(root/'go/bin/go'), 'version', '-m', str(root/'bin'/name)], text=True)}
(root / 'source-build.json').write_text(json.dumps(report, indent=2) + '\n')
print('Recorded source and binary provenance (no credentials)')
PY
