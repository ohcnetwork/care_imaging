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
There is no separate imaging worklist or report editor in the default manifest.
Staff use CARE's existing procedure form; uploading images never marks a
procedure completed.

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

The declared input profile is single-frame Explicit VR Little Endian, 16-bit
MONOCHROME2 CT. Upstream OHIF 3.13.18 and Cornerstone 5.6.8 provide stack viewing
and guarded MPR. Other modalities, compressed/multiframe data and persisted
measurements need separate validation. No AI service is required.

| Reference | Purpose |
|---|---|
| [Native workflow decision](docs/adr/0009-native-care-workflow.md) | Exact host contracts, simplification and genuine gaps |
| [Native implementation review](docs/native-care-review.md) | Actual 16-file automatic transfer, CARE reporting/viewer journey and verification |
| [Host patch bundles](host-changes/) | Separately reviewable generic CARE/backend/frontend changes |
| [Decision log](docs/decision-log.md) | Decisions and corrected assumptions |
| [Limitations](docs/limitations.md) | Current validation and release boundaries |
| [Historical implementation evidence](docs/implementation-review.md) | Earlier custom-workflow tests, screenshots and measurements |
| [Viewer/storage selection](docs/upstream-current-selection.md) | Pinned official upstream artifacts and boundaries |
| [License and notices](NOTICE) | New MIT code and separate upstream obligations |

The fresh native browser journey passed all 24 checks, including actual OHIF
rendering, native report save/approval, immutable final content and clinical
request completion. [Dated evidence and media hashes](docs/evidence/native-care-local.json).

Two separately configured CARE deployments have independent databases, keys,
archives, index databases, buckets and credentials. Shared-runtime tenant routing
is not claimed. Existing clinical deployments, plugins and patient data remain
untouched. No excluded radiology repository is a source or dependency.
