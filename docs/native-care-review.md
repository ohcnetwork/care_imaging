# Native CARE imaging review

The default product has two working parts: a small facility middleware and an
image action in CARE's existing ServiceRequest/report workflow. Private Orthanc
and the existing scoped OHIF gateway remain technical infrastructure. There is
no separate clinical worklist, report editor or Procedure state machine in the
default frontend.

CARE's ActivityDefinition describes the requested procedure. CARE Procedure
documents performed activity; an authorized clinician explicitly associates its
same-patient, same-encounter record with the study. Image transfer never completes
that clinical record. CARE DiagnosticReport owns report content and finalization.

## Executed verification

| Check | Actual result |
|---|---|
| Final independently installed backend wheel | 74 package/native-policy tests passed in 22.443 seconds; packaged source matches the current tree |
| Retained archive/security checks | 46 tests passed against real Orthanc using a separate clinical test database and Redis namespaces |
| Default middleware | Seven queue/fault tests passed without optional pynetdicom installed |
| Automatic image transfer | Four generated runs each transferred 16 originals by actual C-STORE and unattended CLI, with every archive hash/size receipt verified |
| Automatic central recovery | Real connection refusal returned 503; the same retained original/key recovered under the same ingestion ID, without the operator retry route; replay retained one receipt |
| Native modality worklist option | Actual guarded C-FIND returned the exact native request's patient/issuer/accession/study/station; wrong station returned no rows; existing local originals stayed byte-identical |
| Native UI build | Nine remote tests, typecheck, lint, licensed component/federation guards and production build passed |
| Fresh native browser journey | All 24 checks passed without resume: real OHIF, Procedure association, unsaved draft preservation, native report save/finalization/immutability, PATCH completion and continued image access |
| Live two-deployment isolation | Seven cases passed, including concurrent native request lookup with deliberately colliding clinical/DICOM identifiers |
| Generic CARE FE category fix | 53 host tests, typecheck and production build passed; independently replayed all five host patches |
| Migration/schema checks | No CARE/emr or imaging migration drift; validated OpenAPI and repeatable generated client types |

The exact UI/report result and 76.56-second MP4 hashes are recorded in the
[dated evidence](evidence/native-care-local.json). The final clean capture
is a fresh run, with no resumed clinical state. Reproducible commands and fixture guards
are in [the native test guide](../tests/e2e/native-workflow.md),
[middleware setup](../edge/README.md) and [native API contract](../contracts/native-workflow.md).

## Evidence boundaries

Earlier custom-workflow videos and benchmarks remain historical. New failed
runs are preserved: the restored receiver/browser needed startup configuration,
the first generated encounter omitted native history fields, and early browser
tests used a short cold-load timeout and a stale manual-open assumption after
single-study automatic opening was added. These are not passing end-to-end runs.
Resuming a legitimate native draft does not reset Procedure status or silently
convert a failed run into successful evidence.

Quarantined/hidden/unavailable studies cannot be automatically released by a
later good instance or the generic reconciliation endpoint. Actual CARE clinical
permissions protect Procedure details and associations. Native report finality
requires verified sources and preserves the captured receipt/Procedure snapshot.
Current received images remain explicitly distinct from complete acquisition.

This remains a generated-data CT software validation. Other modalities,
representative equipment, encryption/production identity, clinical calibration,
report signing policy, full clean-machine bootstrap and independent clinical
and security review retain their documented gates. The new source does not
deploy production, migrate clinical data or replace an existing plugin.
