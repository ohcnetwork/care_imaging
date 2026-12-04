#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
uv venv --allow-existing --python 3.13.18 edge/.venv
uv pip sync --python edge/.venv/bin/python --require-hashes edge/requirements.lock
if [ ! -f artifacts/synthetic/manifest.json ]; then
  edge/.venv/bin/python scripts/generate_synthetic.py artifacts/synthetic
fi
unset DOCKER_HOST DOCKER_CONTEXT DOCKER_TLS DOCKER_TLS_VERIFY DOCKER_CERT_PATH
edge/.venv/bin/python edge/deploy/prepare.py
docker --host=unix:///var/run/docker.sock compose -f edge/deploy/compose.yaml up -d orthanc
docker --host=unix:///var/run/docker.sock compose -f edge/deploy/compose.yaml restart orthanc
edge/.venv/bin/python edge/tests/protocols.py
docker --host=unix:///var/run/docker.sock compose -f edge/deploy/compose.yaml --profile proof run --rm simulator python edge/tests/protocols.py
docker --host=unix:///var/run/docker.sock compose -f edge/deploy/compose.yaml --profile proof run --rm simulator python edge/tests/storage_commitment.py
edge/.venv/bin/python edge/tests/mpps_protocol.py
edge/.venv/bin/python edge/tests/capacity.py
edge/.venv/bin/python edge/tests/test_state.py
edge/.venv/bin/python edge/deploy/prepare.py --lease-gateway
docker --host=unix:///var/run/docker.sock compose -f edge/deploy/compose.yaml restart orthanc
edge/.venv/bin/python edge/tests/mwl_lease.py

uv build edge --wheel --out-dir artifacts/edge/dist
uv pip install --python edge/.venv/bin/python --no-deps artifacts/edge/dist/care_imaging_edge-0.1.0-py3-none-any.whl
edge/.venv/bin/care-imaging-edge --help >/dev/null
