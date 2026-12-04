# Historical lab PostgreSQL / MinIO archive validation

**Lab only:** independent upstream repository review found MinIO archived as of 2026-04-24. This historical compatibility profile is not a maintained-provider selection for shipping CARE Imaging. Do not deploy it clinically or promote its image as the supported default. A separately pinned maintained S3 provider must pass the same storage/isolation/restart checks. Existing synthetic results remain evidence for this exact archived source snapshot.

This local synthetic profile tests the archive storage choice against actual components. It is not a production chart or a claim of enterprise hardening. CARE clinical databases, existing plugins and the M0 volume are untouched.

From the repository root on the tested Linux/amd64 environment:

```sh
./scripts/enterprise/start.sh
```

The first build downloads a SHA256-verified upstream Go 1.24.8 toolchain and compiles official MinIO and mc source modules pinned to exact commits. This is necessary because current upstream community releases instruct container users to build from source; the investigated official image repositories and archived binary endpoints were unavailable. No third-party MinIO repackaging is used. A scratch image contains only the static server binary and an owned data directory; it runs as UID/GID 65532. The source commit, Go module metadata, Go module checksum and binary SHA256 are recorded in ignored `artifacts/enterprise/source-build.json`. This pinned source snapshot is not a completed current vulnerability, license or supportability assessment.

The profile starts PostgreSQL 17.10 and two independent upstream Orthanc processes. Each archive has a separate PostgreSQL database/owner role, Basic identity, S3 bucket and S3 identity. One physical PostgreSQL cluster and one MinIO server are shared. S3 policies grant only the owning bucket. PostgreSQL removes public database CONNECT privileges. No imaging credentials are committed. Generated runtime material stays in mode-0700 `artifacts/enterprise/`; credentials are mode 0600. The SQL provisioning file is mode 0644 beneath that private directory so the container's PostgreSQL user can read it. No generated credential is written into a container image.

Host ports bind to loopback: archive A 8043, archive B 8044, PostgreSQL 5545 and MinIO S3 9102. No MinIO console port is published. The archive's DICOM listener and Explorer UI are disabled. Only DICOMweb, PostgreSQL index and AWS S3 storage libraries are loaded. Orthanc owns its object namespace; application code does not form object keys or query archive SQL tables.

The profile uses a dedicated Docker bridge, HTTP and database TLS disabled on local component links. It does not establish namespace/network policy isolation, encryption at rest, TLS, key management, secret-manager integration, release signing, a vulnerability-cleared SBOM, HA, backups, disaster recovery, legal holds, purge safety, RPO/RTO or SLOs. PostgreSQL and S3 success alone do not demonstrate Storage Commitment. The source-built MinIO binary includes its upstream AGPL obligations, retained separately from new CARE-owned code. Production distribution requires review of all upstream artifacts and notices.

The executable storage probe uploads two generated 16-instance CT stacks. Patient identifier, accession, study, series and SOP UIDs collide across archives, while the bytes differ. It asserts each archive reports the PostgreSQL index and AWS S3 backend, verifies original WADO hashes, restarts the archive processes and backing services while retaining their volumes, then verifies every hash again. It also checks that an owning S3 identity can stat its own bucket and gets AccessDenied for the other bucket. The independent security probe verifies colliding identifiers, per-archive hashes, wrong-archive credentials and anonymous metadata/frame/admin denials. Those tests do not replace CARE policy enforcement or isolation tests through CARE requests and workers.

Results are generated under `artifacts/enterprise/storage-proof.json` and `security-isolation.json`. Any failed assertion is a failed gate; do not infer success from container startup or a successful POST alone.

To stop only this profile without deleting volumes:

```sh
env -u DOCKER_HOST -u DOCKER_CONTEXT -u DOCKER_TLS -u DOCKER_TLS_VERIFY -u DOCKER_CERT_PATH \
  docker --host=unix:///var/run/docker.sock compose -f deploy/compose/archive-enterprise.yaml stop
```

There is no destructive cleanup command in the validation workflow. The initial profile does not include cross-tenant image exchange. AWS itself has not been tested by a MinIO-compatible endpoint test.
