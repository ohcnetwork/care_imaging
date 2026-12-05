# CARE Imaging

A new imaging workflow running inside the real CARE frontend and backend, with
private Orthanc archives and a configured upstream OHIF workstation. The local
preview contains generated synthetic data only.

The implemented workflow covers catalogue orders/accessions, technician and
radiologist worklists, scheduling, DICOM import, identity reconciliation,
acquisition review, QC, viewing, CARE report finalization and separate amendments.
Unordered imports can be reconciled directly to an authorized patient without
creating an artificial ServiceRequest.

For this prepared workspace:

```sh
bash scripts/integration.sh status
bash scripts/integration.sh up
```

The private Cloud preview serves CARE on port 3000; the local entry is
`http://127.0.0.1:3000/imaging`. Demo sign-in and resource IDs are in the private
`artifacts/integration/seed-a.json`. Generated demo and archive credentials stay
in ignored private artifacts; the disposable local database profile has explicit
synthetic development credentials.
[Setup and safety checks](docs/runbooks/integration.md) describe the full component
sequence and `bash scripts/integration.sh setup`. Prepared-runtime replay and
component builds have been exercised; a clean-machine full bootstrap is unverified.

| Component | Implemented behavior |
|---|---|
| Backend | Independent Python package, `/api/care_imaging/`, actual CARE authorization and clinical resources |
| Frontend | `care_imaging_fe` ESM federation artifact, CARE chrome/primitives/localization, patient/encounter/order entry points |
| Workflow | Active clinical orders, idempotent accession creation, separate fulfillment/availability/report states, STAT sorting, assignment, schedule conflict checks |
| Ingestion | Bounded spool, original checksums/readback receipts, issuer/identity review, conflicting-SOP quarantine, late-image grant/QC invalidation, cancellation/idempotency guards |
| Viewer | Short HttpOnly study grants, per-request membership checks, rewritten metadata links, internal Nginx streaming, CSP and expiry/revocation cleanup |
| Reporting | Core DiagnosticReport authority, protected final content/source provenance, explicit versioned amendments and QC/available-study gates |
| Storage | Orthanc 1.13.1, DICOMweb 1.24, PostgreSQL index 5.0, S3 plugin 2.5.4; maintained SeaweedFS 4.56 local profile |
| Optional edge | Linux queue/relay, scoped device credentials, actual C-ECHO/C-STORE/MWL/Storage Commitment/MPPS and fail-closed worklist lease proofs |
| Operations | Encrypted consistent backup and isolated restore drill, guarded archive Helm templates, dependency/notice evidence |

The image profile is single-frame Explicit VR Little Endian, 16-bit MONOCHROME2 CT
with required geometry. Upstream OHIF 3.13.18 / Cornerstone 5.6.8 supply stack
viewing and guarded MPR. MPR rejects incomplete/nonuniform series and decoded
volumes over 128 MiB. Length annotations are temporary. Other modalities,
compressed/multiframe data, persisted SR/SEG measurements and clinical calibration
need separate validated profiles. Unsupported ingestion is rejected explicitly.

The maintained viewer uses upstream app/core/UI with supported custom packaging
and a new CARE mode/extension. Its frozen installed graph excludes AI packages;
upstream runtime source is unchanged. [Viewer evidence](docs/upstream-current-selection.md).

The imaging screens use CARE UI's licensed host components, semantic theme and
typography. The viewer uses matching dark chrome and self-hosted licensed fonts.
The fourth generic frontend patch shares the official React store adapters needed
by these components. [Design and sharing decision](docs/adr/0008-care-ui-and-react-sharing.md).

| Review/evidence | Location |
|---|---|
| Exact host bases and generic core changes | [CARE patches](host-changes/care/README.md), [FE patches](host-changes/care_fe/README.md), their `series.json` files |
| Actual clinical browser journey | [Ordered workflow](tests/e2e/integrated_workflow.py), [unordered workflow](tests/e2e/unordered_import.py), ignored result/screenshot artifacts |
| API/gateway/tenant/concurrency attacks | [Tests](tests/security/), [findings](docs/security/implementation-findings.md) |
| API and client contract | [OpenAPI](contracts/openapi.yaml), [generated types](frontend/src/api/generated.ts) |
| Frontend checks | [Validation](frontend/VALIDATION.md) |
| Provider review | [Maintenance decision](docs/adr/0005-object-store-maintenance.md), [storage validation](docs/adr/0006-synthetic-maintained-storage-validation.md), [runbook](docs/runbooks/archive-storage.md) |
| Backup/recovery | [Current SeaweedFS restore](docs/runbooks/seaweed-restore.md), [historical profile](docs/runbooks/restore.md) |
| Kubernetes scope | [Chart](deploy/helm/tenant-archive/README.md) |
| Historical discovery | [M0](docs/m0-report.md) |
| Current rollout boundaries | [Limitations](docs/limitations.md) |
| Final review and evidence index | [Integrated build](docs/implementation-review.md) |
| Executed interoperability profile | [Current profile](docs/conformance/current-profile.md) |

Two separately configured CARE deployments deliberately collide on user/patient,
accession and DICOM identifiers while using distinct databases, signing keys and
archives. No shared-runtime tenant database routing is claimed. Shared development
OS/Redis infrastructure is not a production identity boundary.

The validated CT catalogue is an explicit, tenant-bound ActivityDefinition map.
Other imaging activities show an unconfigured protocol and cannot be imported,
scheduled or sent to a modality by inferring CT from their classification/title.
Ordinary viewer grants allow scoped viewing, with original DICOM export denied.

MinIO is retained only as a historical compatibility fixture: its community
repository is archived. The maintained profile and guarded synthetic copy preserve
the original source objects and verified CARE receipts/links. No existing user
clinical data or pre-existing imaging plugin was migrated.

The source and separate host patch bundles are reviewable independently of any
clinical deployment. Publishing this repository does not deploy CARE or its
archive/viewer components. Clinical rollout requires the remaining validation
and operational decisions. New code is MIT; upstream artifacts retain
their licenses and distribution obligations. The excluded radiology repositories
are neither sources nor dependencies.
