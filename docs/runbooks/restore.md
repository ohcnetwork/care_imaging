# Quiescent single-tenant backup and isolated restore drill

**Executed synthetic lab evidence, 2026-12-04 UTC.** This is an operator recovery
drill for the validated PostgreSQL-index / MinIO S3 profile, not a production
backup service, continuous replication implementation, or production RPO/RTO SLO.

After the maintained-provider cutover, `snapshot.py` refuses to run against the
active Seaweed profile. Combining a current CARE database with the historical
MinIO index/bucket would be inconsistent. The refusal was executed and recorded
in `artifacts/restore-lab/provider-guard.log` before any process was stopped or
snapshot staging was created. The original encrypted backup/lab restore remains
available. The current provider now has its separately executed
[SeaweedFS restore drill](seaweed-restore.md); a production capture still needs
validation of its selected deployment and custody policy.

## What was actually proved

Tenant A CARE web and Orthanc were stopped cleanly while no ingestion, fixture
repair, worker or outbox job was writing. The operator captured its complete
clinical database, complete Orthanc index database and **entire opaque S3
bucket** at that quiescent point, then resumed A. Tenant B stayed running.
No archive table or application object key was queried or interpreted: database
backups used native `pg_dump`/`pg_restore`, and bucket copies used official
`mc mirror` over the complete bucket namespace.

The backup was streamed into standard OpenSSL CMS AuthEnvelopedData using
AES-256-GCM and an encrypted RSA-3072 recipient key. Authentication/decryption
succeeded; an altered ciphertext was rejected. Temporary plaintext snapshot,
decrypted tar and extracted recovery staging were removed after verification.
Source tenant storage was never overwritten or purged.

The restore created fresh clinical/index databases and non-superuser roles, a
fresh S3 bucket with a bucket-specific identity/policy, and a new private Orthanc
on `127.0.0.1:8047`, using the exact validated Orthanc/plugin image digest.
All source data was restored into these new resources. Source A/B credentials
were not reused as restored service identities.

| Observed measurement | Result |
| --- | --- |
| Quiescent capture through starting A again | 7.345 seconds |
| Authenticated encrypted backup size | 1,794,333 bytes |
| Isolated restore/provision/start/verification | 18.234 seconds |
| Restored DICOM instances | 16; every SHA256 equals quiescent source |
| Clinical records compared through CARE ORM | 6 orders, 1 study, 1 order link, 1 report link |
| Durable receipts checked against restored DICOM bytes | 16 / 16 |
| Tenant B archive | All 16 hashes unchanged; remained running throughout drill |
| Restored role/identity access to source A/B resources | Six explicit permission denials: clinical DBs, index DBs, buckets |

These timings cover a small local synthetic dataset. They are not workload
benchmarks or a promise that a large clinical archive can be restored this fast.
The snapshot represents its recorded recovery point; later authorized activity
in source A is intentionally absent from that point-in-time restore.

## Required preparation and coordination

- Use only the isolated synthetic integration profile and its generated
  `artifacts/enterprise/secrets.json`. Existing deployments/data are outside the
  scripts' scope. Docker access is operator privilege, not application privilege.
- Obtain a stable window from whoever runs tests or ingestion. Stop every A
  writer before capture, including web, workers, edge transfers and administrative
  scripts. This executed drill had no A workers/importers running; the script
  directly stops the tracked A web PID and the A archive container. It does not
  pretend to discover every possible future writer automatically.
- Tenant B must remain running. Record B instance hashes before and after the
  snapshot and restore through Orthanc REST.
- Check free disk and an unused private restore port. Use a fresh output
  directory for each drill; the scripts refuse to mix/overwrite completed drills.
- Back up configuration versions and secret references with the same recovery
  point. The encrypted bundle contains only A archive configuration and A archive,
  index and bucket credentials; no B secret backup is included. The source CARE
  commit is recorded. A production recovery must also recover its managed CARE
  configuration/signing keys and rotate/revoke sessions according to policy;
  this lab verifies ORM data and does not launch a replacement clinical web tier.

## Executable commands

Run from the repository after the synthetic host and enterprise archive profiles
have been prepared. The real host Python environment contains the pinned SDKs.
The source-code helpers record sanitized operation names, exit codes and timings
without printing credentials, payloads or object keys.

```sh
# Set these only when repeating the drill in a new private artifact directory.
export CARE_IMAGING_RESTORE_LAB_DIR="$PWD/artifacts/restore-lab-next"
export CARE_IMAGING_RESTORE_PORT=8048

# Run only during the coordinated no-writers window. A resumes in finally.
../integration/care/.venv/bin/python scripts/operations/snapshot.py

# A is already resumed; subsequent work touches backup/lab resources only.
../integration/care/.venv/bin/python scripts/operations/encrypt_backup.py
../integration/care/.venv/bin/python scripts/operations/restore_lab.py
../integration/care/.venv/bin/python scripts/operations/verify_isolation.py
```

The effective native operations, implemented in the scripts, are:

```sh
docker --host=unix:///var/run/docker.sock stop --time 30 care-imaging-enterprise-archive-a-1
docker --host=unix:///var/run/docker.sock exec care-imaging-host-db-1 \
  pg_dump -U care_imaging --format=custom --no-owner --no-acl care_imaging
docker --host=unix:///var/run/docker.sock exec care-imaging-enterprise-postgres-1 \
  pg_dump -U imaging_admin --format=custom --no-owner --no-acl imaging_a
artifacts/enterprise/bin/mc --config-dir artifacts/enterprise/mc-config \
  mirror root/imaging-a PRIVATE_STAGING/opaque-bucket
docker --host=unix:///var/run/docker.sock start care-imaging-enterprise-archive-a-1
CARE_IMAGING_ARCHIVE_PROFILE=enterprise bash scripts/host_start.sh

# tar content is streamed to this command; recipient key is a separate file.
openssl cms -encrypt -aes-256-gcm -binary -stream -outform DER \
  -recip PRIVATE_CERTIFICATE -out PRIVATE_CIPHERTEXT
openssl cms -decrypt -binary -inform DER -in PRIVATE_CIPHERTEXT \
  -recip PRIVATE_CERTIFICATE -inkey PRIVATE_ENCRYPTED_KEY \
  -passin file:PRIVATE_PASSPHRASE -out PRIVATE_RECOVERY_TAR
```

Restore uses `pg_restore --no-owner --no-acl --exit-on-error --role=NEW_ROLE`
into new databases and native `mc mirror` into a **new** bucket. New names and
credentials are generated, never derived by editing source tables/object keys.
CARE ORM compares the restored orders, study summaries, patient/facility
references, order/report links and durable receipt checksums with the bundle's
read-only evidence. Orthanc REST retrieves every restored Part 10 object and
computes streaming SHA256. The original B archive is checked again afterward.

## Evidence and retained lab

The executed run used the default `artifacts/restore-lab/` directory:

- `snapshot-result.json`: capture/resume and B continuity result.
- `backup-manifest.json`: ciphertext checksum/size, algorithm and tamper rejection.
- `commands.jsonl`: actual sanitized operation exit codes and elapsed times.
- `restore-result.json`: verified DICOM/clinical/receipt counts and new resource names.
- `restore-isolation.json`: source-resource access denials for the restored identities.
- `tenant-a-backup.cms`: encrypted backup, retained for review/recovery practice.
- `backup-private.pem`, `backup-cert.pem`, `backup-passphrase`: private lab key
  material. It remains outside the ciphertext and is never committed or printed.
- `lab-secrets.json`, `lab-archive.json`: retained lab credentials/configuration.

The new lab databases, bucket, role and private archive are deliberately retained.
No cleanup command targets source tenants. Before removing lab resources, inspect
their generated names in `restore-result.json`; never substitute source A/B names.

## Limits before production use

The lab's key and passphrase are separate private files under the same development
OS account. Production requires managed off-host key custody, access logging,
encrypted backup transport/storage, backup retention, loss-of-key recovery,
restore authorization and regular drills. This proof does not establish those
operational controls or restore the separate key manager itself.

The demonstrated bucket is unversioned. This current-object mirror does not
prove preservation of historical object versions, delete markers, object lock or
legal-hold metadata. Test provider-native snapshot/versioning/lock behavior before
using those policies; never add blind expiration to archive-managed objects.
AWS was not tested. This is not an online crash-consistent snapshot, active-active
archive failover test, or a multi-terabyte recovery exercise. It does not establish
the proposed 15-minute RPO or 4-hour RTO, clinical validation or certification.
