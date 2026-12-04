# CARE frontend source discovery

Observed 2026-12-04. Read-only source inspection; no host build, plugin install, browser
integration, clinical UI acceptance or core regression run is claimed here. No code
from the excluded radiology/viewer repositories was fetched, inspected or imported.

## Revisions and release boundary

| Track | Exact revision | Status |
|---|---|---|
| Inspected current default `develop` | `ce84840af1d125808d0f202285c530648d00da0b` | Discovery reference, package says `3.1.0`; not a release compatibility claim |
| Latest GitHub non-prerelease release observed | `v3.0.32`, `0095bdde06670b3fd1cde1870199dcdfc0abf887` | Released candidate; tag package version is `3.0.5`, so use tag + SHA, never package version alone |

Release metadata came from `GET https://api.github.com/repos/ohcnetwork/care_fe/releases?per_page=5`
(v3.0.32 published 2025-12-23, `prerelease:false`) and was corroborated with
`git ls-remote --tags https://github.com/ohcnetwork/care_fe.git` / `git fetch --depth=1 origin refs/tags/v3.0.32:refs/tags/v3.0.32`.
The release candidate and current default have materially different routing contracts.
No backend/frontend release pair has been established as compatible by this report.

Read current `AGENTS.md`, `CLAUDE.md`, plugin architecture/override documentation,
package/lockfiles and CI. The unrelated account-starring instruction in current
AGENTS was not executed: user scope forbids external publication without approval.
No frontend source was changed.

| npm lockfile dependency | Current default | v3.0.32 |
|---|---|---|
| React / React DOM | 19.3.1 | 19.1.1 |
| Vite | 8.3.8 | 6.4.1 |
| TypeScript | 6.0.3 | 5.8.3 |
| Federation plugin | 1.4.1 | 1.4.1 |
| Router | TanStack 1.170.46 | raviger 5.2.0 |

Current host requires Node 24.x (`package.json` engines, `.node-version` v24).
Follow `npm ci` against the host lockfile. Do not infer installed versions from
caret ranges in package.json. Host MIT license does not relicense OHIF or Orthanc.

## Current exact extension contracts

All following links are to the inspected current-default SHA, not moving branches.

* [PluginEngine.tsx:30](https://github.com/ohcnetwork/care_fe/blob/ce84840af1d125808d0f202285c530648d00da0b/src/PluginEngine.tsx#L30):
  API configs are merged with build/local configs; `config.slug` registers an ESM
  Vite remote and loads `./manifest`; default export is unwrapped. Relative remote
  URLs resolve against the current page. Backend-issued slug wins over manifest
  content (line 101). The proposal `care_imaging_fe` is a new slug candidate, not
  an existing allocation or registered package.
* [plugConfigApi.ts:12](https://github.com/ohcnetwork/care_fe/blob/ce84840af1d125808d0f202285c530648d00da0b/src/types/plugConfig/plugConfigApi.ts#L12):
  enabled configuration API is `/api/v1/plug_config/`. Metadata is browser-visible;
  archive endpoint credentials and tenant routing secrets must never go there.
  [merge:38](https://github.com/ohcnetwork/care_fe/blob/ce84840af1d125808d0f202285c530648d00da0b/src/Utils/plugConfig.ts#L38)
  shows build configs override API metadata for overlapping keys. Removing an API
  row alone cannot disable a build-enabled plugin.
* [pluginTypes.ts:310](https://github.com/ohcnetwork/care_fe/blob/ce84840af1d125808d0f202285c530648d00da0b/src/pluginTypes.ts#L310):
  manifest has `plugin`, optional `routes`, navigation, components, encounter tabs,
  encounter widgets, encounter file tabs and device contributions. Routes map
  absolute patterns (`:param`, terminal `*`) to render functions. Widgets may
  explicitly support patient history; they receive patient/encounter/facility
  context and readOnly, which are presentation inputs, never trusted authorization.
* [pluginRoutes.tsx:131](https://github.com/ohcnetwork/care_fe/blob/ce84840af1d125808d0f202285c530648d00da0b/src/lib/router/pluginRoutes.tsx#L131):
  routes attach under `/_app`; existing core paths take precedence, duplicate plugin
  paths are skipped; inherited core layout guards are collected. The parent
  [requires staff:9](https://github.com/ohcnetwork/care_fe/blob/ce84840af1d125808d0f202285c530648d00da0b/src/routes/_app.tsx#L9).
  Study/facility permissions still belong on every backend request.
* [vite.config.mts:452](https://github.com/ohcnetwork/care_fe/blob/ce84840af1d125808d0f202285c530648d00da0b/vite.config.mts#L452):
  shares React, React DOM, react-i18next, TanStack Query, TanStack Router, sonner
  and decimal.js. `@core` is a local source alias (line 524), not a federation
  export. Do not assume any host UI file can be remotely imported by package name.
  Local apps under `apps/*/src/manifest.*` are discovered by host dev support;
  independently built plugin loading remains ESM `./manifest`.
* [pluginTypes.ts:172](https://github.com/ohcnetwork/care_fe/blob/ce84840af1d125808d0f202285c530648d00da0b/src/pluginTypes.ts#L172):
  use existing PatientHomeActions, EncounterActions, encounter tabs/widgets and
  ServiceRequestAction slots where their context is sufficient. Generic override
  registration exists but requires a host build allowlist; copying/replacing a
  whole ServiceRequest page is not the smallest safe integration.

## Clinical/API/UI reuse and security implications

[ActivityDefinition:25](https://github.com/ohcnetwork/care_fe/blob/ce84840af1d125808d0f202285c530648d00da0b/src/types/emr/activityDefinition/activityDefinition.ts#L25)
already has imaging classification, code/body site, report codes, observation
requirements, charge definitions, locations and healthcare service. It has no
typed imaging protocol, contrast or station configuration. Add an imaging-owned
catalogue association after backend contract verification rather than pretend
these are existing host fields.

[ServiceRequest API:11](https://github.com/ohcnetwork/care_fe/blob/ce84840af1d125808d0f202285c530648d00da0b/src/types/emr/serviceRequest/serviceRequestApi.ts#L11)
uses `/api/v1/facility/{facilityId}/service_request/`, with detail/cancel/complete/
apply_activity_definition. [DiagnosticReport API:9](https://github.com/ohcnetwork/care_fe/blob/ce84840af1d125808d0f202285c530648d00da0b/src/types/emr/diagnosticReport/diagnosticReportApi.ts#L9)
uses `/api/v1/patient/{patient_external_id}/diagnostic_report/` and PUT detail update.
The [frontend report status enum:6](https://github.com/ohcnetwork/care_fe/blob/ce84840af1d125808d0f202285c530648d00da0b/src/types/emr/diagnosticReport/diagnosticReport.ts#L6)
contains registered/partial/preliminary/modified/final; it does not establish
amended/corrected semantics, a signature, or immutable versions. Backend remains
authoritative and requires separate validation.

Use host TanStack Query conventions and i18next; use CARE shadcn/base-ui/Tailwind
primitives and react-hook-form/zod patterns. The current dependencies use Base UI;
the older CLAUDE description of all primitives as Radix is stale. Preserve host
keyboard/focus patterns and localize English strings through plugin namespace.
Remote access to non-exported UI helpers is an integration question still to prove.
No separate Redux clinical store or authentication account is justified.

[index.tsx:35](https://github.com/ohcnetwork/care_fe/blob/ce84840af1d125808d0f202285c530648d00da0b/src/index.tsx#L35)
exposes CARE_API_URL, AuthUserContext and CORE_ENV. The host uses
[Bearer from localStorage:89](https://github.com/ohcnetwork/care_fe/blob/ce84840af1d125808d0f202285c530648d00da0b/src/Utils/request/utils.ts#L89)
and refreshes its own tokens. This is an inspected host fact, not permission to
store viewer credentials or PHI in URLs/storage. Mint a separate scoped viewer
session using authorized host requests; verify HttpOnly cookie or supported header
integration separately. Do not send host JWTs to an Orthanc origin.

[Query persistence:46](https://github.com/ohcnetwork/care_fe/blob/ce84840af1d125808d0f202285c530648d00da0b/src/Utils/request/queryClient.ts#L46)
only persists queries with `meta.persist === true`. Imaging must leave that unset,
include trusted session/deployment/archive/study scope in cache keys, and clear
in-memory data on logout/scope changes. The [service worker:13](https://github.com/ohcnetwork/care_fe/blob/ce84840af1d125808d0f202285c530648d00da0b/src/service-worker.ts#L13)
pre-caches build assets with no runtime image route visible in this source. A
browser test must still verify actual cache/storage after image access; this static
inspection is not proof that no PHI can persist anywhere in the host.

## Gap FE-01 and smallest separate core PR proposal

Current [ServiceRequestAction mount:81](https://github.com/ohcnetwork/care_fe/blob/ce84840af1d125808d0f202285c530648d00da0b/src/pages/Facility/services/serviceRequests/components/DiagnosticReportItem.tsx#L81)
exists inside each report item and receives only serviceRequestId. The order
[page:256](https://github.com/ohcnetwork/care_fe/blob/ce84840af1d125808d0f202285c530648d00da0b/src/pages/Facility/services/serviceRequests/ServiceRequestShow.tsx#L256)
has no direct plugin mount. A study may exist before a report, so using this report
slot alone cannot provide the required order-level upload/viewer launch.

Released v3.0.32 [manifest:82](https://github.com/ohcnetwork/care_fe/blob/0095bdde06670b3fd1cde1870199dcdfc0abf887/src/pluginTypes.ts#L82)
lacks both ServiceRequestAction and DiagnosticReportOverride, and lacks encounter
widgets/file tabs. It supports generic routes, PatientHomeActions, EncounterActions
and encounterTabs. A dedicated imaging route is possible in principle without
patching core, but released ordering/report UI integration is a real gap.

Proposed separate FE PR (not implemented): add a generic **ServiceRequestActions**
slot directly after the request header, independent of report count, with typed
`serviceRequestId`, `facilityId`, patient ID if available from authorized record,
and `readOnly`/status context. Keep legacy ServiceRequestAction unchanged for other
plugins. For released targets, add the same narrow additive slot and tests rather
than transplant develop's router or override engine. No imaging-specific dependency
or permissions inside core UI. No DOM/CSS sibling manipulation.

Before acceptance, test with Playwright: zero/one/multiple reports (slot once per
order), plugin disabled (unchanged core page), second plugin enabled (both render),
failed plugin boundary, keyboard/focus, locale, unavailable/no-access state, no
credential/PHI persistence, and server denial when URL/UI is bypassed. Tests in
`tests/discovery/test_frontend_contract.py` characterize present source gaps; they
are not substitutes for this proposed runtime test suite.

## Host checks to use when implementation exists

`npm ci`; `npm run typecheck`; `npm run lint`; `npm run test:unit`; `npm run build`;
relevant `npm run playwright:test -- tests/...` against an isolated synthetic host
backend. Current [CI unit:19](https://github.com/ohcnetwork/care_fe/blob/ce84840af1d125808d0f202285c530648d00da0b/.github/workflows/unit-tests.yml#L19)
uses Node24/npm ci; [lint:30](https://github.com/ohcnetwork/care_fe/blob/ce84840af1d125808d0f202285c530648d00da0b/.github/workflows/linter.yml#L30)
also checks knip. [Playwright workflow:27](https://github.com/ohcnetwork/care_fe/blob/ce84840af1d125808d0f202285c530648d00da0b/.github/workflows/playwright.yaml#L27)
uses a companion backend ref (`develop` by default), builds frontend and shards
Chromium tests. That moving default is not a released compatibility matrix. For
care_imaging CI pin both source SHAs explicitly and prove install/disable and
existing relevant tests before declaring either pair supported.

Reproduce static evidence from the monorepo root:

```sh
CARE_FE_SOURCE=/workspace/host-references/care_fe python -m unittest discover -s tests/discovery -p test_frontend_contract.py -v
```

All eight assertions are source characterization only. Runtime host compatibility,
visual accessibility, report editing/signing, remote UI helper reuse, concurrent
plugin behavior and viewer security remain unverified.
