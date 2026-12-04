# CARE backend discovery — M0

Inspected 2026-12-04. Reference checkout only; no CARE files, data, plugins or
configuration changed. No prohibited radiology repository was read/imported.

## Revision and evidence boundary

The inspected default branch (`develop`) is
[`cdc603dd0fef1d3e8977fcad92c8e888fe20c1f0`](https://github.com/ohcnetwork/care/tree/cdc603dd0fef1d3e8977fcad92c8e888fe20c1f0),
commit date 2026-12-02. Read `CLAUDE.md`; no `AGENTS.md` found with
`rg --files -g AGENTS.md -g CLAUDE.md`. This is an exact **discovery pin**,
not a demonstrated released-host compatibility pin.

GitHub releases/latest returned public non-prerelease `v3.0.0`, published
2025-02-12, target `develop`, on 2026-12-04. `git ls-remote --tags origin`
resolved these release candidates:

| Host candidate | Exact commit | Validation |
| --- | --- | --- |
| CARE `v3.0.0` | `52e2e1fbba44c5b6a6213741f3d757818c6b7836` | Public release observed; not inspected or run |
| CARE `v3.0.12` / `v25.1.0` | `af235f7d1aff7adfa77b3007d2b747bcc22a9c41` | Tags observed; not a tested release pair |
| CARE `develop` | `cdc603dd0fef1d3e8977fcad92c8e888fe20c1f0` | Source probes only |

The released host matrix remains blocked: today's default source cannot be
represented as compatible with the older release. Select the deployment target
and inspect/test both hosts at the chosen release pins before claiming support.
The release workflow creates draft releases on production pushes
([release.yml:20–56](https://github.com/ohcnetwork/care/blob/cdc603dd0fef1d3e8977fcad92c8e888fe20c1f0/.github/workflows/release.yml#L20-L56));
public `releases/latest` and existing tags are different evidence.

## Verified extension contracts

| Concern | Inspected contract and implication |
| --- | --- |
| Installation | `Plug(name, package_name, version, configs)`; default version is mutable `@main`, so imaging must supply an exact artifact version. `ADDITIONAL_PLUGS` JSON adds plugs; installer pip-installs package name + version. [plug.py:4–29](https://github.com/ohcnetwork/care/blob/cdc603dd0fef1d3e8977fcad92c8e888fe20c1f0/plugs/plug.py#L4-L29), [manager.py:18–50](https://github.com/ohcnetwork/care/blob/cdc603dd0fef1d3e8977fcad92c8e888fe20c1f0/plugs/manager.py#L18-L50) |
| Django registration | `PLUGIN_APPS = manager.get_apps()` appended to `INSTALLED_APPS`; config available in `PLUGIN_CONFIGS`. App name `care_imaging` supports normal Django `AppConfig` discovery. [base.py:174–181](https://github.com/ohcnetwork/care/blob/cdc603dd0fef1d3e8977fcad92c8e888fe20c1f0/config/settings/base.py#L174-L181) |
| URLs | Each app's `<plug>.urls` mounted at `/api/<plug>/`; `/api/care_imaging/` is therefore supported by inspected source. Core APIs are `/api/v1/`. [urls.py:65](https://github.com/ohcnetwork/care/blob/cdc603dd0fef1d3e8977fcad92c8e888fe20c1f0/config/urls.py#L65), [urls.py:111–112](https://github.com/ohcnetwork/care/blob/cdc603dd0fef1d3e8977fcad92c8e888fe20c1f0/config/urls.py#L111-L112) |
| Permission registration | `PermissionController.register_permission_handler`; permissions cached globally by enum member name. [permissions/base.py:116–143](https://github.com/ohcnetwork/care/blob/cdc603dd0fef1d3e8977fcad92c8e888fe20c1f0/care/security/permissions/base.py#L116-L143) |
| AuthZ integration | `AuthorizationController.register_override_controller`; dispatch discovers `can_`/`get_` methods and caches by method name, later registration overrides earlier names. Use unique imaging method names; don't override clinical rules incidentally. [authorization/base.py:72–117](https://github.com/ohcnetwork/care/blob/cdc603dd0fef1d3e8977fcad92c8e888fe20c1f0/care/security/authorization/base.py#L72-L117) |
| Scope | Host authorization uses encounter/location organization caches and `FacilityOrganizationUser`; facility is an authorization domain, not a tenant resolver. `can_read_service_request`, `can_write_service_request`, and report equivalents exist. [service_request.py:9–107](https://github.com/ohcnetwork/care/blob/cdc603dd0fef1d3e8977fcad92c8e888fe20c1f0/care/security/authorization/service_request.py#L9-L107) |
| Role registration | `RoleController.register_role` appends plugin roles. [role.py:124–127](https://github.com/ohcnetwork/care/blob/cdc603dd0fef1d3e8977fcad92c8e888fe20c1f0/care/security/roles/role.py#L124-L127) |
| Resource extensions | Registry exists, but `ExtensionResource` has no `service_request`, `diagnostic_report`, or `activity_definition`; don't invent those extension slots. [extensions/base.py:10–20](https://github.com/ohcnetwork/care/blob/cdc603dd0fef1d3e8977fcad92c8e888fe20c1f0/care/emr/extensions/base.py#L10-L20) |
| Devices | Reuse host Device facility/location registry. `DeviceTypeRegistry.register` requires `DeviceTypeBase`; transaction-aware create/update hooks are documented. AE titles, certificates and edge queue semantics need plugin-owned related configuration. [device.py:7–38](https://github.com/ohcnetwork/care/blob/cdc603dd0fef1d3e8977fcad92c8e888fe20c1f0/care/emr/models/device.py#L7-L38), [device_registry.py:1–49](https://github.com/ohcnetwork/care/blob/cdc603dd0fef1d3e8977fcad92c8e888fe20c1f0/care/emr/registries/device_type/device_registry.py#L1-L49) |

## Tenancy, authentication and transactions — P0 finding

The inspected settings define **one** `default` database from `DATABASE_URL`,
`ATOMIC_REQUESTS=True`, one Redis location and no tenant-specific cache prefix
([base.py:101–132](https://github.com/ohcnetwork/care/blob/cdc603dd0fef1d3e8977fcad92c8e888fe20c1f0/config/settings/base.py#L101-L132)).
Middleware has auth/session/audit but no tenant router
([base.py:225–239](https://github.com/ohcnetwork/care/blob/cdc603dd0fef1d3e8977fcad92c8e888fe20c1f0/config/settings/base.py#L225-L239)).
Celery uses a process settings module and task autodiscovery, no establish/clear
tenant context hooks
([celery_app.py:5–18](https://github.com/ohcnetwork/care/blob/cdc603dd0fef1d3e8977fcad92c8e888fe20c1f0/config/celery_app.py#L5-L18)).
Search of tracked Python sources excluding migrations/tests for `tenant`,
`Tenant`, `DATABASE_ROUTERS`, `ContextVar`, `task_prerun`, `task_postrun` found no
tenant implementation. This is absence evidence for this revision, not a proof
that arbitrary deployment overlays are safe or unsafe.

Production auth is JWT only
([production.py:3–5](https://github.com/ohcnetwork/care/blob/cdc603dd0fef1d3e8977fcad92c8e888fe20c1f0/config/settings/production.py#L3-L5));
the custom JWT implementation checks token invalidation and then SimpleJWT,
with no tenant binding
([authentication.py:14–31](https://github.com/ohcnetwork/care/blob/cdc603dd0fef1d3e8977fcad92c8e888fe20c1f0/config/authentication.py#L14-L31)).
User identity is therefore authenticated within its configured deployment.

**Decision:** M1 must use separate CARE web/worker deployments, clinical DBs,
archive services/DBs/buckets, Redis/broker namespaces or instances, signing keys,
and network/service credentials per tenant. A fixed administrator-controlled
deployment tenant ID is the trusted context. The frontend cannot supply one.
Shared-runtime database switching is unsupported until independently designed
and tested. Merely adding `tenant_id` to imaging models cannot isolate core data.
No shared-worker claim is permitted. The two-tenant collision fixture must run
two separately configured host runtimes and demonstrate authentication separation.

`ATOMIC_REQUESTS` covers normal view execution; streaming iterators execute
outside a request transaction. Ingestion acknowledgment and outbox state must
commit before dispatch. Core create/update mixins already use `transaction.atomic`
around saving models
([base.py:89–120](https://github.com/ohcnetwork/care/blob/cdc603dd0fef1d3e8977fcad92c8e888fe20c1f0/care/emr/api/viewsets/base.py#L89-L120),
[base.py:172–192](https://github.com/ohcnetwork/care/blob/cdc603dd0fef1d3e8977fcad92c8e888fe20c1f0/care/emr/api/viewsets/base.py#L172-L192)).
No order lifecycle/outbox registry was found. A plugin can use Django signals,
but must write its outbox in the same DB transaction, use `on_commit` only as a
wakeup, reject draft/proposal/do-not-perform rows, and reconcile missed updates
(bulk updates bypass signals). Do not infer authorization from every model save.

## Clinical resources and API behavior

- `ServiceRequest` already stores facility, patient, optional encounter, priority,
  status, intent, ActivityDefinition/HealthcareService, locations and requester
  ([model:7–47](https://github.com/ohcnetwork/care/blob/cdc603dd0fef1d3e8977fcad92c8e888fe20c1f0/care/emr/models/service_request.py#L7-L47)).
  Creation API requires an encounter, although the model allows null. Its current
  authorizer dereferences the encounter without a null guard. Unordered imports
  must not fabricate orders or pass null-encounter orders through this API.
- Service request statuses are `draft`, `active`, `on_hold`, `entered_in_error`,
  `ended`, `completed`, `revoked`; intent includes `order`; priority includes
  `stat`. [spec.py:34–74](https://github.com/ohcnetwork/care/blob/cdc603dd0fef1d3e8977fcad92c8e888fe20c1f0/care/emr/resources/service_request/spec.py#L34-L74).
  Completion and cancellation are explicit authorized actions, with cancellation
  updating charge items transactionally. Keep fulfillment separate.
  [viewset:270–306](https://github.com/ohcnetwork/care/blob/cdc603dd0fef1d3e8977fcad92c8e888fe20c1f0/care/emr/api/viewsets/service_request.py#L270-L306).
- ActivityDefinition has imaging **classification**, body site, locations,
  result requirements, healthcare service and billing definitions
  ([spec.py:44–79](https://github.com/ohcnetwork/care/blob/cdc603dd0fef1d3e8977fcad92c8e888fe20c1f0/care/emr/resources/activity_definition/spec.py#L44-L79)).
  Caution: `convert_ad_to_sr` currently copies `activity_definition.category`
  (a ResourceCategory FK) into SR's category rather than classification, while
  SR spec expects enum category. This path needs a runtime regression test before
  claiming imaging catalogue compatibility. New orders begin draft/proposal/routine
  ([conversion:18–35](https://github.com/ohcnetwork/care/blob/cdc603dd0fef1d3e8977fcad92c8e888fe20c1f0/care/emr/resources/activity_definition/service_request.py#L18-L35)).
- Core routes: `/api/v1/facility/{facility_external_id}/service_request/`,
  `/api/v1/facility/{facility_external_id}/activity_definition/`,
  `/api/v1/patient/{patient_external_id}/diagnostic_report/`, verified nested router
  registrations [api_router.py:369–383](https://github.com/ohcnetwork/care/blob/cdc603dd0fef1d3e8977fcad92c8e888fe20c1f0/config/api_router.py#L369-L383),
  [api_router.py:505–509](https://github.com/ohcnetwork/care/blob/cdc603dd0fef1d3e8977fcad92c8e888fe20c1f0/config/api_router.py#L505-L509).
- Order listing requires location or encounter and performs contextual auth;
  patient filter alone is insufficient. [viewset:225–268](https://github.com/ohcnetwork/care/blob/cdc603dd0fef1d3e8977fcad92c8e888fe20c1f0/care/emr/api/viewsets/service_request.py#L225-L268).
- Default API permissions are IsAuthenticated plus CareAuthentication; the latter
  permits by default unless a `permissions_controller` exists, so plugin views
  must explicitly call authorization. Pagination is limit/offset, default 14,
  max 200, response `{count, results}`. [base.py:398–419](https://github.com/ohcnetwork/care/blob/cdc603dd0fef1d3e8977fcad92c8e888fe20c1f0/config/settings/base.py#L398-L419),
  [permission_class.py:9–12](https://github.com/ohcnetwork/care/blob/cdc603dd0fef1d3e8977fcad92c8e888fe20c1f0/care/security/utils/permission_class.py#L9-L12),
  [care_pagination.py:5–9](https://github.com/ohcnetwork/care/blob/cdc603dd0fef1d3e8977fcad92c8e888fe20c1f0/care/utils/pagination/care_pagination.py#L5-L9).

## Report integrity gap and separate core proposal

DiagnosticReport has a ServiceRequest FK and content fields; no signature,
version chain or amendment reason columns
([model:6–21](https://github.com/ohcnetwork/care/blob/cdc603dd0fef1d3e8977fcad92c8e888fe20c1f0/care/emr/models/diagnostic_report.py#L6-L21)).
Only `registered`, `partial`, `preliminary`, `final` statuses exist
([spec.py:22–52](https://github.com/ohcnetwork/care/blob/cdc603dd0fef1d3e8977fcad92c8e888fe20c1f0/care/emr/resources/diagnostic_report/spec.py#L22-L52)).
The report viewset's `authorize_update` checks general write permission;
it does not block changed final content or status demotion
([viewset:97–105](https://github.com/ohcnetwork/care/blob/cdc603dd0fef1d3e8977fcad92c8e888fe20c1f0/care/emr/api/viewsets/diagnostic_report.py#L97-L105)).
It inherits the unrestricted `perform_update`. Final observations are separately
guarded in `upsert_observations`; that guard does not protect report conclusion.
`EMRBaseModel.history` is JSON, not an immutable version service; base update even
contains a TODO for historical data.

Executable evidence: `test_gap_final_report_authorization_and_save_accept_changed_content`
extracts and executes **unchanged upstream method ASTs**, with a permitted user,
an in-memory final report and DB transaction/save doubles. Save is called with
changed final content. This demonstrates the method-level gap; it is not a Django
API regression run and must not be counted as the clinical acceptance gate.

The proposed real host tests are stored at
[`../proposals/test_diagnostic_report_final_content.py`](../proposals/test_diagnostic_report_final_content.py).
Target in a separate CARE PR: `care/emr/tests/test_diagnostic_report_final_content.py`.
They require both final conclusion edits and demotion to be rejected with 400
even for a superuser. They are **not executed** here. Smallest core change:
transactional locked final-state content guard applied to all report update
paths; ordinary draft/preliminary edits continue. Add a separate generic
versioned amendment/signing contract with actor/reason and concurrency tests;
do not represent general write permission as signature authority. No core patch
is included in this M0 work. Clinical policy must define sign/amend roles and
the allowed content/status/version behavior before claiming final workflow.

Audit integration also needs explicit plugin access events: core middleware
bypasses GET and receivers ignore non-request saves
([middleware.py:80–86](https://github.com/ohcnetwork/care/blob/cdc603dd0fef1d3e8977fcad92c8e888fe20c1f0/care/audit_log/middleware.py#L80-L86),
[receivers.py:138–156](https://github.com/ohcnetwork/care/blob/cdc603dd0fef1d3e8977fcad92c8e888fe20c1f0/care/audit_log/receivers.py#L138-L156)).
It logs field changes; do not send raw DICOM/token values through generic model
audit fields. Frame reads and worker events need structured non-PHI audit IDs.

## Dependency, test and CI conventions

Pipenv `Pipfile` + `Pipfile.lock`, Python 3.13, Django 6.0, DRF 3.16.1,
Pydantic 2.12.5, Celery 5.6.0, psycopg 3.3.2 at the discovery pin.
Use lock contents for full dependencies, not these abbreviated direct versions.
Do not install core requirements into the imaging proof Python environment.

`CareAPITestBase` is the host API test base, uses model_bakery, role and org
fixtures, DRF force_authenticate. It globally stubs valueset validation, so
passing tests do not prove clinical code/valueset conformance
([tests/base.py:15–22](https://github.com/ohcnetwork/care/blob/cdc603dd0fef1d3e8977fcad92c8e888fe20c1f0/care/utils/tests/base.py#L15-L22)).
Use `make test path="care.emr.tests.test_<module>"`; CI builds Docker, starts
Postgres/Redis/MinIO/backend, then `make checkmigration`, `make load-fixtures`,
`make test-coverage`
([reusable-test.yml:50–77](https://github.com/ohcnetwork/care/blob/cdc603dd0fef1d3e8977fcad92c8e888fe20c1f0/.github/workflows/reusable-test.yml#L50-L77)).
Ruff uses Python 3.13 target, 88 chars. Backend PR title convention is
`[ENG-<number>] ...`; no issue number was fabricated.

## Reproduction and current limits

```sh
export CARE_SOURCE=/workspace/host-references/care
python -m unittest discover \
  -s tests/discovery -p test_backend_contract.py -v
git -C "$CARE_SOURCE" status --short
```

Eight source/method probes passed during M0. They verify source facts and expose
gaps; they do not install/disable the new plugin, run migrations, prove tenant
isolation, run the CARE regression suite or prove release compatibility. Those
gates remain open. M1 expansion must stop at the documented assumptions above.
