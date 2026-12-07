# Native workflow security boundaries

This supplements the historical implementation threat model for ADR 0009. The
staff workflow is smaller; the archive and authorization boundaries are retained.

| Boundary | Trusted input | Required checks |
|---|---|---|
| CARE request → worklist | Authenticated CARE user or enrolled device | Actual location/facility authorization, live request eligibility and read permission, explicit catalogue/modality configuration |
| Device → intake | Scoped credential provisioned in CARE | Deployment tenant, device status, expiry/revocation, enrolled locations, current delegated permissions, explicit request identity |
| DICOM → clinical association | Authorized worklist mapping | Configured issuer, native patient UUID, accession, facility and immutable archive binding; DICOM UID never authorizes access |
| Original → receipt | Private Orthanc adapter | Bounded validation/streaming, checksum and byte count, readback verification, duplicate conflict quarantine, preserved local custody |
| Study → Procedure | CARE clinical actor | Actual patient/encounter/facility, native clinical write permission, non-error Procedure; never complete a Procedure on image arrival |
| Native report → sources | CARE report lifecycle | Current source identity/custody and immutable final snapshot; late images cannot silently rewrite final interpretation provenance |
| Browser → images | Authorized scoped viewer grant | Existing per-request DICOMweb path/method/membership validation, HttpOnly expiry/revocation, private internal streaming, no original export grant |

Request read permission does not imply permission to read Procedure clinical
details. Import permission does not replace request read authority. A browser
cannot choose a tenant, archive URL or credential. A facility ID does not replace
the actual location scope required by CARE.

Native image availability means verified custody of the currently received image
set. Acquisition completeness remains explicitly unconfirmed; neither a timer,
an upload receipt nor MPPS is represented as a completed clinical examination.
Existing conflict/quarantine and hidden states must not be released merely by
receiving another well-formed instance.

A failed worklist poll does not prevent a queued transfer attempt, but every
central admission rechecks current authority. Recoverable failures reuse the
same retained original and idempotency key. Cancellation, invalid identity,
conflicting content and invalid configuration remain exceptions, with the source
preserved. The default middleware does not need a second clinical console or a
general CARE account token.

Executable checks are in `tests/security/test_native_scope.py`,
`tests/security/test_native_ingestion_scope.py`, backend native tests, edge fault
tests and the real `tests/e2e/native_workflow.py` journey. See dated evidence for
what actually ran; this document is not an independent penetration test or a
production/clinical acceptance claim.
