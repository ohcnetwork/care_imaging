# Security findings and executed regression coverage

This records findings from independent implementation review, not a certification
or an independent third-party assessment. All executed data is generated. The
scope-labelled files under ignored `artifacts/` and the reproducible tests are the
evidence; source inspection alone is not a runtime acceptance result. The final
[aggregate verification record](../evidence/integrated-security-local.json) records
exact commands, source references, scoped results and artifact hashes after the
final package, protocol, export and static-asset changes.

| Finding | Resolution in implementation | Regression evidence |
|---|---|---|
| Order-read permission could expose nested report conclusions | Actor-aware report serialization checks CARE's separate DiagnosticReport read permission | `test_order_read_permission_does_not_leak_report_content` |
| Patient identifier value matching ignored the issuer | Automatic matching requires explicitly configured trusted patient UUID issuer and exact accession; other imports need review | Real Orthanc wrong-issuer quarantine/review test in `test_ingestion_integrity.py` |
| An incoming study could reach the archive before a facility collision was rejected | Pre-store facility validation and tenant/archive/study advisory locks | `test_other_facility_study_uid_is_quarantined_before_archive_write` |
| Late images could reuse old viewing grants and QC approval | Before new archive writes, close grants, set receiving, invalidate QC and require review | Real Orthanc late-instance test in `test_ingestion_integrity.py` |
| Header-only or truncated DICOM could satisfy tag-only validation | Bounded metadata reader verifies required uncompressed CT pixel layout, declared length, file bounds, file-meta identity and geometry without loading full pixel data | Real malformed/header-only/truncated/syntax/size cases in `test_ingestion_integrity.py` |
| Standard encoded DICOM JSON Retrieve URL could leak the private archive endpoint | Rewrite `00081190` through the scoped gateway; remove unsupported UR values; validate nested references and archive origin | `test_metadata_links.py` plus actual QIDO, BulkDataURI and streaming checks in `preview_boundary.py` |
| Final report provenance could change by adding a source link | Lock the report for link creation; prohibit new final-report links while allowing existing-link replay; preserve version source snapshots | `test_final_report_source_links_are_immutable_with_idempotent_replay` |
| Viewer cookies could survive CARE JWT logout | Generic host logout signal triggers tenant-scoped grant revocation; also check owner active/password/permissions on each request | Actual core JWT logout and other revocation cases in `test_imaging_api.py` |
| Cancellation committed during upload could be missed by a cached clinical order | Recheck current locked ServiceRequest and fulfillment after durable spooling, before archive custody; retain cancelled input without making it available | Real PostgreSQL/core cancellation API/Orthanc interleaving in `test_ingestion_concurrency.py` |
| Concurrent idempotency-key requests could race, and unordered reuse did not bind the facility | PostgreSQL advisory reservation after spooling, with actor/tenant/archive/key scope and checksum/order/facility/archive comparison | Five simultaneous actual imports converge on one ingestion and receipt; cross-facility/archive reuse returns generic conflict in `test_ingestion_idempotency.py` |
| Absent optional DICOM issuer/description could fail with a parser lookup error | Check optional element presence, retain absent identity for manual review | Missing-optional-tag actual ingestion case in `test_ingestion_integrity.py` |
| Core list serialization assumed every clinical ServiceRequest had an encounter | Separate generic core fix uses the resource's facility when the encounter is absent and retains real facility permission enforcement | Core ServiceRequest tests plus unordered browser proof counts all requests for the authorized patient, including other/null encounters |
| Ordinary viewer routes could stream original DICOM without an explicit export workflow | Deny bare study/series/instance original retrieval; omit original-export Retrieve URLs from metadata; keep authorized metadata/frame/bulk routes | API and actual A/B ingress export-denial cases; two-tenant isolation compares actual frame SHA256 |
| Device CIDRs behind the preview proxy describe the immediate peer, not the original device | Public preview device runtime routes are denied; direct local protocol proof is explicitly scoped to its immediate peer. No client forwarded-IP header is trusted | Actual A/B ingress device-route denial in `preview_boundary.py`; production device ingress remains a separate deployment gate |

The separate deployment isolation test uses the same user UUID, patient UUID,
accession and DICOM identifiers in two real CARE processes/databases/archives.
Concurrent retrieval must return each archive's own byte hashes, while the other
deployment's JWT, viewer cookie and resource reference are rejected. See
`tests/security/care_tenant_isolation.py`. This is evidence for that deployment
profile; it is not evidence for shared-runtime database switching or tenant-aware
Celery reuse.

The formal browser journey uses actual CARE login and catalogue order APIs, then
UI upload, reconciliation, acquisition review, an OHIF canvas inside CARE, QC,
core report finalization and versioned amendment. It reads the original report
again to verify preservation. A transport-fault variant aborts one real source-link
request after the core draft is saved, then verifies explicit retry retains the
same report ID. The separate unordered browser journey verifies patient-only
reconciliation without creating a fake clinical order. Each run creates a new synthetic order and DICOM
UIDs; it does not reset prior clinical records. See
`tests/e2e/integrated_workflow.py` and its result/subject/screenshot artifacts.

These checks do not establish clinical accuracy, jurisdictional signature or
retention rules, certification, production network enforcement, long-term image
durability, complete equipment interoperability or the full benchmark matrix.
Upstream capability without executed evidence remains unvalidated for this build.
