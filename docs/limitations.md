# Current limitations and rollout gates

This describes the local implementation. Historical M0 documents retain findings
at that time; current patches and executed tests supersede their resolved gates.

## Clinical scope

- The accepted input profile is generated single-frame uncompressed Explicit VR
  Little Endian, 16-bit MONOCHROME2 CT. MR, CR/DX, US, compressed/multiframe/color
  and SR/SEG/PR are not validated profiles and are rejected at ingestion.
- CT stack/MPR checks use actual frame hashes, geometry and known voxels. They
  are not diagnostic validation, a clinical calibration/orientation review,
  equipment conformance or certification. MPR requires uniform geometry and
  a decoded volume at most 128 MiB.
- Annotations are temporary. Persisted measurements, key-image interpretation
  provenance, governed priors comparison and export require further validated
  formats/workflows. No temporary drawing is represented as saved report content.
- Core finalization preserves actor/time and report content/source provenance.
  It is not a cryptographic signature or jurisdiction-specific signing policy.
  Critical findings acknowledgment/communication policy requires clinical owners;
  no notification is represented as acknowledged.
- Unordered studies support explicit patient reconciliation and actual CARE
  patient/facility authorization. Core reports still require a real clinical order.
- Compatibility is the pinned host snapshots plus exact reviewed patch trees.
  A released CARE/FE pair and all third-party/disabled/multiple-plugin browser
  combinations have not been established.

## Isolation and security

- Separate CARE processes, databases, signing keys and archives are tested with
  colliding identifiers. Shared-runtime database switching/workers are unsupported.
- Local processes share a development OS account and Redis logical databases.
  Production needs distinct service identities/secret access, Redis/broker
  credentials and enforced network policies. Namespaces alone are insufficient.
- Grant revocation blocks new image requests; an already authorized stream is
  bounded by ingress timeouts and client cancellation. Independent penetration
  testing remains necessary.
- Browser ingress denies edge runtime routes. Real device identity requires a
  dedicated trusted TLS/mTLS ingress; a proxy's loopback address is not modality
  IP authentication.

## Archive and operations

- SeaweedFS tests establish local compatibility/isolation/restart behavior for
  small synthetic workloads. AWS, HA, production key/encryption policy, residency
  and long-term clinical durability remain unvalidated. Archived MinIO builds
  are historical lab fixtures only.
- Archive health currently checks authenticated Orthanc reachability, not free
  provider volume slots or successful new writes. The final lab capacity failure
  demonstrated this distinction. Production capacity monitoring, alerts and
  admission/readiness policy remain required; a green reachability result does
  not establish write capacity or durability.
- The encrypted consistent restore drill proves its exact captured synthetic
  snapshot/storage profile: current SeaweedFS restored 113 original hashes,
  84 receipts and the captured clinical links into new resources, while tenant B
  stayed unchanged. It does not prove universal provider equivalence, cluster
  loss recovery or production RPO/RTO. Independently restore the selected
  production deployment before rollout.
- Archive/hide and holds are non-destructive. Retention, privileged purge, object
  locks and backup interaction require approved policy and recovery tests. There
  is no raw archive administration proxy.
- Edge protocol proofs cover declared Linux simulator roles. DICOM TLS, spool
  encryption, representative hardware, signed platform installers, Windows and
  supervised downtime remain gates. Upstream Orthanc's different-byte duplicate
  SOP acknowledgment needs a received-instance conflict filter for complete
  modality custody; central manual ingestion rejects such conflicts.
- A failed central ingestion remains failed under the same idempotency key.
  The edge retains its original and queue entry, but this case requires an
  authorized operator retry before the same device transfer receives a verified
  receipt. Automatic edge backoff is not automatic central readmission.
- Helm checks validate templates, not Kubernetes/CNI enforcement, non-root image
  operation, capacity or production upgrades. The chart rejects production mode.
- The Cloud API uses Django's development server behind a user-owned ingress.
  Production application/worker/TLS/secret/monitoring deployment needs validation.
  The full clean-machine setup command has not been independently executed.

## Release and performance

Benchmarks apply only to their saved workload, hardware, network and dependency
snapshot. The generated 544 KB and 20 MiB CT cases completed at one and ten
concurrent browser contexts. The larger ten-viewer case exceeded the initial
6 GiB summed-Chrome-RSS guard; the separately declared 8 GiB run passed, peaking
at 6.59 GiB summed RSS. Contexts share a software-rendered browser on loopback;
this is not ten physical clinical workstations. The proposed 300 MB/1 GB, WAN,
concurrent-ingest, cost and availability targets remain unmeasured.

Dependency scans and component SBOMs are point-in-time evidence. Complete container
and codec inventories, license/source obligations, signed artifacts, update/rollback
and external security review remain release gates. Clinical sign-off, operational
ownership, retention/residency and jurisdictional assessments require stakeholders.
No live clinical deployment, certification or production SLO is claimed.

All performed archive/database/backup/restore/copy operations used isolated,
task-generated fixtures. Existing user clinical data and plugins remain untouched.
Source-repository publication was authorized separately from the local build.
No production system was deployed and no existing clinical data was migrated.
