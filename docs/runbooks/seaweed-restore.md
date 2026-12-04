# Maintained-provider backup and isolated restore

This synthetic drill was executed on 2026-12-05 IST (raw artifact timestamps use
UTC) against the active SeaweedFS profile. It supplements the historical MinIO
[restore drill](restore.md). It does not establish a production RPO/RTO, an online
snapshot method, or clinical readiness.

The [sanitized result](../evidence/seaweed-restore-local.json) is derived from the
retained execution artifacts.

The accepted recovery point restored **113 complete original DICOM objects** and
**84 durable receipts**, with exact CARE ORM equality for 11 orders, 7 studies,
5 order links and 5 report links. Tenant B's 16 original hashes and web process
identity remained unchanged. A resumed before encryption and restore began.

| Executed check | Observed result |
| --- | --- |
| A-only quiescent capture, including resumption/readiness checks | 17.736 seconds |
| Authenticated encrypted bundle | 6,960,333 bytes; AES-256-GCM |
| Altered ciphertext | Rejected by OpenSSL authentication |
| New-resource restore, startup and verification | 37.071 seconds |
| Original DICOM/index membership | 113/113 SHA256 values equal |
| CARE receipts matched to restored originals | 84/84 |
| Restored roles/credentials denied source resources | Eight explicit permission denials |
| Source B during capture and restore | 16/16 unchanged; process never restarted |

These are measurements of this small generated dataset on this Cloud instance,
not large-archive performance estimates. The 113 objects include extra synthetic
benchmark data not represented by a finalized clinical receipt. Restoring only
the 84 receipts would have missed part of the archive.

## Source and isolation boundary

The helper [seaweed_restore.py](../../scripts/operations/seaweed_restore.py) only
accepts the active `seaweed` marker, `provider=seaweedfs`, and the fixed isolated
source archive URLs `127.0.0.1:8048` and `127.0.0.1:8049`. Before stopping anything,
it checks every original's synthetic provenance. Clinical identity/link evidence
is read through the CARE ORM in a read-only transaction during quiescence.

The operator stops only tracked CARE A web and archive A, then captures:

1. Complete A CARE database using native `pg_dump --format=custom`.
2. Complete A Orthanc PostgreSQL index using the same native database tool.
3. The **entire opaque A bucket** using official AWS CLI `s3 sync`.
4. A archive configuration, pinned component versions, original hashes and
   read-only CARE ORM evidence.

The helper does not query archive SQL tables, interpret object names, select only
objects known to CARE, or apply object expiration. Restore uses complete native
`pg_restore --no-owner --no-acl --role=NEW_ROLE` and whole-namespace `s3 sync`.

Fresh random identifiers and credentials were generated for the restored CARE
database/role, archive index database/role, bucket, S3 identities and Orthanc
identity. Positive access to each restored database and bucket succeeded. The
restored clinical role was denied both source clinical databases, its index role
was denied both source archive databases, and its S3 identity was denied both
source bucket names at both the source and restored endpoints (403 responses).
Those are the eight tested denials, not a claim of complete network isolation.

## Coordinate every writer before capture

Hold all A writes, including web, workers, outbox/import jobs, benchmark helpers,
edge transfers and administrative tools. The executed lab had no independent A
worker running. The helper stops the tracked web process; it does not discover
or fence every possible future writer automatically. B must remain available.

An initial candidate exposed a real race: the preflight inventory contained 110
objects, but three benchmark objects arrived during the preflight/quiesce gap.
That candidate was rejected, retained under
`artifacts/seaweed-restore-lab/rejected-prequiesce-candidate-4bd1b6c4/`, and **never
used for encryption or restore**. The accepted capture was repeated after all
writers acknowledged the hold. Its authoritative inventory was taken **after web
A stopped**, followed by a second full hash poll one second later. Only equal
polls permit the archive stop and backup. Coordination remains necessary; two
stable polls are not a replacement for fencing untrusted writers.

A second preflight refusal found performance phantom names without the word
`Synthetic`. No service had been stopped. The guard was extended narrowly: those
objects must match a retained generated Part 10 file by SOP UID and full SHA256,
with its known synthetic issuer, description and 512x512 geometry. No unknown
input was relabelled or bypassed. Source rows and partial benchmark uploads were
preserved.

## Pins and local environment

- CARE at capture: `04a1eb4939eaba0fdc178033f2aec81d61446375`.
- Orthanc/plugins:
  `jodogne/orthanc-plugins:1.13.1@sha256:fcce4cfa93f6e98da82457a43c70b580b3ae6d07e9bbbcb837aee656309e03fa`.
- Provider:
  `chrislusf/seaweedfs:4.56@sha256:01e431db4f26c46be5c9a038e52931e7a067066b4d1fa3cbf08f720481f8466d`.
- AWS CLI `1.46.3`, botocore `1.43.62`, invoked as
  `uvx --from awscli==1.46.3 aws`.

On this Cloud's VFS Docker storage, the verified flattened local provider image
`sha256:4b117f61950b9eae4ae3d8ed323f256739ddbdc2280e39cc5bcf54c91b197286`
was used to avoid repeated expansion of upstream layers. Its upstream manifest
and matching binary verification are retained in
`artifacts/seaweed/cloud-image.json`; the regular profile uses the original
official digest. This is a local filesystem-equivalent artifact, not a separate
upstream release.

The source endpoints are A archive 8048, B archive 8049, archive PostgreSQL 5546
and source S3 9103. The fresh restore archive uses private loopback 8050 and its
fresh store uses 9104. Existing MinIO restore lab 8047 was not changed. Source
secrets remain under ignored `artifacts/seaweed/`; never print or commit them.

## Reproduce a new recovery point

Run from `/workspace/care_imaging` with the synthetic host and maintained storage
profile prepared. Use an unused private artifact directory and free ports 8050
and 9104. The helper refuses to overwrite an existing snapshot, encryption result
or restored resources. Check free capacity first; this Cloud's VFS needs about
2.5 GiB for the two additional running container layers, beyond data and backup
space. No source tenant cleanup is part of the procedure.

```sh
export CARE_IMAGING_SWRESTORE_LAB_DIR="$PWD/artifacts/seaweed-restore-lab-next"

# Only during the coordinated A no-writers window. A resumes in finally.
/workspace/integration/care/.venv/bin/python scripts/operations/seaweed_restore.py snapshot

# A has resumed; these operate on backup/new lab resources.
/workspace/integration/care/.venv/bin/python scripts/operations/seaweed_restore.py encrypt
/workspace/integration/care/.venv/bin/python scripts/operations/seaweed_restore.py restore
/workspace/integration/care/.venv/bin/python scripts/operations/seaweed_restore.py verify
```

The snapshot helper verifies B hashes and tracked process start ticks, and checks
A readiness after restart with `CARE_IMAGING_ARCHIVE_PROFILE=seaweed`. Do not
substitute the historical `enterprise` profile when resuming the active host.
No credentials, object keys, payloads or patient names are logged by its command
recorder; failures retain private stderr for operator diagnosis.

The encryption phase uses the existing OpenSSL helper: a tar stream enters CMS
AuthEnvelopedData DER with AES-256-GCM and an encrypted RSA-3072 recipient key.
It performs actual authenticated decryption and rejects modified ciphertext.
The accepted plaintext capture is removed after that check; the extracted
restore verification staging is currently retained under the private lab
directory. The rejected candidate also remains private for failure review.

## Retained result and compute availability

The successful result is retained under `artifacts/seaweed-restore-lab/`:

- `snapshot-result.json`, `backup-manifest.json`, `restore-result.json` and
  `restore-isolation.json`: measured evidence.
- `commands.jsonl`: sanitized operation names, actual exit codes and timings.
- `tenant-a-backup.cms`: encrypted recovery bundle with SHA256 in the manifest.
- `backup-private.pem`, `backup-cert.pem`, `backup-passphrase`: private lab key
  material, separate files from ciphertext under the same development account.
- `lab-secrets.json`, `lab-s3.json`, `lab-archive.json`: retained new identities
  and configuration, mode 0600.
- `lab-container-state.json`: current compute state and retained volume names.
- `lab-recreate.sh`: exact Docker command vectors from the successful restore,
  using retained image IDs, configurations and named data volumes. It contains
  no credential literals, checks volumes/images exist and refuses colliding
  container names. Shell syntax validation passed.

After the successful proof, only the **two new restore compute containers** were
stopped and removed with explicit internal approval to recover Cloud disk space
(674 MiB to 3.2 GiB free). The source containers were untouched. Restored
databases, roles, both volumes, encrypted bundle and all evidence remain.
**The restored archive/store are currently stopped**, so port 8050 is not an
available preview. No image, volume or database was removed, and no prune ran.

Once capacity permits, review and run the retained recreation commands:

```sh
unset CARE_IMAGING_SWRESTORE_LAB_DIR
bash artifacts/seaweed-restore-lab/lab-recreate.sh
# After restored services are ready:
/workspace/integration/care/.venv/bin/python scripts/operations/seaweed_restore.py verify
```

The emitted commands are the same container creation vectors that ran during
the proof. A second container recreation was deliberately not executed under
the disk limit; it must not be reported as a second restore. It reuses the
existing restored data and does not replay `restore`, create new databases or
copy anything from the current source tenant.

## Remaining limits

This is a coordinated offline operator snapshot for generated data, not a
production backup controller, a crash-consistency/failover proof, an independent
cluster loss exercise, or a replacement CARE web-tier recovery. Application
configuration/signing keys and managed key custody require their own recovery
plan. Production requires off-host key separation, encrypted transport/storage,
backup retention/access controls and repeated restore drills.

The source bucket is unversioned; whole current-object sync does not establish
preservation of versions, delete markers, object locks, legal holds or provider
policy metadata. AWS, multi-terabyte archives, regional recovery, hardware
failure and proposed production RPO/RTO remain untested. Never apply blind S3
expiration to live Orthanc objects.
