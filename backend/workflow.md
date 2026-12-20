# Native CARE integration

See the [OpenAPI schema](openapi.yaml) for request and response formats.

## Clinical resources

| Resource | Authority | Imaging responsibility |
|---|---|---|
| ServiceRequest / ActivityDefinition | CARE | Map authorized requests to acquisition identifiers and a configured modality |
| Procedure | CARE patient/encounter API | Associate a procedure for the same patient and encounter |
| DiagnosticReport | CARE patient API | Record the verified image sources at approval |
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
  contract. Each DICOMweb request requires the session cookie.
* `POST native/service-requests/{uuid}/key-images/` attaches a marked PNG
  to a preliminary report. The server checks the report, order, viewer session
  and source receipt. The browser supplies the pixels and marks.
* `GET native/service-requests/{uuid}/reports/{report}/views/` restores the saved
  presentation and mark geometry for an authorized source image.

CARE's patient DiagnosticReport API handles drafts, observations and approval.
On approval the plugin checks the matched study and records the source receipts.
Orders registered for image transfer require a matched study. Other CARE orders
can follow their own reporting workflow. CARE controls editing of report text and
files. The plugin does not lock final reports, prevent an attachment from being
archived through CARE, or implement amendments.

## Facility middleware

The `/edge/worklist/`, `/edge/ingestions/`, `/edge/receipts/` and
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

## Supported images and limits

The [input profiles](src/care_imaging/profiles.py) cover single-frame,
uncompressed Explicit VR Little Endian CT and MR (16-bit MONOCHROME2), plus
DX For Presentation and CR (unsigned 8- or 16-bit MONOCHROME1 or MONOCHROME2).
Detector spacing alone cannot establish patient distances. MPR requires a
uniform CT or MR volume with consistent geometry and at most 128 MiB of decoded
pixels. Marked captures are available from the original stack only.

The browser supplies report illustrations. The server cannot independently
verify the pixels against the original DICOM. Synthetic testing does not
establish clinical accuracy, DICOM or FHIR conformance, or production readiness.

## Report API

The [backend mapping](src/care_imaging/imaging_bundle.py) exposes
a subset of the saved report through the API only. It follows HL7 FHIR R5.
[DiagnosticReport.study](https://hl7.org/fhir/R5/diagnosticreport-definitions.html#DiagnosticReport.study)
links the source study. [ImagingSelection](https://hl7.org/fhir/R5/imagingselection.html)
identifies the source instance and supported mark geometry.
[DiagnosticReport.media.link](https://hl7.org/fhir/R5/diagnosticreport-definitions.html#DiagnosticReport.media.link)
references a [DocumentReference](https://hl7.org/fhir/R5/documentreference.html)
for the PNG. [Provenance.entity.what](https://hl7.org/fhir/R5/provenance-definitions.html#Provenance.entity.what)
links the illustration to its source selections. The API can retain geometry
even if the author leaves the measurement option off.
[Observation](https://hl7.org/fhir/R5/observation.html) represents quantitative
results explicitly included at capture. These are derived from the specific
image region and the saved illustration. No independent CARE chart entry is
created by saving an image.

On orders with configured observation requirements, **Save Results** writes
through CARE's existing report workflow. The report may remain preliminary
while the observation is final. The API includes coded scalar integer,
decimal and quantity results saved on this report with their own identities,
units, times when available and final or amended status. It omits results
entered in error, panels and nonnumeric results. A coincident value never
links a manually entered result to a particular mark. Both can be present
when the clinician explicitly chose both actions.

The authenticated GET endpoint is
`/api/care_imaging/native/service-requests/{order}/reports/{report}/fhir/`.
It returns a collection with `application/fhir+json` or `application/json`.
The API rejects marks outside the verified image and limits embedded
images to 20 MiB in total before encoding.

Only inline viewer captures contribute images. Older captures with a verified
receipt but no geometry reference the entire instance. An inline upload without
viewer provenance blocks the API response. Unused attachments, original
DICOM files and PDF layout are excluded. Supported viewer readings include angles,
CT attenuation and CT/MR lengths and areas. DX/CR lengths and areas, pixel
units and arbitrary MR signal values are excluded. This subset has no
clinical or end-to-end interoperability validation.
