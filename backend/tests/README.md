# Imaging security tests

Use a local CARE development environment with the imaging backend installed,
PostgreSQL and an isolated Redis test namespace. From this directory, set
`CARE_DIR` to the CARE checkout and run the following in its Python environment.

```sh
export PYTHONPATH="$PWD${PYTHONPATH:+:$PYTHONPATH}"
export ADDITIONAL_PLUGS='[{"name":"care_imaging","package_name":"care-imaging","version":"==0.1.0"}]'
export DJANGO_SETTINGS_MODULE=care_imaging.test_settings
export CARE_IMAGING_TEST_DB=test_care_imaging_security
cd "$CARE_DIR"
python manage.py test care_imaging.tests test_imaging_api test_metadata_links test_native_scope test_native_ingestion_scope --noinput
```

These tests generate CT files in memory and cover permissions, viewer session
revocation, metadata links, procedure associations and quarantine. They require
no archive or seeded demo data.

The package tests include `care_imaging.tests.test_imaging_ai`. They generate
CT, MR, DX and CR instances in memory, issue real CARE viewer grants and
intercept the archive and Medispeak network calls. They cover image bounds,
metadata removal, consent, permission changes, session revocation, pagination,
assignment and findings availability, frame order, box and text validation,
unchanged note content and sanitized failures. Multi-model cases cover
malformed or duplicate options, per-model batch sizes, revoked assignments,
changed defaults and responses from a different model. Local volume tests
use an in-process test callable and generated CT files. They cover single-series
eligibility, buffer lifetime, exact source matching, target and context
image validation, malformed results, late arrivals, revocation and separate
consent for note formatting. Segmentation tests check processor selection,
duplicate assignments, contour bounds, empty results and the rendered CT
outline and arrow returned by the report workflow. Nodule report tests cover
target-only impressions, missing masks, invalid text and failure without
remote fallback. Policy tests in `test_ai_policy` and `test_imaging_ai`
cover tenant binding, private files, inline JSON, per-modality defaults,
local operation without gateway credentials, disallowed submissions and
policy changes during a request.
No account token or model weights are required.

## Optional Orthanc tests

Use a dedicated local test archive. These tests write synthetic instances with
fresh identifiers and leave them in the archive. The Seaweed profile reads
`artifacts/seaweed/secrets.json` under the imaging repository. Its
`archives.a` entry supplies `url` (`http://127.0.0.1:8048`), `username` and
`password`. Keep the file private. Run in the same CARE shell.

```sh
CARE_IMAGING_TEST_ARCHIVE_PROFILE=seaweed python manage.py test \
  test_ingestion_integrity test_ingestion_concurrency test_ingestion_idempotency --noinput
CARE_IMAGING_TEST_DB=test_care_imaging_native_retry python manage.py test \
  test_native_retry_live --noinput
```

The retry test requires its own empty test database. It verifies that a failed
upload retains the original bytes and that repeating the same request creates
one receipt.
