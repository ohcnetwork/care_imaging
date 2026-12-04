# ADR 0005: Preserve the lab result; require a maintained object-store profile

Status: accepted constraint; maintained replacement validated locally in [ADR 0006](0006-synthetic-maintained-storage-validation.md).
Date: 2026-12-05 (Asia/Kolkata).

The local PostgreSQL/S3 and encrypted-restore proofs used an exact official
MinIO source build because upstream community container binaries were unavailable.
Those executed results remain valid for that specific synthetic lab artifact.

A subsequent check of the public GitHub repository metadata established that
`minio/minio` is archived (`archived: true`, last push
`2026-04-24T17:54:39Z`). Source:
<https://api.github.com/repos/minio/minio>, inspected on 2026-12-04 UTC.
The pinned source is therefore not a maintained object-store shipping baseline.
Do not describe its successful protocol/restore tests as release approval.

Keep the existing local fixture and evidence reproducible. Validate a maintained
official S3-compatible provider, initially SeaweedFS or Garage, using distinct
synthetic resources. This changes only the storage provider, not the archive
interface: Orthanc remains the sole supported image archive and manages its
object namespace. AWS remains untested without a separately authorized account.

The replacement must pass real two-bucket credential denial, identical-UID and
different-byte separation, original-byte retrieval and restart/recovery checks.
Its source/image/license must be pinned and documented. Do not migrate existing
clinical data, overwrite the MinIO fixture, silently change provider behavior,
or claim production durability from these small tests. Current MinIO Compose
and source-build helpers are historical synthetic lab tools only.
