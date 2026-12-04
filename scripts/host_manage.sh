#!/usr/bin/env bash
set -euo pipefail
task_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source "$task_root/scripts/host_env.sh"
if [[ "${1:-}" == "test" ]]; then
  export DJANGO_SETTINGS_MODULE=config.settings.test
fi
cd "$CARE_HOST_DIR"
exec .venv/bin/python manage.py "$@"
