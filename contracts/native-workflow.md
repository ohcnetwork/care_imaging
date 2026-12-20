# Native CARE integration

This contract describes the thin imaging boundary. CARE resources remain the
clinical authority. The generated OpenAPI is `openapi.yaml`; this document
explains the workflow and trusted context.

## Clinical resources

| Resource | Authority | Imaging responsibility |
|---|---|---|
| ServiceRequest / ActivityDefinition | CARE | Resolve eligible authorized work and configured modality; technical accession and acquisition identifiers |
| Procedure | CARE patient/encounter API | Associate an existing same-patient, same-encounter record; never infer clinical completion |
| DiagnosticReport | CARE patient API | Preserve the study/receipt provenance of native report versions; no second editor |
| Original DICOM | Private Orthanc | Validate, upload, verify custody and authorize retrieval |

An ActivityDefinition needs genuine `diagnostic_report_codes` for the existing
CARE report-creation UI when no observations are required. Specimen requirements
may be empty. A real encounter is required by native Procedure and report APIs.

## Browser operations

All routes are below `/api/care_imaging/`, require CARE authentication, and resolve
tenant/archive from trusted deployment configuration.

* `GET native/service-requests/?facility={uuid}&location={uuid}` reads a live,
  authorized imaging worklist. It does not accept facility as a substitute for
  the actual location scope required by CARE.
* `GET native/service-requests/{uuid}/images/` resolves the authorized request,
  its images and permitted same-encounter procedures. Non-imaging requests are
  absent. Procedure clinical permissions apply independently of request read.
* `POST native/service-requests/{uuid}/studies/{uuid}/procedure/` associates a
  real Procedure by `procedure_id`. Patient, encounter, facility and clinical
  write authority must agree; no patient context is accepted as proof from the
  browser.
* `POST studies/{uuid}/viewer-sessions/` retains the existing scoped session
  contract. Each DICOMweb request is authorized; Study UID is not a credential.

Ordinary native report creation/update uses CARE's own patient DiagnosticReport
API. The frontend contributes only the reviewed generic `ServiceRequestActions`
order-header action to that workflow, retaining image access after finalization.

## Facility middleware

The existing narrow `/edge/worklist/`, `/edge/ingestions/`, `/edge/receipts/` and
`/edge/status/` routes use a provisioned `ImagingDevice` credential. It is not a
general CARE JWT. Enrollment fixes tenant, facility, device, station and allowed
locations. Current device status, credential validity and delegated CARE
permissions are rechecked. Patient identity, accession and request provenance
must agree within that scope before automatic linking.

Intake accepts the native `service_request_id`; it does not require a parallel
imaging order or procedure step. Content conflicts, changed identity, cancellation
and unconfigured protocols fail closed. Recoverable archive failures keep the
same original and idempotency key for automatic retry; a durable hash/size receipt
is required before central custody is acknowledged. Local originals are retained
under explicit custody policy.

Worklist synchronization and upload draining are independent stages: failure to
poll or publish a new worklist must not prevent delivery of previously queued
acquisitions. Expired worklist authority does not authorize a new acquisition.
Optional modality protocol listeners retain their separate validated profile;
they are not prerequisites for the default transfer loop.
