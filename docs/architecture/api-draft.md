# M0 API contract draft

Status: design proposal, 2026-12-04. **None of the imaging routes below is implemented.** Route and schema choices require the pinned host integration tests in M1. This is intentionally a reviewable draft rather than a generated OpenAPI document for nonexistent endpoints.

## Verified host contract

The inspected CARE backend is `cdc603dd0fef1d3e8977fcad92c8e888fe20c1f0`. Plugin URL mounting is [`config/urls.py:111`](https://github.com/ohcnetwork/care/blob/cdc603dd0fef1d3e8977fcad92c8e888fe20c1f0/config/urls.py#L111): `api/{plug}/` includes `{plug}.urls`. Therefore a registered app named `care_imaging` can use `/api/care_imaging/`; the plugin name and backend install/disable behavior still need runtime verification. The host clinical APIs stay under `/api/v1/`.

Host authentication/permission defaults are [`config/settings/base.py:398`](https://github.com/ohcnetwork/care/blob/cdc603dd0fef1d3e8977fcad92c8e888fe20c1f0/config/settings/base.py#L398). Reuse configured CARE authentication and object authorization; do not add a second identity store. Production settings must also be checked because local defaults include nonproduction authentication modes. Session creation does not imply that the CARE deployment currently supports browser-cookie authentication in production; the imaging viewer cookie is a separate scoped capability after authenticating the launch request with the configured CARE mechanism.

Pagination uses `limit`/`offset`, default page size 14, maximum 200, and `{ "count": integer, "results": [...] }` in [`care/utils/pagination/care_pagination.py:5`](https://github.com/ohcnetwork/care/blob/cdc603dd0fef1d3e8977fcad92c8e888fe20c1f0/care/utils/pagination/care_pagination.py#L5). Follow this behavior. Host EMR error serialization is [`care/emr/api/viewsets/base.py:27`](https://github.com/ohcnetwork/care/blob/cdc603dd0fef1d3e8977fcad92c8e888fe20c1f0/care/emr/api/viewsets/base.py#L27), selected by its base viewset at line 314; DRF authentication/permission exceptions may retain `{ "detail": ... }`. Do not invent a universal host error envelope. M1 must snapshot actual validation, authentication, authorization and not-found responses before generating clients.

ServiceRequest is registered on the facility nested router at [`config/api_router.py:379`](https://github.com/ohcnetwork/care/blob/cdc603dd0fef1d3e8977fcad92c8e888fe20c1f0/config/api_router.py#L379); DiagnosticReport is registered on the patient nested router at [line 505](https://github.com/ohcnetwork/care/blob/cdc603dd0fef1d3e8977fcad92c8e888fe20c1f0/config/api_router.py#L505). Their core specs/permissions remain authoritative; new plugin endpoints reference them rather than mirror report content or order authorization. See [backend discovery](../discovery/backend.md) and [frontend discovery](../discovery/frontend.md) for verified host details and gaps.

## Common proposal

Tenant scope comes from trusted deployment configuration. No `tenant_id`, database alias, archive URL, secret, patient identifier or DICOM UID supplied by a client may select a tenant/archive. Client resource references are opaque CARE UUIDs resolved in that deployment's clinical DB. Server responses never disclose internal endpoints or credentials. The eventual OpenAPI must mark IDs immutable, limits explicit, enum/status changes versioned and errors documented; generate the typed frontend client from that artifact after implementation.

Use UTC RFC 3339 timestamps; preserve an explicitly recorded facility timezone for scheduling display and DICOM conversion. Store DICOM UIDs as validated strings, never numbers. Internal resource IDs are distinct from archive IDs and DICOM UIDs. Enforce actor/resource permissions on both filtered list queries and object operations; an empty filter is not permission to list everything.

Proposed plugin-domain validation/conflict errors follow the EMR `errors` array shape, for example `{ "errors": [{ "type": "invalid_transition", "msg": "Transition is not permitted" }] }`. Types below are proposed stable machine codes; messages must omit sensitive identifiers. Keep authentication/permission response conventions compatible with the host. A correlation ID may be returned as a header after sanitizing any client-provided value.

## Proposed route and permission matrix

Permission descriptions below are semantic requirements, **not existing CARE permission slugs**. Bind them to inspected core authorization plus plugin registration in M1; do not claim that a method such as `can_view_imaging_study` already exists.

| Route under `/api/care_imaging/` | Methods | Required scope / behavior | Initial milestone |
|---|---|---|---|
| `orders/`, `orders/{id}/` | GET | Read authorized ServiceRequest and facility; filtered authorized queryset; no draft device worklist exposure | M1 |
| `orders/{id}/transition/` | POST | Fulfill authorized clinical order; expected revision and validated domain transition; no automatic clinical order completion | M1 narrow transitions |
| `orders/{id}/schedule/`, `orders/{id}/assign/` | POST | Schedule/assign within authorized facility/team; conflict and reason checks | M2 |
| `studies/`, `studies/{id}/` | GET | Authorized patient/facility and study availability; quarantined data excluded from normal clinical reads | M1 |
| `order-study-links/` | POST | Reconciliation privilege, read both resources and permitted clinical relation; provenance/reason mandatory | M1 |
| `ingestions/` | POST | Import permission at target facility; expected identity hints are evidence only; create scoped upload session | M1 |
| `ingestions/{id}/`, `ingestions/{id}/finalize/`, `ingestions/{id}/cancel/` | GET / POST / POST | Same tenant and authorized actor/operator; finalized receipt is immutable; cancellation cannot undo confirmed archive custody | M1 |
| `ingestions/{id}/dicomweb/studies` | POST | Scoped ingestion credential, STOW validation and streaming limits; separate from viewer session | M1 if verified |
| `reconciliation/`, `reconciliation/{id}/resolve/` | GET / POST | Explicit reconciliation permission; review identity conflict, reason and audit; no silent demographic overwrite | M1 |
| `studies/{id}/viewer-sessions/` | POST | Authorize actor, patient, facility, available study and archive binding; issue opaque scoped cookie | M1 |
| `viewer-sessions/{id}/renew/`, `viewer-sessions/{id}/revoke/` | POST | Original actor or privileged revoker; fresh authorization to renew, CSRF as applicable | M1 |
| `studies/{id}/export/` | POST | Separate export permission, purpose where captured, bounded audited job; disabled until validated | M2 |
| `studies/{id}/archive/`, `studies/{id}/restore/` | POST | Non-destructive visibility operation and audit; retention/hold are preserved | M2 |
| `admin/archive-health/` | GET | Deployment imaging administration; sanitized status/capabilities only | M1 |
| Device/edge, retention and purge endpoints | None initially | Deferred; reuse core Device where supported; privileged purge separately reviewed | M3 / M4 |

There is no raw archive administration proxy, arbitrary upstream parameter, generic tenant switch, global DICOMweb listing or plugin-owned report sign/amend endpoint. Core DiagnosticReport stays authoritative. Its finality/amendment gap blocks claims of the complete reporting slice until a generic core change is reviewed and tested.

## Draft schema examples

The IDs and times below are synthetic. These examples define proposed semantics only.

`POST ingestions/`, authenticated CARE request, `Idempotency-Key: synthetic-import-001`:

```json
{
  "facility": "10000000-0000-4000-8000-000000000001",
  "order": "10000000-0000-4000-8000-000000000002",
  "source": "manual_upload"
}
```

Proposed `201` result:

```json
{
  "id": "10000000-0000-4000-8000-000000000003",
  "state": "created",
  "expires_at": "2026-12-04T21:00:00Z",
  "upload_path": "/api/care_imaging/ingestions/10000000-0000-4000-8000-000000000003/dicomweb/studies",
  "limits": { "max_instance_bytes": 67108864, "max_session_bytes": 1073741824 }
}
```

Those numerical limits are review proposals, not measured safe defaults or implementation configuration. M1 must make limits explicit, enforce them while streaming and test the actual deployment's CPU/memory/disk ceilings. No entire study is held in RAM. A `202` finalize acknowledgement means processing is pending, not that archive custody or image availability is proven. Receipts record SOP identifiers, digest, byte count and verified archive acknowledgement, with bounded retention; ordinary responses need not expose every SOP or tag.

`GET studies/{id}/` proposed summary:

```json
{
  "id": "10000000-0000-4000-8000-000000000004",
  "patient": "10000000-0000-4000-8000-000000000005",
  "facility": "10000000-0000-4000-8000-000000000001",
  "availability": "available",
  "modalities": ["CT"],
  "series_count": 1,
  "instance_count": 1,
  "summary_updated_at": "2026-12-04T20:00:00Z"
}
```

Counts are timestamped summaries resynchronized from the archive; availability requires durable evidence plus safe patient matching. `available` is distinct from QC approval, acquisition completion or a final report. Do not duplicate all DICOM metadata in CARE.

`POST studies/{id}/viewer-sessions/` has no client archive URL, tenant, Study UID or desired methods. An optional structured purpose can be included if approved by the clinical workflow. Proposed `201` returns `{ "id": "opaque-session-id", "launch_path": "/imaging/viewer/opaque-session-id", "expires_at": "2026-12-04T20:05:00Z" }` and a Secure, HttpOnly, SameSite cookie. The session ID in a path must not act as the bearer credential; no PHI, long-lived secret or access token is put in the URL. The final CARE frontend route depends on verified host route registration and is not established by this example. The scoped cookie path and multiple-tab behavior require tests to prevent one tab from silently replacing another study's authorization.

Session storage proposal: opaque hashed secret; actor, trusted tenant, archive ID, internal study UUID and validated Study UID; retrieval-only method set; policy revision; created/expires/revoked times. Start with a short configurable lifetime (proposed five minutes) and renewal after current authorization. Fail closed if session/cache/authorization service is unavailable. Revoke when relevant access is removed and on logout; exact host logout integration must be verified rather than assumed.

## Viewer DICOMweb allowlist proposal

The pinned OHIF proof determines which of these route shapes are actually necessary. M1 must test its real request trace and support only the required subset. The base is an opaque server session context, never an arbitrary archive URL. All GET/HEAD requests reauthorize and validate ownership.

| DICOMweb suffix | Handling |
|---|---|
| `studies/{StudyUID}` | Optional scoped WADO study retrieval; bound to session study, size/rate limits |
| `studies/{StudyUID}/metadata` | Scoped metadata, validate/rewrite every supported external reference |
| `studies/{StudyUID}/series` | Scoped QIDO series listing, allowlisted parameters only |
| `studies/{StudyUID}/series/{SeriesUID}/metadata` | Verify series membership, rewrite supported links |
| `studies/{StudyUID}/series/{SeriesUID}/instances` | Scoped QIDO instance listing |
| `studies/{StudyUID}/series/{SeriesUID}/instances/{SOPUID}` | Verify full membership, negotiate supported WADO media |
| `studies/{StudyUID}/series/{SeriesUID}/instances/{SOPUID}/metadata` | Same membership and structured reference validation |
| `studies/{StudyUID}/series/{SeriesUID}/instances/{SOPUID}/frames/{frames}` | Validate bounded frame list/ranges against instance; preserve multipart boundaries |
| Instance thumbnail/rendered route, if required | Explicit route and media validation; unsupported forms denied |
| Rewritten bulk-data route, if required | Server-issued opaque resource handle bound to session/instance; never dereference arbitrary URI |
| Root `studies`, `series`, `instances`; admin routes; arbitrary paths | Deny by default. If OHIF requires QIDO `studies?StudyInstanceUID=...`, allow only one exact session UID and an explicit parameter allowlist after trace-based tests |

Reject POST/PUT/PATCH/DELETE through viewer sessions, broad/wildcard queries, duplicate query parameters, traversal and alternate encodings, redirects, unrecognized path suffixes and client routing headers. Normalize once at the edge and verify again at authorization; test the exact proxy to prevent inconsistent path interpretation. Enforce `Cache-Control: private, no-store`; no shared CDN cache or browser service-worker persistence for images. Preserve required DICOMweb `Accept`, `Content-Type`, range and response semantics without forwarding secret/admin headers. See [threat model](../security/threat-model.md) for negative cases.

## Idempotency, concurrency and errors

Idempotency records are scoped to trusted tenant, archive, operation, actor/credential and client key, with a digest of canonical request content. Same key and same content returns the original accepted result; same key and different content returns `409 idempotency_conflict`. Retry after worker crash must not create a second accession, link or receipt. Document retention/expiry before implementation. SOP-level idempotency is separate: same SOP UID and identical bytes is a duplicate acknowledgement; different bytes is a quarantined conflict, never overwrite. Streaming digests and durable receipts determine results, not filenames.

Mutating workflow endpoints carry an expected resource revision (or tested equivalent `If-Match`) and execute authorization, revision/transition validation and outbox write in one clinical DB transaction. Stale state returns `409 revision_conflict`. External archive calls are reconciled after commit; never claim an atomic transaction across CARE DB and archive. Session issuance is not an ingestion receipt.

| Status | Proposed use / limit |
|---|---|
| 200 / 201 / 202 / 204 | Read; created session/resource; queued processing; revoke/cancel with no body. Preserve actual host conventions where required |
| 400 | Invalid shape, DICOM syntax/negotiation parameters or clinical transition request; EMR validation envelope |
| 401 / 403 | Use actual CARE auth failure convention; authorization denial, invalid/expired viewer capability; avoid exposing why a foreign resource exists |
| 404 | Opaque resource missing or outside discoverable scope according to a consistent anti-enumeration policy |
| 405 / 406 / 415 | Disallowed method / unsupported response media / unsupported uploaded media or transfer syntax |
| 409 | Revision, idempotency, SOP-content or scheduling conflict; no silent overwrite |
| 413 / 416 / 429 | Streaming size exceeded / invalid or unsatisfiable range / bounded request or session rate exceeded |
| 502 / 503 / 504 | Sanitized upstream protocol failure / unavailable policy/archive dependency / timeout; never turn failure into study availability |

These mappings require host/error-handler integration tests; do not wrap upstream WADO bodies in a JSON error on successful multipart responses. Cancellation and client disconnect must stop upstream streaming and release resources. Availability and archive outages must be explicit to the UI.

## Required M1 contract evidence

Generate OpenAPI from implemented viewsets and test response/error examples, pagination/filter validation, object and list permissions, idempotency/revision conflicts, and disable/re-enable behavior on pinned CARE. Generate the frontend client from that schema, then test with the plugin disabled and unrelated plugins enabled. Run real two-tenant database/archive collision tests and every gateway abuse case in the threat model. Do not present the M0 synthetic proof as evidence for these pending contracts.
