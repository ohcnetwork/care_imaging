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

## Optional CareAI assistance

CareAI can use local CT processors, models assigned through Medispeak, or
both. Suggestions are experimental. A clinician must check the draft and
marked locations against the source study before signing.

### Deployment policy

**Off by default.** Leave `CARE_IMAGING_AI_POLICY` and
`CARE_IMAGING_AI_POLICY_FILE` unset for the standalone viewer. The server
does not register an inference endpoint or import the [AI module](src/care_imaging/ai/).
Model credentials alone never enable it. Removing a policy setting and
restarting the workers returns the deployment to this mode. Existing saved
illustrations remain part of their reports.

Choose the permitted workflows once per CARE deployment. No database
migration or facility setup is needed. The [example policy](ai-policy.example.json)
offers a local lung nodule report first and segmentation second. It disables
assistance for all other modalities. Neither choice needs a Medispeak account.

1. Register the [local processors](#optional-local-3d-ct-findings) or configure
   the [gateway](#medispeak-gateway) for the models you intend to offer.
   The policy only selects installed or assigned workflows.
2. Copy the example outside the repository and set `tenant_id` to the exact
   `CARE_IMAGING_TENANT_ID`. Give the CARE worker ownership of the file.
3. Configure **one** input and restart the workers. For example, use a
   regular file with mode 0600. Symlinks are rejected.

   ```sh
   chmod 600 /etc/care/imaging-ai.json
   export CARE_IMAGING_AI_POLICY_FILE=/etc/care/imaging-ai.json
   ```

   Alternatively, set `CARE_IMAGING_AI_POLICY` to inline JSON in the
   environment or a dictionary in Django settings. Limit JSON to 64 KiB.
   Keep tokens, URLs, model paths and import paths out of the policy.
4. Open a study in a compatible CARE FE host. The first eligible choice is
   the default. **CareAI model** appears when two or more choices are
   available. The clinician confirms the selection before data is sent. A submitted request never switches to
   another model. Refresh the order page to pick up newly enabled modalities.

The server rereads the file when checking access, including before sending
inputs and releasing results. Restart workers for environment or Django
settings changes. An unreadable file, mismatched tenant, unknown field,
invalid task or conflicting inputs makes the assistant unavailable (503).
The order page still loads with ordinary reporting. To suspend all workflows
without removing the configured file, set an explicit empty map,
`{"tenant_id":"deployment-tenant","modalities":{}}`, using your tenant ID.

Use `CT`, `MR`, `DX` or `CR` as keys in `modalities`. Missing and empty
lists disable assistance for that modality. Each list allows up to 13
unique provider and model pairs. Names must match exactly.

| Choice | Required fields in addition to `provider` and `model` |
| --- | --- |
| Local CT processor | `ct_task` matching the installed processor's `detection`, `segmentation` or `nodule_report` task |
| Gateway assignment | `tasks` with `draft` for formatting notes, `findings` for image suggestions, or both. Optionally include `review` for the technical quality API. |

For example, to allow note formatting for MR and image suggestions for
digital X-rays, replace the illustrative names with actual assignments.

```json
{
  "tenant_id": "deployment-tenant",
  "modalities": {
    "MR": [{"provider": "Assigned provider", "model": "Text model", "tasks": ["draft"]}],
    "DX": [{"provider": "Assigned provider", "model": "Vision model", "tasks": ["findings"]}]
  }
}
```

Only models that accept images can offer image tasks. A vision model is
eligible for findings only when its policy explicitly lists `findings`.
Local processor names are reserved. A local CT choice never sends notes to
another service. To offer **Enhance** too, add a separate gateway choice
with `draft` and let the clinician select it. Discovery only checks the
gateway for modalities listing gateway choices. Eligible local choices
remain available if that service is offline.

### Medispeak gateway

Set `CARE_IMAGING_MEDISPEAK_URL` to the trusted Medispeak HTTPS origin for the
tenant, with no path, query, fragment or embedded credentials. Local development
also accepts HTTP on loopback or `host.lima.internal`. Supply the tenant's
Medispeak account API token as `CARE_IMAGING_MEDISPEAK_TOKEN` through private
server settings. Leave either setting unset to disable gateway access.
Keep both settings out of the frontend.

Configure the account in Medispeak under **Model Assignments → inference**.
Select an active model with `can_structure: true`. Image inputs also need
`supports_vision: true`. Add up to 12 alternatives. Use the provider name
and API model ID exactly as returned by `GET /api/v2/inference/capabilities`.
The policy selects a subset in deployment order. A `max_images` of zero
means text only. A notes-only policy never sends image pixels to the model.

If upgrading the local prototype, create an `inference` assignment, configure
the CARE policy and update both services together. The earlier `imaging`
assignment and routes have been removed. No clinical data migration is needed.

[CARE Imaging](src/care_imaging/ai/tasks.py) owns the instructions, schemas,
preview limits and radiology checks. CARE verifies the selected assignment
again before each `POST /api/v2/inference`. It sends server-authored
instructions, text, a JSON schema, a token limit and, for image tasks,
1–8 grayscale PNG previews. Formatting sends the clinician's text with no
images. The browser cannot override these instructions, schemas or endpoints.

Medispeak authenticates the account, applies limits, calls the chosen provider
and validates the generic structured result. Each successful inference can
be billed even if CARE discards the output during subsequent clinical format
or permission checks. Each batch is a separate request. The
[viewer workflow](workflow.md#optional-imaging-assistance) describes consent,
source checks and remaining privacy limits.

### Optional local 3D CT findings

Configure `CARE_IMAGING_CT_PROCESSORS` in Django settings as an ordered
sequence of trusted callable objects. A single `CARE_IMAGING_CT_PROCESSOR`
is still supported and comes first if both settings are present. Leave both
unset to disable volume processing. CARE accepts no import paths, URLs or
browser-provided configuration. Each processor has access to original DICOM
files, including potentially identifying metadata. Only deploy reviewed
processors that keep those files local.

Use at most 12 local processors in total. Invalid configuration or duplicate
local provider and model pairs make the assistant unavailable.

Each callable declares a unique `provider`, `model` and a `ct_task` of
`detection`, `segmentation` or `nodule_report`. Match all three fields in
the deployment policy. The policy order determines the default. No text
assignment is required. A volume request only accepts the confirmed CT
operation, never clinician notes. Reserve local names for local processors.

The optional `nodule_report` processor combines local MONAI candidate
detection, TotalSegmentator mask matching and MedGemma drafting in one
request. Configure this pipeline as its own trusted callable with a unique
provider and model pair. It must keep all processing local. CARE does not
retry failed requests with another processor or a remote service.

This request is synchronous. Check the worker and proxy read timeouts
against measured processing time on the target hardware. The study must
remain authorized through response validation and figure creation. A
longer proxy timeout cannot extend the five-minute viewer session.

The backend calls `processor(sources)` once with a generator of
`(sop_uid, BytesIO)` pairs in receipt order. Read each verified original
before advancing the iterator, which closes the previous buffer. Use DICOM
geometry for anatomical ordering. The processor must consume all sources
and return a list of objects with `sop_uid` and `findings`, one per image
in any order. Use an empty list when a source has no findings. The only
optional frame field is `key_image`, which can identify one target and up
to three unmarked context images. Segmentation and nodule reporting require
exactly one target finding with a box and an outline when a mask is found.
Only the nodule report requires and accepts an additional `impression`
on that finding. Without a valid candidate and matched mask, return empty
findings on every frame and omit all selections.
The [workflow guide](workflow.md#optional-imaging-assistance) describes the
output bounds and source checks.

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
