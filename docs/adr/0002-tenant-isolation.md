# ADR 0002: Tenant isolation starts at deployment boundaries

Status: accepted initial deployment design; runtime verification pending.
Date: 2026-12-04.

## Evidence

The inspected CARE snapshot configures a default database with request atomicity,
but source inspection has not established a trusted tenant resolver, database
router, tenant-bound authentication or worker lifecycle context. Exact commit,
paths and executable probes are in [backend discovery](../discovery/backend.md).
A facility is a permission scope, not proof of a tenant boundary.

## Decision

The first supported design uses one separately configured CARE deployment and
worker set per tenant, using the same immutable code images. Each runtime has
one clinical DB, one archive identity and endpoint, one archive PostgreSQL DB/role,
one S3 bucket and bucket-scoped credentials. Shared physical clusters are allowed
only with credentials/network policies limiting each runtime to its own resources.
Do not add runtime DB switching or global multi-tenant credential caches.

Use distinct CARE token-signing keys, browser origins/cookie boundaries and
Redis/broker instances or enforced namespaces/credentials per tenant. A token
issued by one deployment must fail in the other even when user/resource IDs
collide. A tenant's worker must not consume another tenant's queue. Merely
prefixing plugin cache keys does not isolate host authentication or core caches.

Tenant identity derives from deployment configuration and authenticated host
context. Request body, query, client headers, DICOM identifiers and facility ID
cannot select a tenant or archive. Archive routing uses operator-controlled
allowlisted destinations with redirects disabled. Secrets remain in deployment
secret references. Tenant and archive identity participate in job payload checks,
idempotency keys, locks, cache keys and audit partitions. Jobs reject mismatched
identity before any network or ORM operation. Cancellation/retry/export use the
same rule. Tenant references on clinical imaging records are immutable.

Viewer tokens/cookies must be distinct between deployment origins and bind user,
tenant, archive, study and methods. A host user token alone must never choose an
archive. Fail closed on missing configuration or unavailable authorization.

## Verification required before M1 acceptance

Two independently configured CARE+archive stacks must use identical patient
external IDs, accessions and study/series/instance UIDs. Concurrent API requests,
viewer frames/bulk data, imports, callbacks, jobs, retries, cache/lock collisions,
export, cancellation and admin probes must remain isolated. Reused workers must
reject wrong-tenant messages. Test wrong-origin/token replay and explicit
credentials/network denial to the other stack, including direct archive access.
These tests are **not** implemented by the M0 source probes or single archive demo.

Moving to shared CARE processes/workers requires a new core contract and separate
ADR backed by DB routing, transactions, authentication, context propagation and
cleanup tests. No cross-tenant sharing is included.
