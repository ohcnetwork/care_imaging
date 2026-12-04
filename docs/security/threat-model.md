# M0 threat model and security gate

Status: proposed controls, 2026-12-04. This document is a design, not evidence that the controls exist. The synthetic archive/viewer proof deliberately has no clinical authorization contract and must never receive patient data or become a clinical deployment.

## Assets and evidence boundary

Protect DICOM pixels and metadata, clinical identities and reports, tenant archive credentials, edge credentials, viewer sessions, audit evidence and archive custody records. DICOM UIDs, accession numbers and external patient identifiers are identifiers, never secrets or authorization grants.

Host discovery is pinned in [backend discovery](../discovery/backend.md) and [frontend discovery](../discovery/frontend.md). At the inspected backend SHA `cdc603dd0fef1d3e8977fcad92c8e888fe20c1f0`, the source establishes plugin mounting and CARE authentication/authorization integrations; it does not establish a tenant resolver, database router or worker tenant lifecycle. Consequently M1 must start with separately configured CARE web/worker/cache/archive processes per tenant, with isolated clinical databases. Shared-runtime database switching is out of scope until a core contract and concurrency tests prove it.

## Data flows and trust boundaries

```mermaid
flowchart LR
  User[Authenticated CARE browser] -->|CARE auth + CSRF where applicable| API[CARE imaging plugin]
  User -->|self-hosted assets only| OHIF[Upstream OHIF]
  OHIF -->|opaque short-lived cookie| Gateway[Authorized study gateway]
  API -->|deployment identity + authorized resource lookup| DB[(Tenant clinical database)]
  API -->|trusted endpoint and secret reference| Archive[Private tenant Orthanc]
  Gateway -->|fixed internal route after authorization| Archive
  Archive --> Index[(Tenant index PostgreSQL)]
  Archive --> Objects[(Tenant bucket)]
  Worker[Tenant-bound worker / reconciler] --> DB
  Worker --> Archive
  API --> Audit[Restricted audit sink]
  Gateway --> Audit
```

The browser, incoming DICOM and callbacks are untrusted. Deployment configuration, secret resolution and the selected clinical database must agree before any resource lookup or archive request. A facility is an authorization scope inside that deployment, not a tenant selector. DICOM tags and request tenant fields cannot change the selected deployment. No process receives another tenant's database or archive credentials. If a deployment cannot enforce that credential boundary, it does not qualify for the initial isolation profile.

The gateway is a logical boundary: prefer CARE authorization plus a private reverse-proxy streaming location. Its internal location must be inaccessible externally, and its upstream must be selected from immutable administrator configuration, never client input. If the ingress cannot prove those properties, use a bounded-memory async implementation and review that deployment choice separately. Ordinary synchronous Django workers must not accumulate full DICOM studies.

## Threats and required abuse tests

All rows below are **pending M1**, not passed by the M0 proof.

| Threat | Required control | Executable acceptance case |
|---|---|---|
| Tenant spoofing through headers, body, callback or UID | Bind tenant to configured deployment and authenticated host identity; reject conflicting selectors | Two deployments contain identical patient ID, accession and Study UID. Run concurrent queries, ingest, jobs and retries; assert database and archive endpoint observed for every request. Inject the other tenant header/body/token and deny |
| Resource guessing and cross-facility access | Resolve each opaque CARE resource in the selected DB; apply current CARE object permissions before session creation and refresh | User with access to facility A attempts study/session/order/report links in facility B; direct API calls fail even when UI controls are absent |
| Viewer privilege escalation | Server-side session binds tenant, actor, archive, study, policy version, expiry and allowed methods; recheck active login/revocation | Anonymous, expired, revoked, wrong user, wrong deployment, method escalation and policy-change tests fail closed |
| Broad QIDO leaks | Allow only study-scoped routes or exactly constrained QIDO needed by the pinned OHIF build | Reject `/studies`, `/series`, `/instances`, patient queries and extra/wildcard query parameters; reject alternate encodings and duplicate query keys |
| Series/SOP escape | Resolve series and instance membership within the authorized study before streaming | Correct Study UID plus other study's Series/SOP UID fails for metadata, frames, thumbnail, bulk data, WADO and export |
| Arbitrary upstream / SSRF | Administrator allowlisted endpoint, fixed scheme/host/port/base path, redirects off, no client URL parameters | Reject userinfo, `Host` injection, redirects, encoded/double-encoded traversal, backslashes, absolute URLs, private metadata destinations and unregistered archive IDs |
| BulkDataURI bypass | Parse structured DICOM JSON; rewrite only supported archive-relative links to session-bound routes; reject other hosts/schemes and unknown forms | Metadata with absolute external, protocol-relative, traversal, query credential or wrong-study BulkDataURI never reaches the browser as a usable link |
| Header/proxy bypass | Strip incoming internal-authorization and upstream-routing headers; private internal streaming location | Direct external internal-route request and forged proxy headers fail; direct Orthanc/admin/S3 access from browser network is unreachable |
| CSRF, XSS and cross-origin leakage | Secure HttpOnly SameSite cookie; CSRF on cookie-authenticated mutations; restrictive CSP/CORS; strict origin-checked messaging if used | Cross-site session creation/refresh/export request fails; foreign-origin message has no effect; token never appears in URL, referrer or browser persistence |
| Shared cache leakage | `Cache-Control: private, no-store`; no public CDN/service-worker image persistence; tenant+archive+policy in internal cache and lock keys | Reuse identical UIDs across deployments and actors; warm-cache responses still authorize; response/cache/log inspection contains no access token |
| Ingest overwrite or decompression exhaustion | Streaming size/checksum limits; bounded metadata/decompression; original preservation; same SOP/different bytes quarantined | Identical bytes replay idempotently; conflicting bytes never overwrite; malformed/oversized/unsupported files fail and remain unavailable to clinicians |
| Spoofed custody callback | Authenticated source binding and durable receipt reconciliation; callback is only a hint | Spoof callback, replay callback, lose callback, restart worker mid-ingest; no study becomes available before archive verification |
| Patient mismatch | Issuer-aware matching and explicit reconciliation; DICOM demographics do not overwrite CARE identity | Colliding identifiers, conflicting accession, no patient and unordered imports create inaccessible cases until authorized resolution with reason |
| Report tampering / repeat signing | Core-enforced immutable final content and versioned amendments, including linked observations | Direct generic report/observation updates after finalization fail; concurrent finalization signs one version; amendment preserves old content and actor/reason |
| Destructive archive access | Separate purge capability, retention/hold checks and audited approval; no raw admin proxy | Retrieval credential cannot delete; legal hold and unauthorized purge fail; archive/hide preserves bytes |
| Retry crosses tenant or duplicates operation | Dedicated worker config initially; immutable scope in every durable job, outbox, lock and idempotency key | Reuse workers, replay delayed messages and retry after rollback; no foreign tenant credential or scope is usable |
| PHI in observability | Structured allowlisted fields; internal UUIDs and correlation ID; bounded cardinality | Scan logs/traces/metrics/error pages for synthetic patient name, DICOM bytes, credentials, token and UID labels; access logs omit query tokens and bodies |

## Session and streaming invariants

Authorization is evaluated on **every** DICOMweb request, not only the launch call. Session lookup must fail closed if the user, policy, tenant context or archive binding cannot be verified. Cookie renewal requires fresh CARE authorization. Session expiration/revocation must prevent new requests immediately; define the maximum duration and cancellation policy of an already authorized stream before M1 acceptance. A session for a prior study is a separate grant, not a broad patient grant.

Only fixed GET/HEAD retrieval route shapes and explicitly supported query parameters are allowed. HEAD must authorize exactly as GET and must not trigger broad query execution. STOW, DELETE and archive administrative methods are not available through the viewer session. Range requests must validate range syntax and resource membership, preserve valid upstream status/headers and enforce a bounded number of ranges. Unsupported negotiation and route forms fail rather than falling back to an unrestricted upstream.

Preserve multipart boundaries, content types, binary bytes, selected response status, backpressure and cancellation. Validate or remove upstream redirects, `Location`, cookies, server diagnostics and external metadata links. Any header allowlist must include the tested DICOMweb negotiation, range and conditional-request semantics. A preliminary export endpoint may remain disabled until separately authorized, audited and bounded.

## Audit and operational control

Record actor, deployment tenant ID, internal study/order/archive UUIDs, action, outcome, UTC timestamp, correlation ID and purpose where captured. Record session issuance/revocation and deny events without recording the session secret. Aggregate frame events by session/resource with bounded intervals and retain enough detail to trace membership and outcome; do not emit a high-cardinality metric for each UID. Restrict audit reads with the same deployment and clinical scope. Record errors from the archive as typed internal codes, not raw response dumps.

Secrets belong in secret references, not plugin metadata, API responses, committed Compose files or browser configuration. Separate retrieval and administrative identities where the chosen Orthanc authorization setup can enforce it; until verified, keep administrative functions disabled. Per-tenant archive index roles, bucket credentials, network policy and encryption/backups require deployment tests, not just namespaces. Restore exercises must independently recover one tenant's clinical DB, index and objects, then compare stored DICOM checksums and clinical links.

## Gate before M1 / live use

M1 cannot claim the authorized order-to-report vertical slice until the host report-finality gap has a separately reviewed generic core solution, clinical identity/permission mapping is verified, and real host integration tests pass. The source probes characterize the current contracts; they do not prove runtime authorization. M0's loopback synthetic demo proves only the archive/viewer behavior recorded in its runtime report. It must not be relabeled as a secure gateway, tenant-isolation proof, diagnostic validation, durability proof or production deployment.

Before live clinical use: all applicable abuse cases above, real two-tenant collisions, dependency/license review, no-secret/no-PHI log checks, backup/restore evidence, independent security review and clinical validation are required. No production deployment or publication is authorized by this document.
