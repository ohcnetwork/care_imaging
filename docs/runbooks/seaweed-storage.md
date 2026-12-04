# Maintained S3 provider: SeaweedFS local validation

The maintained-provider local profile uses upstream SeaweedFS 4.56, commit `604d3910123912cf3e0e4208b0bd38f117373fa7`, Apache-2.0. The official author-published image is pinned in `deploy/compose/archive-seaweed.yaml`. Upstream was independently observed unarchived and recently pushed on 2026-12-04. Repository maintenance, exact protocol compatibility, and production readiness are separate assessments.

Run from the repository root on the tested Linux/amd64 environment:

```sh
./scripts/storage/start.sh
```

This creates only this profile's resources: PostgreSQL 17.10 on loopback 5546, SeaweedFS S3 on loopback 9103, Orthanc A on 8048 and B on 8049. Each archive has its own database/owner role, Basic credential and S3 bucket credential. No anonymous identity is configured. SeaweedFS identity actions are restricted to the owning bucket; the administrative identity is never passed to Orthanc. Only S3 is published from SeaweedFS; its master/filer/volume/control ports stay inside the dedicated Docker network. No CARE host is restarted and no old archive is modified.

The startup command installs hash-locked storage proof dependencies, reuses or creates private credentials in `artifacts/seaweed/`, provisions the two databases/roles and buckets, and starts the archive processes. Runtime secrets are not committed. A validated profile contract for the local orchestrator is `scripts/storage/profile.json`; `production_ready` remains false.

Explicitly run the destructive-to-processes but non-deleting **test-profile** restart check before attaching a live runtime:

```sh
./scripts/storage/start.sh --verify
.venv/bin/python tests/security/archive_isolation.py --profile-dir artifacts/seaweed
```

`--verify` uploads only generated fixtures and restarts this profile's archives, PostgreSQL and SeaweedFS. It preserves every volume. Coordinate that test when CARE is using these endpoints. The source MinIO compatibility profile is historical lab evidence and is not the default maintained provider.

The executed storage check observed Orthanc 1.13.1, PostgreSQL index plugin 5.0, AWS S3 plugin 2.5.4 and DICOMweb 1.24. Each tenant stored the same patient/accession/study/series/SOP identifiers with different bytes. All 16 original hashes per tenant matched before and after backing-service and archive restart. Anonymous archive access returned 401, anonymous bucket access and cross-bucket credentials returned 403. Independent archive credential/metadata/frame/hash isolation tests passed five checks. Exact evidence is in `docs/evidence/seaweed-local.json` and `seaweed-isolation.json`.

## Bounded local capacity and observed recovery

The local server uses 16 MB volume segments and at most 64 volume slots (a nominal 1 GiB segment budget). This is a laboratory cap, not tenant sizing or a production storage recommendation. The default free-space watermark remains enabled. Monitor writable volume slots as well as filesystem bytes: SeaweedFS allocates separate bucket, metadata and log collections, so tiny object bytes can still exhaust a small slot count.

The original eight-slot test profile exhausted its slots after allocating seven volumes to tenant A and one to tenant B. A fresh edge C-STORE succeeded locally, but central admission timed out and returned 503 while SeaweedFS reported no writable volumes for metadata/log collections. CARE retained the original upload and the edge retained its original instance and retry state. Archive index health and reads continued to pass; those checks alone did not establish write readiness.

The coordinated recovery changed only `-volume.max=8` to `-volume.max=64` and recreated only the SeaweedFS container with its existing volume and configuration. CARE, Orthanc and PostgreSQL processes were not restarted. All 252 preexisting originals (236 A, 16 B; 28,243,662 bytes, including the reviewed 20 MiB case) had identical SHA256 and byte counts before and after. The exact timed-out original then reached a verified receipt using the same central ingestion, device key and queued source instance. Tenant B stayed unchanged; A added that one original. [Sanitized recovery evidence](../evidence/seaweed-capacity-recovery-local.json) preserves the failed observation and measured recovery separately.

A failed central ingestion does **not** automatically restart when an edge resends the same idempotency key. An authorized operator must use `POST /api/care_imaging/ingestions/{id}/retry/` after fixing the provider; the edge then resends the same original/key to retrieve its verified receipt. This tested recovery required that explicit operator step. It is not evidence of automatic storage-outage recovery. Do not delete the edge original or retained central spool to clear a capacity incident.

## Cloud VFS packaging exception

This Cloud daemon uses VFS, which amplified the upstream image's layers and nearly filled its workspace. `scripts/storage/flatten_cloud_image.py` is an optional, exact-source-only local workaround. It exports/imports an unused pristine image, preserves its filesystem/configuration/labels, verifies the `weed` binary SHA256 and runtime version, then removes only that unused source image layer chain. It does not change source code or a running service. The resulting immutable local image ID is recorded in `artifacts/seaweed/runtime-image.env` and `cloud-image.json`. Normal hosts use the original official digest. The observed local transform is included in the evidence so a claim about the source artifact cannot be confused with the Cloud runtime image ID.

Completed MinIO Go sources/licenses were retained in a verified compressed source archive before removing their uncompressed compilation cache. No global Docker prune or daemon reconfiguration was used.

## Synthetic fixture copy and audit

ADR 0006 records the plan and its narrow scope before execution. `scripts/storage/copy_synthetic.py` accepts only the exact task-owned old/new loopback profiles, verifies all source names contain SYNTHETIC, applies instance/count/byte limits, streams original instances through Orthanc REST, requires matching deterministic IDs and SHA256/size, refuses different-byte conflicts and rechecks a stable source inventory. It does not form S3 keys, query archive SQL tables, purge or modify any source image.

The executed copy preserved A's 86 source objects and B's 16 objects. A added 70 new target objects and reused 16 identical ones; B reused all 16. Every original hash and archive ID matched. All sources remained intact. Exact counts are in `docs/evidence/seaweed-synthetic-copy.json`; the private per-object manifest remains under ignored artifacts.

`audit_imaging_storage_copy` then used enforced read-only PostgreSQL transactions and CARE ORM to verify 65 A and 16 B clinical SOP receipts against actual target retrieval, including archive instance ID, study/series/SOP membership, original size and SHA256. Four A and one B available linked studies had consistent series/instance/receipt counts. Core clinical/User/Facility UUID sets and counts, plus study patient/facility/availability states, stayed unchanged. Quarantined data was not promoted. `docs/evidence/seaweed-care-audit.json` records the result and target endpoints without secrets.

Only the primary runtime owner may perform the coordinated task-owned demo cutover after these gates, revoking existing viewer grants and restarting both isolated CARE processes. This work is limited to generated fixtures created during the task. It is not approval for any real clinical archive migration. Retaining the old source archive is useful for inspection; do not blindly point back after new writes. A reverse switch requires a complete delta copy and the same reference/hash audit.

## Remaining gates

This one-node laboratory profile does not prove distributed SeaweedFS failure/recovery, encrypted transport/storage, key management, external-provider operations, object lock/legal hold, production backup/restore, RPO/RTO, HA or clinical durability. A single server/volume configuration is not a production deployment recommendation. The tested image prints an optional enterprise-edition advertisement; the tested open-source S3 path requires no commercial account or paid feature. Vulnerability/SBOM/notice review, hardened cluster enforcement and independent security/clinical assessment remain release work.

A later maintained-provider restore drill is documented in [seaweed-restore.md](seaweed-restore.md) and [its measured evidence](../evidence/seaweed-restore-local.json). That separate recovery point restored 113 original objects and 84 receipts into new lab resources while tenant B remained unchanged; it does not replace the earlier copy/audit observations or establish a production RPO/RTO.
