#!/usr/bin/env bash
set -euo pipefail
task_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source "$task_root/scripts/host_env.sh"
reference="$task_root/../host-references/care"
if [[ "$(realpath -m "$CARE_HOST_DIR")" == "$(realpath -m "$reference")" ]]; then
  echo "Use a separate integration worktree; the host reference is read-only." >&2
  exit 1
fi
if [[ ! -d "$CARE_HOST_DIR" ]]; then
  mkdir -p "$(dirname "$CARE_HOST_DIR")"
  git -C "$reference" worktree add --detach "$CARE_HOST_DIR" cdc603dd0fef1d3e8977fcad92c8e888fe20c1f0
fi
git -C "$CARE_HOST_DIR" merge-base --is-ancestor cdc603dd0fef1d3e8977fcad92c8e888fe20c1f0 HEAD
uv python install 3.13.18
if [[ ! -x "$CARE_HOST_DIR/.venv/bin/python" ]]; then
  uv venv --python 3.13.18 "$CARE_HOST_DIR/.venv"
fi
uv pip install --python "$CARE_HOST_DIR/.venv/bin/python" pipenv==2025.0.4
if ! command -v pg_config >/dev/null; then
  task_toolchain="$(python "$task_root/scripts/host_toolchain.py")"
  export PATH="$task_toolchain:$PATH"
fi
cd "$CARE_HOST_DIR"
VIRTUAL_ENV="$CARE_HOST_DIR/.venv" PIPENV_IGNORE_VIRTUALENVS=0 .venv/bin/pipenv sync --categories 'packages dev-packages'
"$CARE_HOST_DIR/.venv/bin/python" "$task_root/scripts/host_native_smoke.py"
env -u DOCKER_HOST -u DOCKER_CONTEXT -u DOCKER_TLS -u DOCKER_TLS_VERIFY -u DOCKER_CERT_PATH \
  docker --host=unix:///var/run/docker.sock compose -f "$task_root/deploy/compose/care-host.yaml" up -d --wait
env -u DOCKER_HOST -u DOCKER_CONTEXT -u DOCKER_TLS -u DOCKER_TLS_VERIFY -u DOCKER_CERT_PATH \
  docker --host=unix:///var/run/docker.sock exec -i care-imaging-host-db-1 \
  psql -U care_imaging -d postgres -v ON_ERROR_STOP=1 < "$task_root/deploy/compose/host-init.sql"
"$task_root/scripts/host_manage.sh" migrate --noinput
exec "$task_root/scripts/host_manage.sh" collectstatic --noinput
