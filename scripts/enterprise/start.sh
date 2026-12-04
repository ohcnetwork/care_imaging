#!/usr/bin/env bash
set -euo pipefail
printf "%s\n" "LAB ONLY: archived MinIO source compatibility profile; not a shipping provider."
cd "$(dirname "$0")/../.."
if [ ! -x .venv/bin/python ]; then
  uv venv .venv
fi
uv pip install --python .venv/bin/python --require-hashes -r requirements-proof.lock
.venv/bin/python scripts/enterprise/prepare.py
./scripts/enterprise/build-minio.sh
unset DOCKER_HOST DOCKER_CONTEXT DOCKER_TLS DOCKER_TLS_VERIFY DOCKER_CERT_PATH
docker --host=unix:///var/run/docker.sock compose -f deploy/compose/archive-enterprise.yaml up -d postgres minio
# This is idempotent and also repairs a first-boot init script interruption.
docker --host=unix:///var/run/docker.sock compose -f deploy/compose/archive-enterprise.yaml exec -T postgres sh -c 'until pg_isready -U imaging_admin -d postgres >/dev/null; do sleep 1; done'
docker --host=unix:///var/run/docker.sock compose -f deploy/compose/archive-enterprise.yaml exec -T --user postgres postgres psql -U imaging_admin -d postgres -v ON_ERROR_STOP=1 -f /docker-entrypoint-initdb.d/10-imaging.sql >/dev/null
.venv/bin/python scripts/enterprise/provision_minio.py
docker --host=unix:///var/run/docker.sock compose -f deploy/compose/archive-enterprise.yaml up -d archive-a archive-b
.venv/bin/python tests/archive_enterprise.py
.venv/bin/python tests/security/archive_isolation.py
