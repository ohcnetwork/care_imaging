# ADR 0006 — Validate maintained S3 storage and copy task-owned synthetic fixtures

Status: validation plan, 2026-12-04. No production deployment or clinical migration is authorized by this ADR.

Independent repository inspection found upstream MinIO archived. The earlier exact-source MinIO result remains historical compatibility evidence. It is not the shipping provider. SeaweedFS is an S3-compatible storage provider for the existing Orthanc archive adapter, not a second PACS/backend implementation.

The candidate is upstream `seaweedfs/seaweedfs` release 4.56, commit `604d3910123912cf3e0e4208b0bd38f117373fa7`, Apache-2.0, official author-published `chrislusf/seaweedfs:4.56@sha256:01e431db4f26c46be5c9a038e52931e7a067066b4d1fa3cbf08f720481f8466d`. The upstream repository was observed unarchived and pushed on 2026-12-04. This maintenance observation is separate from vulnerability, clinical and operational validation.

The local plan uses separate resources: SeaweedFS S3 9103, a new PostgreSQL cluster 5546, independent A/B databases/roles/buckets/credentials, and upstream Orthanc processes 8048/8049. Existing CARE databases, archives 8043/8044, MinIO volumes and restore lab remain unchanged. Validate real Orthanc PostgreSQL/S3 selection, original DICOM SHA256s, anonymous and cross-bucket denial, colliding UIDs with different bytes, and original retrieval after restart. No provider is selected for shipping from container startup alone.

After those tests pass, copying is permitted only for mathematical/synthetic DICOM objects created during this task. Source and destination must match the exact configured synthetic loopback profiles. Every source object's PatientName must contain SYNTHETIC (case-insensitive), its metadata must parse, and object size/count limits apply. Any non-synthetic object, unexpected archive identity/version, changed source inventory or checksum conflict aborts the copy. Application code must not construct S3 keys or access archive SQL tables.

Copy through official Orthanc REST retrieval/store only, stream one bounded instance at a time, compute/check original hashes, verify deterministic archive instance IDs and destination read-back hashes, and leave every source object intact. Existing same-UID destination objects must match exactly; never overwrite a conflict. Re-list the source and require a stable complete snapshot. Save a private manifest and sanitized counts/results. Then compare every CARE SOPReceipt's archive instance ID/checksum through CARE ORM plus authorized Orthanc API retrieval before any demo endpoint change.

The primary agent, after review of all results, may coordinate revocation of viewer grants and a batch restart of the task-owned synthetic CARE runtimes to point logical archives orthanc-a/b to the new endpoints. This worker must not change active CARE runtime configuration. No existing user clinical data is involved or moved. Old synthetic source archives remain available for inspection/rollback. A real clinical archive migration requires a separate approved plan.

Results, production durability/HA limitations and the final selection will be appended after execution. TLS, encryption, distributed failure, backup/restore on the selected provider and independent review remain separate gates.

## Executed result

Status: validated-local, production_ready=false. The maintained SeaweedFS profile passed real original-byte, restart and bucket/archive isolation checks. All 16 colliding-UID/different-byte fixture hashes per tenant survived archive, PostgreSQL and provider restart. Independent archive security tests passed five checks. The Cloud image required a documented lossless VFS flattening; its upstream binary hash/version was preserved and the local immutable image ID recorded separately.

The guarded synthetic copy preserved every source and copied/reused A86/B16 objects with exact hashes and deterministic IDs. A read-only CARE ORM/target audit then verified A65/B16 clinical receipts, A4/B1 available linked-study counts and unchanged clinical UUID/quarantine states. No active CARE process was changed by the copy worker. Evidence: `docs/evidence/seaweed-local.json`, `seaweed-isolation.json`, `seaweed-synthetic-copy.json` and `seaweed-care-audit.json`.

SeaweedFS is the validated maintained-provider default for this local implementation. This changes storage behind the single Orthanc backend; it does not introduce a second archive adapter or authorize a clinical migration. A production provider topology and its durability/security/restore evidence remain separate gates.
