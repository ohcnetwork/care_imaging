# Executed local interoperability profile

This supplements the historical [M0 matrix](initial-matrix.md). It records
generated-data observations from the integrated local build, not a DICOM
conformance statement, IHE certification or approval for diagnostic use.

| Boundary | Executed behavior | Practical limit |
|---|---|---|
| CARE clinical workflow | Real ServiceRequest catalogue action, accession, import, reconciliation, availability/QC, core report draft/final/amendment | Pinned host trees and separate generic patches; stakeholder review still required |
| Central ingestion | Bounded original Part 10 upload, checksum/readback receipt, identical duplicate retry, different-byte SOP conflict rejection | Single-frame Explicit VR Little Endian CT; no broad public STOW or arbitrary archive proxy |
| DICOMweb viewing | Scoped QIDO, metadata, multipart frames, membership checks, validated URI rewrite, GET/HEAD and negotiation/error checks | Ordinary viewer sessions do not authorize DICOM export; private Orthanc REST originals are used for receipt and recovery verification |
| CT rendering | Actual Cornerstone frame hashes, stack tools and axial/coronal/sagittal MPR with known generated geometry/voxels | MONOCHROME2, 16-bit CT, uniform geometry; MPR at most 128 MiB decoded; temporary annotations only |
| Archive index/storage | Orthanc 1.13.1, DICOMweb 1.24, PostgreSQL index plugin 5.0, S3 plugin 2.5.4 and SeaweedFS 4.56 | Local compatibility, restart and separate-bucket credentials tested; AWS/HA and long-term durability unvalidated |
| Tenant isolation | Independent CARE deployments/databases/signing keys and archives with colliding identifiers and concurrent authorized journeys | No shared-runtime tenant switching; development OS account and infrastructure are shared |
| Recovery | Encrypted current-provider snapshot restored 113 originals, 84 receipts and captured clinical links into new resources; B remained unchanged | Quiescent synthetic snapshot, same physical database infrastructure; no production RPO/RTO or cluster-loss claim |
| Edge C-ECHO/C-STORE | Actual Linux upstream Orthanc and pynetdicom simulator exchange, bounded spool, relay receipt and capacity rejection | Representative equipment, DICOM TLS, encrypted spool and incoming different-byte SOP custody filtering remain gates |
| Modality worklist | Upstream Worklists 1.0 REST and station C-FIND, scoped CARE rows, cancellation/expiry/restart denial | Narrow agent-managed lease; a stale or missing lease closes the listener; hardware/timezone/downtime validation remains required |
| Storage Commitment | Real asynchronous N-ACTION/N-EVENT-REPORT for present/missing instances | Orthanc index-presence observation, not proof of durable central custody or recovery guarantees |
| MPPS | Small pynetdicom service with actual N-CREATE/N-SET, repeat/out-of-order and state restart tests | Declared simulator roles only; MPPS completion never establishes image availability |
| Other imaging profiles | Explicit unsupported input/viewer states | MR, CR/DX, US, color, compressed/multiframe, SR/SEG/PR, 3D rendering and diagnostic calibration are unvalidated |

Executable evidence is under `tests/security/`, `tests/e2e/`,
`tests/performance/`, `edge/tests/` and the guarded storage/restore scripts.
Sanitized provider and edge outcomes are committed under `docs/evidence/`;
full execution logs, originals, private credentials and screenshots remain under
ignored `artifacts/`. See [limitations](../limitations.md) before interpreting
any passing row as a broader acceptance claim.
