# Limitations and gates

This is M0 discovery and a synthetic interoperability harness. It is not an
enterprise medical imaging implementation, certified device, clinical validation,
or proof of DICOM/IHE conformance. No production deployment or external publication
has occurred. No existing plugins, host source, records or data were migrated.

## Blocking M1 expansion

1. **Released compatibility:** inspected current CARE/FE SHAs and release candidates
   are recorded, but no released pair was installed, disabled, migrated or tested.
   FE release/develop routing contracts differ. Choose and test a real baseline.
2. **Tenant security:** no verified shared-runtime tenant resolver/DB router/worker
   context. Separate deployments are the initial design, not yet a proven
   two-tenant clinical installation. Identical-ID concurrent isolation tests,
   wrong-origin token tests and infrastructure credential denial remain required.
3. **Clinical report integrity:** current backend characterization permits saving
   changed final content when ordinary write authorization succeeds. It is a
   method-level observation with infrastructure doubles, not a live API exploit
   claim. Run the supplied proposed host regression in isolated CARE; implement
   and review immutable final/versioned amendment and signature semantics in core.
4. **Order lifecycle integration:** no demonstrated durable transactional order
   event contract. Decide core hook/outbox or tested post-commit signals with
   reconciliation; test rollback, concurrency, missed events and replay.
5. **UI integration:** no report-independent order action slot established on the
   released host. Review generic FE proposal and test disabled/multiple plugins,
   keyboard navigation and locale. Remote reuse of host UI primitives needs proof.
6. **Viewer distribution:** recent OHIF declares an AI dependency. The older pinned
   upstream image used for M0 has no such declared package in inspected source,
   but is not an approved shipping baseline. Perform full transitive SBOM,
   vulnerability/maintenance and no-AI dependency review; select a maintainable
   upstream build before M1 distribution.

## Runtime proof limits

The proof uses newly generated monochrome CT pixels and local SQLite/filesystem
archive storage. It has no CARE patient/order/report linkage, authorization,
viewer-session issuer or production gateway. The static study allowlist and local
credentials are test harness controls. Do not reuse this proxy for clinical data.
No cloud/edge port or public archive is provisioned; only loopback HTTP ports are
published locally. The dedicated Docker bridge does not enforce egress restrictions;
the browser probe blocks external requests and records three CSP-blocked optional
Google font attempts from the prebuilt viewer. No PostgreSQL/S3 provider, duplicate conflict policy, ingest
custody guarantees, crash recovery or backup/restore has been verified by this demo.

Compressed syntaxes, multiframe, MR/US/CR/DX, MPR geometry, calibrated measurement,
SR/SEG/PR, priors, hanging protocols, incomplete-acquisition handling and annotations
are unvalidated. A successful CT render cannot establish diagnostic accuracy or
performance targets. Any measured test values apply only to the documented tiny
synthetic workload and environment.

The future DICOMweb gateway's session authorization, instance membership,
BulkDataURI rewrite, range/multipart semantics, revocation, CSRF/CORS/CSP,
stream cancellation, audit and bounded memory are not implemented. Neither are
manual clinical import/reconciliation, clinical models/migrations, workflow gates,
scheduling, accession policy, retention/legal hold/purge or export controls.

## Operational and release work remains

No MWL/C-STORE/Storage Commitment/MPPS/edge device support is claimed. Linux and
Windows agent packaging are unimplemented. No Helm, provisioning, tenant lifecycle,
network policy enforcement, TLS, encryption, key rotation, S3 durability, independent
restore, on-prem/air-gap installation, SLO, cost benchmark or load test is proven.
No signed artifact, complete distribution SBOM, security scan, independent security
review or clinical stakeholder validation has been completed. Licensing notes are
engineering inventory, not final distribution approval. Retention, residency,
signature/critical findings policies and equipment/provider requirements require
clinical/operational decisions and evidence.
