# Decision log

2026-12-04; local M0 work only. References remain frozen to the discovery SHAs.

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

Next reviews: choose a released host baseline, review generic reporting/event/UI
contracts, select maintainable no-AI viewer distribution, then begin small M1
changes with security tests. Runtime test failures and exact evidence are recorded
in the M0 report/runtime runbook rather than converted into unsupported claims.
