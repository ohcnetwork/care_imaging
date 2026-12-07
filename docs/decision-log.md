# Decision log

The first ten rows record historical M0 findings on 2026-12-04 UTC. References
remain frozen to the discovery SHAs; implementation uses separate patched host
worktrees. Later rows record the subsequently authorized local integration.

| ID | Finding/decision | Evidence | Consequence |
|---|---|---|---|
| D01 | New local monorepo, no installed clinical plugin | ADR 0001; repository boundary probes | No existing deployment/plugin/data changed; package names unallocated |
| D02 | `/api/care_imaging/` matches backend mount convention | Backend discovery and mount probe | Reserve prefix; do not advertise working endpoints |
| D03 | No verified shared-runtime tenant context | Backend settings/auth/worker inspection | Separate CARE process/worker and credentials per tenant, ADR 0002 |
| D04 | Report finality/versioning assumption failed | Executed host-method characterization plus proposed real host regression | Block clinical signing/amendment acceptance; generic core proposal, ADR 0003 |
| D05 | No proven durable order event/outbox integration | Backend discovery | Separate transactional core hook proposal or tested signal+reconciliation design |
| D06 | Released and develop FE routing ABIs differ | FE lockfile/release probes | No supported release matrix yet; never target develop contracts as released support |
| D07 | Order-independent UI action slot absent | FE source probes | Separate additive generic FE slot proposal; dedicated routes remain an option |
| D08 | Recent OHIF declares AI package | Upstream package/lockfile inspection | Older no-declared-AI image for synthetic M0 only; shipping viewer selection remains open |
| D09 | One supported archive: Orthanc | Upstream discovery, ADR 0004 | No speculative backend or custom storage; detailed image index remains in Orthanc |
| D10 | Local synthetic stream proxy is an experiment | Runtime proof configuration | No production authorizer, tenant isolation, clinical workflow or gateway acceptance claim |

User authorized considering core backend changes and a separate frontend PR. This
does not make a source patch implicit or waive the requested separate review. No
remote PR or organization repository is created during this local deliverable.

## Local implementation decisions, 2026-12-05 IST

| ID | Finding/decision | Evidence | Consequence |
|---|---|---|---|
| D11 | User authorized building and showing the integration inside CARE | Subsequent task instruction; AGENTS.md | Implement only in isolated new package/host worktrees; no publication or production deployment |
| D12 | Generic core changes preserve final reports, explicit amendments, validated logout and nullable encounters | `host-changes/care/` exact patch series, host regression logs | Core clinical resources remain authoritative; plugin startup requires the reviewed report-validation registry |
| D13 | No existing durable order hook was demonstrated | New transactional plugin outbox, post-commit handler, replay/reconciliation tests | Tenant/archive-bound jobs and repair commands; shared-runtime worker routing remains unsupported |
| D14 | A maintained OHIF build can exclude inference packages using supported package/mode configuration | `docs/upstream-current-selection.md`, frozen graph and actual frame/MPR proof | OHIF 3.13.18 / Cornerstone 5.6.8; no upstream runtime-source fork, persistent annotations or broad modality claim |
| D15 | MinIO community repository was archived | ADRs 0005/0006, official repository observation, real SeaweedFS tests | Historical MinIO is explicit opt-in; maintained SeaweedFS is the validated local default behind the same Orthanc adapter |
| D16 | Initial pinned CARE dependencies had known advisories and an incompatible native-wheel tag | ADR 0007, separate core patches, isolated and live package checks/audits | Official compatible versions and explicit native libmagic; no wheel retagging or weakened upload MIME validation |
| D17 | CARE ActivityDefinition has no inspected typed modality field | Trusted tenant-bound protocol map and unconfigured-order tests | No CT inference from titles/classification; only explicitly configured validated CT procedures enter ingestion/scheduling/MWL |
| D18 | Ordinary viewer routes could expose original DICOM without a separate export policy | Security tests and narrow route/metadata fix | Deny bare study/series/original-instance downloads; scoped metadata, frames and supported bulk retrieval remain viewing capabilities |
| D19 | Technician fulfillment is distinct from clinical order/report authoring | Actual CARE permissions plus plugin workflow permission, role regression tests | Operational transitions require read + workflow authority; verification/communication retain core report-write authority |
| D20 | A snapshot inventory changed during an overlapping synthetic upload | Rejected candidate retained; current-provider restore runbook/evidence | Inventory is authoritative only after owned writers stop and two stable archive polls; accepted restore preserved all 113 originals and tenant B |
| D21 | User requested the official CARE UI design system | ADR 0008, pinned registry/token comparison, real CARE UI clinical/browser proofs | Reuse licensed host primitives and a separate generic React store-sharing patch; preserve clinical and rendering behavior |
| D22 | The running synthetic hosts used fixed development signing defaults | Private-signing evidence, 16 focused checks, old-token rejection and fresh viewer access | Use persistent private per-tenant keys; revoke existing viewer grants during the one coordinated rotation; no clinical/password/storage migration |
| D23 | User supplied `ohcnetwork/care_imaging` for the completed source | GitHub repository metadata verified empty, private and writable | Push verified source to `main` after the history/license audit; preserve the user's private visibility |
| D24 | User narrowed the product to a lab-style middleware and native CARE order/procedure/report flow | ADR 0009, read-only lab connector `6e1ce9d`, actual native API/UI inspection | Default UI becomes a thin image action; preserve older code/data and security boundaries |
| D25 | The original report creation form already mounts ServiceRequestAction before its first report | Corrected executable FE characterization of frozen `ce84840`; `CreateDiagnosticReportForm.tsx:55` | The broad M0 FE-01 conclusion was incomplete; this existing slot covers creation/drafts, with the final-state limitation recorded in D27 |
| D26 | Native Procedure has no ServiceRequest relationship and no acquisition workflow statuses | Frozen core model/spec and FE contract; ADR 0009 | Use an explicit technical image association; use CARE's form and permissions; never auto-complete on image upload |
| D27 | Finalizing the sole coded report removes the draft/creation slot | Actual native report lifecycle source inspection | Contribute one View images button through the already reviewed generic order-header slot; retain image access before, during and after finalization |
| D28 | Native report creation hardcoded Laboratory for imaging | Separate fifth FE patch `69f1289`, 53 host unit tests and independent five-patch replay | Use actual SR classification to select Radiology; preserve native editor and other existing behavior |
| D29 | Per-instance receipt does not establish complete acquisition | Native ingestion provenance and actual viewer label | Make received images retrievable while explicitly showing completeness unconfirmed; never auto-complete Procedure |
| D30 | Native flow works without parallel clinical workflow creation | Fresh 24-check browser journey, 16 actual automatic receipts, clinical readback and unchanged legacy counts; native evidence JSON | Default to native CARE ordering/procedure/reporting; preserve original data and historical implementation |
| D31 | Native automatic recovery and scanner worklist needed real protocol proof | Actual closed-port failure/same-key recovery and guarded native C-FIND evidence | Recover transport/storage failures automatically; keep quarantine release and equipment qualification separate |

Current rollout gates are in `docs/limitations.md`. Complete test outcomes are
reported separately from source/configuration decisions. The old discovery
findings remain visible; resolved gates are not rewritten as if they had passed
at M0. Host changes remain separate local patch bundles; no host pull requests
were created. The user-provided organization repository is a separate source
handoff, not a production deployment.
