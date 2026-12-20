# CARE Imaging backend

Install the `care-imaging` package in CARE's Python environment. The Django
app is `care_imaging`. It uses CARE's standard models and depends on the
upstream schema through `emr.0089_schedule_questionnaire_id`. The private
spool uses POSIX locking and was tested on Linux.

During Django startup the plugin registers its viewer logout middleware.
After a successful POST to CARE's JWT logout view, it revokes that user's
active viewer sessions in the configured tenant. Django session logout
uses the standard `user_logged_out` signal. The plugin never reads the JWT
pair from the logout payload.

## Native CARE workflow

CARE owns the worklist (`ServiceRequest`), requested procedure
(`ActivityDefinition`), performed documentation (`Procedure`) and reporting
(`DiagnosticReport`). Imaging stores only technical DICOM identifiers, study
associations, receipts and scoped viewer grants. It creates no parallel
ImagingOrder or ProcedureStep in the default flow.

The narrow native endpoints are described in
[the workflow guide](workflow.md). The middleware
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

## Installation

In a separate CARE development checkout, set `IMAGING_DIR` to the absolute
path of this repository. Use CARE's virtual environment. This example assumes
an isolated development instance with no other additional plugins.

```sh
uv pip install --python .venv/bin/python -e "$IMAGING_DIR/backend"
export ADDITIONAL_PLUGS='[{"name":"care_imaging","package_name":"care-imaging","version":"==0.1.0"}]'
.venv/bin/python manage.py migrate care_imaging
.venv/bin/python manage.py sync_permissions_roles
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

## Tests and API schema

Run the [Django tests](tests/README.md) in an isolated test database. To refresh
[openapi.yaml](openapi.yaml), run the following from CARE with the plugin enabled.

```sh
DJANGO_SETTINGS_MODULE=care_imaging.schema_settings .venv/bin/python manage.py spectacular \
  --urlconf care_imaging.schema_urls --file "$IMAGING_DIR/backend/openapi.yaml" --validate
```

Then [regenerate the frontend types](../frontend/README.md). The schema uses
CARE's JWT authentication. DICOMweb requests also require a study-specific
HttpOnly session cookie. See [workflow and limitations](workflow.md).
