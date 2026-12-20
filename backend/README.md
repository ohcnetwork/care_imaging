# CARE imaging backend

Installable Python package `care-imaging`, Django app `care_imaging`. This is the
new imaging implementation; it does not import or install the excluded radiology
repositories. Original package code is MIT. Orthanc and OHIF distributions retain
their separate upstream licenses.

The validated backend profile is Linux; its private spool uses POSIX locking.
The local integration uses the pinned CARE source and separately recorded generic
core patches under `host-changes/`. App startup requires the generic
`DiagnosticReportValidationRegistry`; final-report immutability/amendments and the
successful JWT logout signal are supplied by those core changes. This is not a
claim of compatibility with an unpatched released CARE version.

## Native CARE flow (default)

CARE owns the worklist (`ServiceRequest`), requested procedure
(`ActivityDefinition`), performed documentation (`Procedure`) and reporting
(`DiagnosticReport`). Imaging stores only technical DICOM identifiers, study
associations, receipts and scoped viewer grants. It creates no parallel
ImagingOrder or ProcedureStep in the default flow.

The narrow native endpoints are described in
[contracts/native-workflow.md](../contracts/native-workflow.md). The middleware
pulls eligible requests from explicitly enrolled CARE locations and uploads
originals automatically. Trusted issuer, patient and accession must match the
explicit authorized request. A verified receipt makes the currently received
images retrievable; it does not establish acquisition completeness or complete
a clinical Procedure. Conflicts stay quarantined.

Staff use CARE's own Procedure form and report editor. Associating a Procedure
requires the same patient/encounter/facility and CARE clinical write permission.
Final report provenance freezes the current receipt and Procedure snapshot;
late images do not rewrite a final report. The original custom workflow remains
compatible for existing records, with new automatic fulfillment creation only
when `CARE_IMAGING_LEGACY_WORKFLOW_ENABLED=true` is explicitly configured.

Imaging modality is configured by trusted ActivityDefinition UUID, never inferred
from a clinical title or accepted from an API caller. Set `CARE_IMAGING_PROTOCOLS`
in server settings, or `CARE_IMAGING_PROTOCOLS_FILE` to a private regular file
with mode `0600`, containing:

```json
{"tenant_id":"deployment-tenant","protocols":{"00000000-0000-4000-8000-000000000001":{"modality":"CT"}}}
```

Supported protocol codes are CT, MR, DX (For Presentation) and CR. The
[input profiles](src/care_imaging/profiles.py) define the accepted pixel
formats. Native ingestion and edge worklists require an explicit mapping.
Invalid files or a different tenant binding fail closed. Native
worklists read current eligibility and priority directly from ServiceRequest.
`reconcile_imaging_orders` is a historical operational-cache command and is not
needed for native polling.

The ordinary viewer session authorizes scoped metadata, frames, bulk pixels and
rendered images. Original instance, series and study WADO export is denied and
audited. RetrieveURL attributes are omitted from browser metadata. No separate
export grant or export workflow is implemented.

On the existing explicitly enabled synthetic deployment only,
`configure_imaging_synthetic --staff-output /private/staff-a.json` creates the
six known catalogue mappings, updates only plugin modality/priority caches and
adds a separate Staff test account. It does not rerun the clinical seed or reset
existing reports, images, orders or physician credentials.

In a separately configured synthetic host environment:

```sh
uv pip install --python /path/to/care/.venv/bin/python -e backend
export ADDITIONAL_PLUGS='[{"name":"care_imaging","package_name":"care-imaging","version":"==0.1.0"}]'
python manage.py migrate care_imaging
python manage.py sync_permissions_roles
```

The host plugin contract mounts `care_imaging.urls` at `/api/care_imaging/`.
Removing the app configuration disables its URL mount; do not delete its clinical
records or migrations to disable the plugin.

Required administrator settings/environment variables are
`CARE_IMAGING_TENANT_ID`, `CARE_IMAGING_ARCHIVE_ID`, `CARE_IMAGING_ARCHIVE_URL`,
`CARE_IMAGING_ARCHIVE_USERNAME`, `CARE_IMAGING_ARCHIVE_PASSWORD`,
`CARE_IMAGING_ARCHIVE_ALLOWLIST` (exact approved base URLs), and
`CARE_IMAGING_QUARANTINE_ROOT` (private persistent filesystem). Credentials are
never returned by APIs. Use separate CARE processes, clinical databases, signing
keys, Redis/broker namespaces, archive databases/buckets and service credentials
per tenant. No request selector or DICOM identifier can choose a deployment.

Set `CARE_IMAGING_PATIENT_ID_ISSUER` to the deployment's trusted worklist patient
issuer. Native automatic matching refuses to guess an issuer. Enroll explicit
location UUIDs with a device credential; a facility alone is insufficient scope.

## Preserved custom-workflow behavior

The following describes historical APIs and records retained for compatibility.
These worklists and the custom editor are not registered by the default frontend.

The API includes clinical fulfillment/scheduling/assignment/QC, verified manual
imports, order and patient-only reconciliation, study review/finalization,
revocable viewing grants, report-study provenance, legal holds and non-destructive
visibility. Core ServiceRequest/DiagnosticReport remain authoritative; image
arrival never completes a clinical order. Patient-only external imports create no
fake ServiceRequest; their report workflow remains unsupported until an actual
clinical order is explicitly authorized and linked.

The ingestion profile deliberately accepts only single-frame CT Explicit VR
Little Endian, 16-bit monochrome with bounded valid geometry. Limits are 64 MiB per
instance, 1 MiB metadata header and 2 GiB aggregate retained spool by default.
Incoming multipart file bytes are bounded before Django's temporary storage can
grow without limit. Original uploads are fsynced privately; same SOP/different
bytes are retained for investigation and never overwrite originals. Archive
receipts require byte-identical original retrieval. Acquisition availability is a
separate explicit review after all archive counts match receipts. QC and final
interpretation are additional gates. Identical duplicate uploads preserve existing
availability/QC; late images close viewer grants and invalidate QC before network
archive writes, even if a transfer subsequently fails.

Cancellation is serialized at the post-spool/pre-archive boundary using the
current locked clinical order. Incoming network/file I/O never holds a clinical
row lock. An archive transfer already past that boundary completes or times out
before concurrent clinical cancellation commits; uploads cancelled while spooling
remain private and never reach the archive. This bounded-instance synchronous
control path has not been approved for enterprise throughput. Binary viewing can
use the trusted internal reverse-proxy streaming location via
`CARE_IMAGING_ACCEL_PREFIX`; the fallback streams chunks through Django and needs
capacity validation before production use.

A failed archive transfer retains its source and can be retried through
`POST /ingestions/{id}/retry/` after authorization, archive binding and checksum
verification. A receiving record left by an interrupted worker becomes eligible
after five minutes; the same study lock prevents concurrent retransfers. Fresh
receiving records, cancelled imports and identity conflicts cannot use this retry. No automatic spool/receipt deletion is enabled. Capacity exhaustion
rejects admission; operators must set a reviewed retention/custody policy rather
than delete archive object keys. Purge is not implemented or advertised.

Order events are committed to a tenant-bound outbox. A small bounded handler runs
after commit; the same handler is available to Celery and operator commands.
Workers reject mismatched tenant/archive identities before reading job rows.
Reconciliation repairs bulk writes and missed signals:

```sh
python manage.py reconcile_imaging_orders
python manage.py process_imaging_outbox
```

Executed test commands and results are maintained in the top-level integration
report. Unit/API tests use real PostgreSQL and CARE authorization. The isolated
plugin test settings select a separate test database, so host regression and
plugin/security suites do not write the same test DB concurrently:

```sh
DJANGO_SETTINGS_MODULE=care_imaging.test_settings CARE_IMAGING_TEST_DB=test_care_imaging_workflow \
  python manage.py test care_imaging.tests.test_workflow care_imaging.tests.test_unordered --keepdb --noinput
DJANGO_SETTINGS_MODULE=care_imaging.schema_settings \
  python manage.py spectacular --urlconf care_imaging.schema_urls --file contracts/openapi.yaml --validate
```

The generated contract uses CARE production's JWT-only authentication convention;
local-only Basic/session authentication is not advertised as a shipping contract.
DICOMweb endpoints additionally require their dynamic, HttpOnly study-session
cookie, documented by the `x-session-cookie-required` extension. Final report
source links cannot grow after finality; amendments create a new core version
whose finalization captures an immutable receipt-reference snapshot.

No clinical validation, regulatory certification, general DICOM conformance,
complete modality support or production durability/SLO is implied by these local
synthetic integration results. Consult the repository limitations and conformance
matrix before enabling clinical data.
