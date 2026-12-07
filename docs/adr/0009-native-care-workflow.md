# ADR 0009 — Thin imaging integration with CARE's native workflow

Decision date: 2026-12-07. Supersedes the default product navigation and duplicate
fulfillment workflow in the earlier local implementation; its evidence remains
historical. This is an implementation decision, not a clinical validation claim.

## Context

The user asked for the same simple operating pattern as the lab integration:
one facility middleware loads CARE's worklist and returns acquired files
automatically. Staff order, document procedures and create reports inside CARE.
They should not learn a second imaging order or report workflow.

The lab reference is `ohcnetwork/care-lab-connect` at
`6e1ce9d51d206f5487221df6d188be34a8d199b3`, inspected read-only. Its routine
work is automatic; setup and exceptions are separate. Imaging retains its own
private archive and secure viewer because stock FileUpload is unsuitable for
original DICOM custody and DICOMweb retrieval.

## Verified host contracts

CARE base: `cdc603dd0fef1d3e8977fcad92c8e888fe20c1f0`; existing reviewed
integration head: `da120d0dacf81c354d09d23acf4ae939ab8c97fb`.
CARE FE base: `ce84840af1d125808d0f202285c530648d00da0b`; existing reviewed
integration head: `f8abdaa924c162a44d69cafdafa28ff7513d91ef`.
Any subsequent generic changes are recorded separately in host patch manifests.

* `care/emr/api/viewsets/service_request.py:225` requires a location or encounter
  when listing ServiceRequests. A facility is not a substitute for that scope.
* `care/emr/models/procedure.py:6` requires a patient and encounter. Procedure has
  no ServiceRequest/basedOn field. Its supported statuses document historical
  activity; it is not a scheduling or acquisition state machine.
* `care/emr/api/viewsets/procedure.py` enforces encounter clinical permissions
  and patient identity. `resources/procedure/spec.py:111` makes imported
  documentation secondary-source; the integration must not override this.
* `care/emr/api/viewsets/diagnostic_report.py:95` already derives the patient and
  required encounter from its ServiceRequest. Do not invent an encounter for an
  encounterless order.
* FE `CreateDiagnosticReportForm.tsx:55` and `DiagnosticReportItem.tsx:81` already
  mount `ServiceRequestAction` with the request ID. This is sufficient for a
  thin image action before and during report creation.
* FE `DiagnosticReportForm.tsx:80` hardcodes the Laboratory category. Correcting
  categorization is a generic host fix, reviewed separately from this plugin.

## Decision

1. Native ServiceRequest is the order and worklist. Its ActivityDefinition is
   the requested procedure. Poll live eligibility in explicitly configured
   authorized locations and catalogue entries. Draft, cancelled, held and
   do-not-perform requests do not become new acquisition work.
2. Keep one small Linux middleware with a private durable queue. It synchronizes
   authorized worklist rows to upstream local Orthanc and automatically transfers
   original acquisitions to the central archive. A poll failure must not stop
   already queued transfers. Retry only recoverable failures; conflicts remain
   visible exceptions and originals remain in local custody.
3. Store technical image associations, receipts and viewer grants in imaging.
   Native Procedure remains the clinical procedure record. Staff use CARE's
   existing procedure form and may associate the actual same-patient,
   same-encounter record. Upload does not create or complete a Procedure.
4. Native DiagnosticReport is the sole report editor and authority. The default
   frontend contributes View images in the separately reviewed generic
   `ServiceRequestActions` order-header slot, using CARE UI components. This
   keeps one button available before, during and after report finalization.
   The existing singular draft/creation slot disappears once the sole coded
   report is final, so it is insufficient for continued access. No independent
   imaging worklist/navigation or report editor is in the default manifest.
5. Keep private Orthanc, scoped HttpOnly viewer grants, authorized DICOMweb,
   tenant-separated deployments, validated input limits and durable receipt
   checks. Simpler staff workflow does not weaken these boundaries.
6. Preserve prior tables and records. Do not migrate clinical data or delete
   the historical workflow. Compatibility paths must not silently materialize
   a duplicate clinical order in the new native flow.

## Consequences and open boundaries

There is no claim that native Procedure already links to ServiceRequest. A
technical association in imaging does not change that core API. A generic core
relationship, if later needed, requires a separately reviewed cardinality and
migration decision. Recording a Procedure requires a real encounter and its
actual CARE permissions.

Catalogue configuration must provide a real diagnostic report code for CARE's
native report-creation UI; do not add fake observations or specimens to make a
button appear. Native FE amendment authoring remains an existing host gap.

The accepted DICOM profile, equipment, production security, durability and
clinical validation limitations remain in `docs/limitations.md`. New test and
runtime results must be recorded independently of the older custom-workflow
video, screenshots and benchmarks.
