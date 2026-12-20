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
