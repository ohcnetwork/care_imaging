#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
if [ ! -x artifacts/seaweed/venv/bin/python ]; then
  uv venv artifacts/seaweed/venv
fi
uv pip sync --python artifacts/seaweed/venv/bin/python --require-hashes requirements-storage.lock
artifacts/seaweed/venv/bin/python scripts/storage/prepare.py
unset DOCKER_HOST DOCKER_CONTEXT DOCKER_TLS DOCKER_TLS_VERIFY DOCKER_CERT_PATH
docker --host=unix:///var/run/docker.sock compose --env-file artifacts/seaweed/runtime-image.env -f deploy/compose/archive-seaweed.yaml up -d postgres seaweed
docker --host=unix:///var/run/docker.sock compose --env-file artifacts/seaweed/runtime-image.env -f deploy/compose/archive-seaweed.yaml exec -T postgres sh -c 'until pg_isready -U imaging_admin -d postgres >/dev/null; do sleep 1; done'
docker --host=unix:///var/run/docker.sock compose --env-file artifacts/seaweed/runtime-image.env -f deploy/compose/archive-seaweed.yaml exec -T --user postgres postgres psql -U imaging_admin -d postgres -v ON_ERROR_STOP=1 -f /docker-entrypoint-initdb.d/10-imaging.sql >/dev/null
artifacts/seaweed/venv/bin/python scripts/storage/provision.py
docker --host=unix:///var/run/docker.sock compose --env-file artifacts/seaweed/runtime-image.env -f deploy/compose/archive-seaweed.yaml up -d archive-a archive-b
if [ "${1:-}" = "--verify" ]; then
  artifacts/seaweed/venv/bin/python tests/archive_seaweed.py
fi
