#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
uv venv --allow-existing .venv
uv pip sync --python .venv/bin/python --require-hashes requirements-proof.lock
.venv/bin/python scripts/proof_prepare.py
# Use the managed local daemon, independent of an inherited remote Docker context.
unset DOCKER_HOST DOCKER_CONTEXT DOCKER_TLS DOCKER_TLS_VERIFY DOCKER_CERT_PATH
docker --host=unix:///var/run/docker.sock compose -f deploy/compose/synthetic.yaml up -d
.venv/bin/python scripts/proof_archive.py
.venv/bin/python tests/e2e/proof_viewer.py
