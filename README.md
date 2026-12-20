# CARE Imaging

A small imaging integration for CARE: a facility middleware transfers acquisitions,
and clinicians use CARE's existing orders, procedures and reports.

```mermaid
flowchart LR
    M[Modality] --> E[Facility middleware]
    C[CARE service requests] -->|Worklist| E
    E -->|Automatic original upload| A[Private Orthanc archive]
    A --> V[Scoped OHIF viewer]
    V --> R[CARE report workspace]
```

The default frontend adds **View images** to CARE's native service-request/report
flow. CARE's ActivityDefinition remains the requested procedure, native Procedure
records performed activity, and DiagnosticReport remains the report authority.
Choose **Report** in the viewer to open the native draft beside the study.
Drag the divider to resize the pane. It autosaves edits and offers **Save
draft** and an embedded **Preview**. Approval stays on the CARE order.
Staff use CARE's existing procedure form. Uploading images never marks a
procedure completed.

For an order that requests structured results, enter them in **Observations**
and choose **Save Results**. This saves the draft and records each result
through CARE's existing workflow. An observation can be final before the
report is approved. Pending result changes pause autosave. The Results tab
and viewer share changes, and Review waits for unsaved results.

Start a new report with **Create Report** or open an existing draft.
Type directly in CARE's editor. To group figures, format **Findings** as a
heading. Mark an image and choose **Add to report**. Review any readings
before selecting **Include measurements in report**. **Save and insert**
places the figure under an existing Findings heading or at the end of the
report. **Pair with next** puts adjacent figures side by side. **Open source
image** restores the source view and marks for new captures. The PDF
preserves the layout.

The middleware is a single Linux process with one private configuration and a
durable local queue. It pulls eligible orders in configured CARE locations,
keeps a scoped worklist cache and automatically uploads acquired originals.
DICOM modality worklist publication is an explicitly configured option.
Setup and genuine identity/content conflicts need operator attention;
routine matched acquisitions do not need manual upload or a second order.
[Middleware setup and commands](edge/README.md).

Private Orthanc owns original DICOM and its detailed index. The backend stores
technical clinical links and verified receipts, then authorizes short-lived
study-scoped OHIF sessions. Browsers receive neither archive administration
credentials nor arbitrary archive URLs. Existing data and the historical custom
workflow are preserved without destructive migrations.

## Local development

The [frontend integration](host-changes/care_fe/README.md) targets CARE FE
PRs 17607, 17608, 17609 and 17611. The report panel uses the existing CARE
API for a single author. The imaging backend separately needs
[report image validation and finalization hooks](host-changes/care/README.md).

This workspace's generated synthetic preview runs inside actual CARE backend and
frontend hosts. It is not a production deployment.

```sh
bash scripts/integration.sh status
bash scripts/integration.sh up
```

Sign-in details and generated resource IDs stay in ignored private
`artifacts/integration/seed-a.json`. The private Cloud preview uses port 3000.
[Local orchestration](docs/runbooks/integration.md) describes setup, isolated
hosts, private archive resources and safety checks. A complete clean-machine
bootstrap remains unverified.

## Scope and evidence

The [input profiles](backend/src/care_imaging/profiles.py) accept single-frame,
uncompressed Explicit VR Little Endian CT and MR (16-bit MONOCHROME2), plus
DX For Presentation and CR (unsigned 8- or 16-bit MONOCHROME1 or MONOCHROME2).
OHIF 3.13.18 and Cornerstone 5.6.8 provide stack viewing and guarded MPR for
eligible volumes. These synthetic checks do not establish clinical accuracy
or DICOM or FHIR conformance. The [report mapping](docs/limitations.md#report-api)
is available only through the API. No AI service is required.

| Reference | Purpose |
|---|---|
| [Native workflow decision](docs/adr/0009-native-care-workflow.md) | Exact host contracts, simplification and genuine gaps |
| [Native implementation review](docs/native-care-review.md) | Actual 16-file automatic transfer, CARE reporting/viewer journey and verification |
| [Host patch bundles](host-changes/) | Separately reviewable generic CARE/backend/frontend changes |
| [Decision log](docs/decision-log.md) | Decisions and corrected assumptions |
| [Limitations](docs/limitations.md) | Current validation and release boundaries |
| [Historical implementation evidence](docs/implementation-review.md) | Earlier custom-workflow tests, screenshots and measurements |
| [Viewer/storage selection](docs/upstream-current-selection.md) | Pinned official upstream artifacts and boundaries |
| [License](LICENSE) | See notices for the [backend](backend/NOTICE), [middleware](edge/NOTICE) and [frontend](frontend/NOTICE) |

The fresh native browser journey passed all 24 checks, including actual OHIF
rendering, native report save/approval, immutable final content and clinical
request completion. [Dated evidence and media hashes](docs/evidence/native-care-local.json).

Two separately configured CARE deployments have independent databases, keys,
archives, index databases, buckets and credentials. Shared-runtime tenant routing
is not claimed. Existing clinical deployments, plugins and patient data remain
untouched. No excluded radiology repository is a source or dependency.
