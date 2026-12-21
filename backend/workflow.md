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
  and source receipt. The browser can supply a capture or request a figure
  rendered from the original with `suggested_regions`.
* `GET native/service-requests/{uuid}/reports/{report}/views/` restores the saved
  presentation and mark geometry for an authorized source image.

CARE's patient DiagnosticReport API handles drafts, observations and approval.
On approval the plugin checks the matched study and records the source receipts.
Orders registered for image transfer require a matched study. Other CARE orders
can follow their own reporting workflow. CARE controls editing of report text and
files. The plugin does not lock final reports, prevent an attachment from being
archived through CARE, or implement amendments.

## Optional imaging assistance

CareAI provides experimental suggestions for doctor review. Check the source
images independently. A suggestion can be incorrect, point to the wrong area
or miss an important feature. An empty result gives no assurance of a normal
study. The imaging assistance endpoint never saves, signs or approves a report.

The [deployment policy](README.md#deployment-policy) enables the optional
module. The order's image list includes `assistant_modalities` only for
linked modalities with configured workflows. If absent, use ordinary
reporting without attempting discovery. This list is a hint. Authorization
and study eligibility are checked independently for each request.

The endpoint is `native/service-requests/{uuid}/imaging-ai/` under the same
CARE prefix. An authenticated user needs access to the active imaging order,
`can_write_diagnostic_report`, and the matching HttpOnly viewer cookie. The
viewer study must be available, linked to this order and belong to the same
patient, facility and archive. CARE rechecks access before sending data and
before returning results.

1. Call GET with `session_id` to see the study's `modality`, verified image
   count (`total`) and the default model's `provider`, `model`, `max_images`
   and `findings` fields. An optional `alternatives` array lists up to 12
   other choices. Each choice has `can_draft` and `can_review`. The first
   eligible choice is the default. Each provider and model pair occurs once.
   A text-only model has `max_images: 0`. No eligible workflows returns 404.
   Discovery sends no study data to Medispeak.
2. After confirmation, POST JSON containing `session_id`, the chosen
   `provider` and `model`, and `consent: true`. Supply exactly one task.
   For `task: "findings"` or `task: "review"`, include a zero-based `offset`.
   CARE checks the exact pair on every request, including later batches.
   CARE enforces the current deployment permissions and model input limits.
   An unavailable pair, unsupported findings request or response from a
   different model returns 409. Refresh the choices and confirm again.
3. Both preview tasks return one frame per image in verified receipt order,
   up to eight at a time. Each frame has a one-based global `index` and its
   original `series_uid` and `sop_uid`. CARE adds these identifiers locally.
   Advance by the number of frames, including those with no suggestions.
   Receipt order can differ from anatomical order, and the total can increase
   as new images arrive.
4. The findings task returns zero to three suggestions per frame in
   `findings`. Each has a single printable line of `text` (1–300 characters)
   and a `box`. An empty box `[]` means no location was suggested. Otherwise
   the four integers `[ymin, xmin, ymax, xmax]` define a rectangle of positive
   width and height. Both axes run from 0 to 1000 from the top left of the
   original image, with y increasing downward and x increasing to the right.
   The review task returns a technical quality label and reason per frame.
5. For `task: "draft"`, supply up to 6,000 characters of `notes`. Draft returns
   up to 8,000 characters of plain text. Only changes to spacing and line
   breaks between unchanged words are accepted. Check the format before use.

Local CT processors require a single CT series with 2–512 verified receipts.
A local processor can be the default. It returns
`volume: true`, `can_draft: false`, `can_review: false` and a required
`ct_task` of `detection`, `segmentation` or `nodule_report`. The last
generates findings and an impression as part of image processing.
The separate `draft` task only formats clinician notes.

For a volume, `max_images` equals `total`. Send one `findings` request with
`offset: 0` and the exact `ct_task`. A removed or changed processor returns
409 even if a gateway model has the same name. Refresh the available choices
and confirm a new selection. Local processing never needs a gateway call.

CARE rejects `ct_task` on technical review and draft requests. For note
formatting, choose a separately approved model with `can_draft: true`,
confirm the recipient and send that provider and model on a draft request.

The local processor reads the original CT files, including headers, after
the same receipt, identity and pixel profile checks used for previews.
CARE sends no CT pixels to Medispeak in this mode. It verifies that the
processor consumed every source and returned one result for each matching
SOP UID. The same findings and box limits apply. CARE restores receipt order
and withholds the response if the viewer loses access or the list of
verified source images changes during processing.

The trusted local processor can select up to four report images by adding
`key_image` to the corresponding frames. Each selection has a unique
one-based `number` in the anatomical stack (1 through `total`), the same
finite `spacing_mm` between slices (greater than 0 and at most 100 mm),
and a `role` of `target` or `context`. A selection requires exactly one
target with findings. All other frames, including up to three selected
context images, must have empty findings lists. Detection results without
any `key_image` selections can include findings on multiple frames.
Use `number` for display order and the verified `series_uid` and `sop_uid`
for retrieval. The frame's `index` continues to reflect receipt order.
CARE rejects selection metadata from the browser and from Medispeak.

For segmentation or nodule reporting, a predicted region requires exactly one finding on the
target frame. Its nonempty `box` encloses a `contour` of 3–256 integer
`[x, y]` points on the same 0–1000 grid. The vertices must be distinct and
the outline must enclose nonzero area. Omit the repeated closing
vertex. If the model finds no region, every frame has an empty findings list
and no key images. Other processors cannot supply contours.

For `nodule_report`, send `ct_task: "nodule_report"` with the selected
local assignment on the findings request. The target finding must include
`impression` alongside `text`, `box` and `contour`. The impression is one
printable line of 1–300 characters with no leading or trailing whitespace.
Only this operation accepts an impression. If no candidate has a matched
mask, the response carries no impression or other claim. Review the draft
and source images independently. A local processing failure returns an
error without sending images or text to a fallback service.

To attach a CareAI illustration, send the source frame's identifiers to
`key-images/` with `suggested_regions` as a JSON-encoded list of up to three
nonempty boxes. Use `[]` for an unmarked illustration. Omit `image`,
`presentation` and `include_measurements`. CARE renders the verified source
and points an arrow at each box center. The browser supplies the regions,
so a doctor must check each mark against the original.

For a CT outline, include `suggested_contour` as JSON text of up to 4,096
UTF-8 bytes, with exactly one box in `suggested_regions`. CARE validates
the outline against that box, then draws a teal line and an arrow on the
report PNG. The saved views endpoint returns the same normalized vertices
in `presentation.contour` alongside the arrow in `presentation.marks`.
The ordinary browser capture format does not accept a contour. The attached
outline comes from the submitted coordinates, so review its alignment
against the original image.

For preview requests, CARE retrieves each original from the configured archive and checks the
receipt length, SHA-256 digest, DICOM identifiers, modality and pixel profile.
Only single-frame CT, MR, DX and CR with `BurnedInAnnotation=NO` are eligible.
A positive recognizable-features flag, unsupported grayscale transformation
or failed check stops the batch. The renderer masks unused bits, applies the
first linear window or the observed range excluding padding, and sends an
8-bit grayscale PNG up to 512 × 512 pixels and 300 KiB. Headers, UIDs,
viewer annotations and patient fields stay in CARE.

The renderer relies on accurate source flags. It cannot guarantee that every
pixel is free of identifying information. Notes may also contain identifiers.
Use only approved data and recipients. Preview ratings describe display
quality at reduced resolution. They cannot establish clinical adequacy or
support diagnosis. CARE makes no automatic retry or provider substitution.
Service failures return generic errors without upstream response text.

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

For browser captures, the server cannot independently verify the supplied
pixels against the original DICOM. Synthetic testing does not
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
