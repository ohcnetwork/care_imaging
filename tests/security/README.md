# Independent security checks

Use only the isolated, generated-data integration profile. These checks do not
target an existing CARE deployment, patient database or existing imaging plugin.
Runtime credentials stay in ignored files and are omitted from JSON evidence.

`test_imaging_api.py` uses CARE's `CareAPITestBase`, real PostgreSQL, real core
permission roles and the implemented plugin endpoints. It checks permitted
order reads as a positive control, report-read permission separation, forbidden
mutations, deployment row scope, viewer cookie ownership/expiry/revocation,
logout/password/permission changes, clinical finalization before QC, and
cross-facility ingestion rejection before archive I/O. Its unreachable archive
endpoint is intentional for denial-only tests. It does not prove deployment
isolation by changing Django settings inside one process.

`test_metadata_links.py` supplies malicious DICOM JSON URI values to the actual
rewrite function. The live tests below separately exercise real Orthanc metadata
and streaming. Known Retrieve URL (`00081190`) references must become authorized
session-relative routes; unsupported URI values must be rejected or removed.

`test_ingestion_integrity.py`, `test_ingestion_concurrency.py` and
`test_ingestion_idempotency.py` additionally use the actual tenant archive. They
exercise retained input, exact-byte replay, conflicting SOP content, late images,
issuer review, a cancellation committed during blocked upload spooling, concurrent
idempotency-key reuse and context conflicts. Stale-record recovery is tested; this
is not a worker-SIGKILL or power-loss test. All archive writes use fresh synthetic
UIDs and the private test spool. The callback test checks that no callback route
exists; it does not claim authenticated callback processing.

Run the DB tests with a separate test database while the core regression suite
uses its own database:

```bash
set -a
source scripts/host_env.sh
source artifacts/enterprise/care-a.env
set +a
export ADDITIONAL_PLUGS='[{"name":"care_imaging","package_name":"care-imaging","version":"==0.1.0"}]'
export DJANGO_SETTINGS_MODULE=care_imaging.test_settings
export CARE_IMAGING_TEST_DB=test_care_imaging_security
export CARE_IMAGING_TEST_ARCHIVE_PROFILE=seaweed
cd /workspace/integration/care
.venv/bin/python manage.py test /workspace/care_imaging/tests/security --keepdb --noinput --verbosity 2
```

The integration checkout is task-local. On another machine, substitute its
actual checkout path. Do not point `DATABASE_URL` at a clinical database.

Run the real network checks from the imaging repository:

```bash
.venv/bin/python tests/security/archive_isolation.py --profile-dir artifacts/seaweed
.venv/bin/python tests/security/preview_boundary.py
.venv/bin/python tests/security/preview_boundary.py --base-url http://127.0.0.1:3002 --seed artifacts/integration/seed-b.json --output artifacts/security-preview-b.json
.venv/bin/python tests/security/care_tenant_isolation.py
```

`archive_isolation.py` is read-only. It verifies both tenant archives contain the
same synthetic patient/accession/Study/Series/SOP identifiers but serve their own
distinct byte hashes, and rejects anonymous and other-archive credentials. It
requires the populated provider fixture; `--profile-dir` selects the trusted local
fixture/secret directory without accepting an arbitrary upstream URL.

`preview_boundary.py` logs into actual CARE and creates/revokes its own scoped
viewer session. It verifies metadata, multipart frames and rewritten bulk data
through the real ingress; broad QIDO, foreign study/series/SOP, forged internal
headers, anonymous retrieval and direct internal streaming access are denied.
It also verifies unsupported DICOM JSON original-export Retrieve URLs are omitted,
bare original-DICOM export is denied, HEAD performs authorization without a body,
and device-runtime routes are private to their separate local ingress.

`care_tenant_isolation.py` uses two actual CARE processes and independent
clinical databases/archives through ingresses A:3000 and B:3002. The seeds share
user UUID, patient UUID, accession and DICOM identifiers. Ten concurrent journeys
check clinical scope and actual frame SHA256 against each archive's distinct
synthetic pixel fixture. Ordinary viewer sessions are denied original-DICOM export. A token signed by one deployment must fail at the other even
though the user UUID is identical; foreign scoped cookies and resource references
must also fail. This validates the separate deployment profile, not shared-runtime
database switching or reused tenant-aware Celery workers.

`live_staff_policy.py` requires the runtime setup's dedicated private
`staff-a.json` fixture and the completed ordered-journey subject. It creates one
fresh real clinical order as the physician, records arrival as the default Staff
role, then verifies Staff cannot update the core clinical order, create a report
or verify an otherwise eligible finalized-report workflow. It does not modify the
baseline physician's roles.

Scripts write scope-labelled results to ignored `artifacts/`. Failed checks
remain failures until rerun after the relevant correction. None of these tests
is clinical validation, a load benchmark, proof of certification or approval for
production use. The processes run under the task workspace's shared operating
system account; these tests do not establish hard process, filesystem or service
identity isolation after a runtime compromise. Other threat-model cases remain
independent acceptance gates.

The browser journeys run from the repository with the same generated seed:

```bash
.venv/bin/python tests/e2e/integrated_workflow.py --seed artifacts/integration/seed-a.json --inject-link-failure --output artifacts/integrated-e2e-recovery
.venv/bin/python tests/e2e/unordered_import.py
.venv/bin/python tests/security/live_staff_policy.py
```

The ordered journey creates a fresh clinical order, imports fresh DICOM UIDs,
reviews identity and acquisition, checks the actual OHIF canvas and scoped frame
paths, approves QC, finalizes a core report and creates a preserved amendment.
The optional transport fault aborts one real provenance-link request and verifies
that retry reuses the existing report. The unordered journey searches and
verifies an existing authorized patient and asserts no new clinical or imaging
order is manufactured. Neither journey fabricates API responses; both fail any
external browser request or uncaught browser error.

`viewer_cache_policy.py` is a separate read-only browser check with service
workers **allowed**, using the host's normal registration behavior. It observes
CacheStorage after an actual CARE-launched render and asserts that no imaging
runtime API/session URLs or DICOM multipart data were cached. Its observed
registration/cache counts do not claim that CARE has no service worker.

```bash
.venv/bin/python tests/e2e/viewer_cache_policy.py
```
