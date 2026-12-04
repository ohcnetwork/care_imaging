#!/usr/bin/env bash
# Source this only for the isolated synthetic local integration worktree.
export CARE_HOST_DIR="${CARE_HOST_DIR:-/workspace/integration/care}"
export CARE_IMAGING_TENANT="${CARE_IMAGING_TENANT:-synthetic-a}"
if [[ "$CARE_IMAGING_TENANT" == "synthetic-b" ]]; then
  export DATABASE_URL="${DATABASE_URL:-postgres://care_imaging_b_app:synthetic_b_only@127.0.0.1:55432/care_imaging_b}"
  export REDIS_URL="${REDIS_URL:-redis://127.0.0.1:56379/2}"
  export CELERY_BROKER_URL="${CELERY_BROKER_URL:-redis://127.0.0.1:56379/3}"
  export DJANGO_SECRET_KEY="${DJANGO_SECRET_KEY:-synthetic-local-only-tenant-b-distinct-key-2026}"
else
  export DATABASE_URL="${DATABASE_URL:-postgres://care_imaging_app:synthetic_a_only@127.0.0.1:55432/care_imaging}"
  export REDIS_URL="${REDIS_URL:-redis://127.0.0.1:56379/0}"
  export CELERY_BROKER_URL="${CELERY_BROKER_URL:-redis://127.0.0.1:56379/1}"
  export DJANGO_SECRET_KEY="${DJANGO_SECRET_KEY:-synthetic-local-only-tenant-a-distinct-key-2026}"
fi
export DJANGO_SETTINGS_MODULE="${DJANGO_SETTINGS_MODULE:-config.settings.local}"
export DJANGO_DEBUG=false
export AWS_EC2_METADATA_DISABLED=true
export DJANGO_ALLOWED_HOSTS='["localhost", "127.0.0.1", "testserver"]'
export BUCKET_REGION=us-east-1
export FILE_UPLOAD_BUCKET=synthetic-care-uploads
export FACILITY_S3_BUCKET=synthetic-care-facilities
export JWT_ACCESS_TOKEN_LIFETIME=60
task_imaging_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
if [[ "$CARE_IMAGING_TENANT" == "synthetic-b" ]]; then
  export CARE_IMAGING_PROTOCOLS_FILE="$task_imaging_root/artifacts/integration/protocols-b.json"
else
  export CARE_IMAGING_PROTOCOLS_FILE="$task_imaging_root/artifacts/integration/protocols-a.json"
fi
