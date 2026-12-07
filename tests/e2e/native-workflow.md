# Native CARE imaging proof

Use only the isolated, explicitly enabled synthetic runtime. No API response,
archive write, DICOM frame or authorization result is mocked.

`native_fixture.prepare(seed_path, output_path)` runs through the actual CARE
management shell. It creates a fresh generated patient, encounters, location,
ActivityDefinition, ServiceRequests, native Procedure records and device. The
ActivityDefinition uses LOINC `24727-0` and the Procedure uses SNOMED `77477000`;
both are checked by the installed CARE terminology validator. Its request has no
specimen or observation requirements. The helper preserves existing records and
rolls back if a parallel `ImagingOrder` or `ProcedureStep` is materialized.

The returned `required_protocol_mapping` must be added explicitly to the private
tenant protocol file. Never infer CT from the title. The file is read on each
request; changing only this trusted map does not require a server restart.

Run the real facility transfer proof against this fresh fixture:

```sh
edge/.venv/bin/python edge/tests/care_relay.py \
  --fixture artifacts/native/source-a.json \
  --output artifacts/native/relay-a.json
```

The relay sends 16 generated instances by C-STORE to the task-local upstream
Orthanc. The unattended middleware polls the native CARE location worklist,
uploads originals, verifies every hash/size receipt and retains local originals.
It leaves the clinical ServiceRequest and Procedure status untouched.

Then exercise the real clinician interface:

```sh
.venv/bin/python tests/e2e/native_workflow.py \
  --fixture artifacts/native/source-a.json \
  --relay artifacts/native/relay-a.json \
  --output artifacts/native/workflow
```

The browser checks the initial Procedure is still `unknown`, explicitly documents
it through the native core API, and associates it through the native image action.
It renders actual DICOM in OHIF, saves and approves the existing CARE report, and
completes the clinical request through CARE's own controls. It also checks wrong
patient/encounter links, foreign deployment credentials, anonymous access,
viewer revocation, unsaved report preservation, keyboard focus and final report
immutability. The completed request must disappear from the live worklist while
its image action remains accessible.

Authentication occurs off camera. In-memory browser state never becomes a
published file. The 1440×1000 WebM, VTT captions, screenshots and scoped result
JSON stay under ignored `artifacts/`. Failed runs remain failed evidence. To
resume a legitimate existing preliminary report after a test selector failure,
pass `--resume-from` with that same request's preserved result JSON and use a new
output directory. Resumed evidence records its actual starting Procedure and
report state plus the earlier artifact's hash; it does not reset clinical status
or reassert the earlier upload/unchanged-Procedure observation.

Finally, `native_fixture.audit(fixture_path)` reads back the actual clinical DB
and requires unchanged legacy workflow counts, one final native report and
preserved report/study source snapshots. It performs no mutations.

The independent policy/collision tests use CARE's test runner with
`DJANGO_SETTINGS_MODULE=care_imaging.test_settings`, a separate
`CARE_IMAGING_TEST_DB`, and the source package on `PYTHONPATH`:

```sh
cd /workspace/integration/care
PYTHONPATH=/workspace/care_imaging/backend/src:/workspace/care_imaging/tests/security \
  .venv/bin/python manage.py test test_native_scope test_native_ingestion_scope \
  --keepdb --noinput --verbosity 2
```

Those two denial modules deliberately configure an unreachable archive. They prove
policy and quarantine precede transfer; they do not replace the real relay,
receipt and viewer checks. The trusted tenant setting override test checks row
scope only. Actual A/B process authentication checks remain separate evidence.
The separate `test_native_retry_live` module needs its own isolated test database
and private synthetic archive configuration; it deliberately tests a real
connection refusal followed by recovery against real Orthanc. Do not include it
in an unrelated test database's wildcard run.
This synthetic CT journey does not establish clinical calibration, modality
coverage, production readiness or certification.
