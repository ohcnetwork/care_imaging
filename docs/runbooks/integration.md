# One-command local synthetic integration

`scripts/integration.sh` coordinates the pinned CARE/backend/frontend/viewer and
tenant archive profiles. It is a local development orchestrator, not a production
deployment tool. It never calls CARE's plugin installer, changes an existing
deployment's plugin list, resets databases, deletes volumes, resets Git edits,
publishes artifacts or opens public archive ports.

The current frontend defaults to CARE's native ServiceRequest/report workflow,
with one image action. Historical custom worklists are retained in source but
are not registered. The prepared synthetic host now has an explicit trusted
patient issuer per deployment, and native order modality is configured through
the private tenant-bound protocol file. See the
[native journey guide](../../tests/e2e/native-workflow.md) and
[middleware setup](../../edge/README.md). Existing seed records are preserved;
this change does not rerun or reset them.

```sh
bash scripts/integration.sh setup
bash scripts/integration.sh up
bash scripts/integration.sh status
```

## Storage gate and historical fixture

The default requires the maintained Seaweed profile to have passed local
validation. Its committed `scripts/storage/profile.json` must say
`provider: seaweedfs`, `validation: validated-local`, reference the real start
script and generated secret/fixture paths. If that proof is absent, setup/up
stop before changing services; they never silently build archived MinIO.

The historical compatibility fixture requires an explicit opt-in:

```sh
bash scripts/integration.sh up --historical-minio-lab
```

Both stacks may coexist. The orchestrator determines the active CARE provider
from each tracked CARE process's selected archive endpoint, not from Docker
container presence. A mismatched or mixed provider is rejected. Switching a
populated deployment requires an independently reviewed synthetic copy/cutover;
`up` will not reinterpret existing clinical archive references automatically.

## What setup does

On a fresh supported Linux workspace with Docker, Git, uv, Node 24, native
libmagic (Debian/Ubuntu `libmagic1`) and network access, setup uses the existing verified component commands to:

1. Fetch the pinned CARE and CARE FE discovery references. The
   [native reporting frontend](../../host-changes/care_fe/README.md) uses a
   separate checkout of the reporting commit in `integration/care_fe`. Apply
   only the patches listed in each integration manifest. Setup stops on a
   dirty checkout or an unexpected revision and preserves existing work.
2. Install the proof lock and the host's exact Pipenv dependencies using the
   host bootstrap script, verify real native MIME detection, then start only the
   synthetic PostgreSQL/Redis profile.
3. Build the independent backend wheel, verify its license notice and install
   it directly into the isolated host environment. The CARE plugin installer is
   not invoked. Only `care_imaging` is enabled in the child process configuration.
4. Start the selected validated archive profile, migrate each tenant's separate
   CARE database and register permissions/valuesets.
5. Seed generated data only when its private manifest is absent **and** the
   target contains no users/patients. Existing manifests, final reports,
   credentials, workflow records and image acquisitions are preserved.
6. Run pinned `npm ci`, regenerate typed API clients from the committed OpenAPI
   contract, build the frontend remote and pinned CARE frontend, then build the
   reviewed upstream OHIF mode/extension graph without AI packages. Frontend
   error telemetry is explicitly unconfigured; API and remote routes are same origin.
7. Start the private CARE processes, remote asset preview and native ingress,
   then record completed setup only after health checks succeed.

Setup records input fingerprints. Replaying an unchanged completed setup reuses
it through `up`; it does not rerun fixtures. A changed/incomplete setup refuses
to rebuild while tracked CARE web processes are active. Coordinate a stable
window and deliberately stop only owned development processes before rebuilding.
The orchestrator does not guess when active clinical/UI tests can be interrupted.

## What up and status do

`up` starts missing prepared web/asset/ingress processes. It does not rebuild,
restart a healthy process, reseed data, migrate databases or restart archives.
An unknown occupied port is an error; no unrelated listener is killed. Archive
startup/recovery remains an explicit setup/provider operation. Existing healthy
processes are preserved, and CARE web must match its private PID record.

`status` reads readiness endpoints and selected non-secret routing metadata from
the tracked processes. It performs no login and prints no passwords, tokens,
cookies or secret environment values. Archive health uses fixed loopback targets,
private operator credentials and no HTTP redirects. It also reports whether a
fresh setup completion record exists; healthy manually prepared services are
not misrepresented as a freshly executed bootstrap.

Private process/log/state records are under `artifacts/integration-runtime/`.
CARE web PID/log files remain under `artifacts/runtime/`; the native ingress
retains `artifacts/preview/nginx.pid`. Unknown services are never adopted for
shutdown. There is no automatic destructive down/reset command.

Inherited production/unknown database or Redis URLs and an alternate host
checkout path are rejected before mutations. The only permitted clinical
database destinations are the known synthetic role/name pairs at loopback
PostgreSQL port 55432; each child gets its own fixed tenant database, Redis
namespace and private persistent signing key. Signing files are generated once
under ignored artifacts/runtime/signing, with directory 0700/files 0600, and
inherited key mismatches are rejected. Existing published example keys are not
used by the running preview. This is not shared-runtime tenant routing.

## Executed validation and limits

On the already prepared machine, these actual commands passed:

```sh
python scripts/integration.py status
python scripts/integration.py up --historical-minio-lab
python scripts/integration.py up
```

All nine checks were healthy: two CARE processes, two private archives, the
remote asset server, two preview routes and two authenticated-API denial checks.
The up result recorded `actions: []`; the existing CARE PIDs were unchanged.
The later maintained-provider `up` recovered a defunct frontend remote asset
server from its existing build (`actions: ["started-frontend-remote"]`) and all
nine checks passed. It did not restart CARE/archive services or modify data.
The recovery was observed in the command stdout. The historical no-op replay
is retained in `artifacts/integration-runtime-up-prepared.json`; a subsequent
maintained-provider no-op replay is retained in
`artifacts/integration-runtime/up-final-native-pending.json` (all nine checks,
`actions: []`, CARE PIDs unchanged). No data was reseeded and no broad build
ran during these prepared-runtime checks.

The final native/package/protocol cutover was followed by another actual
`python scripts/integration.py up`. Its record is
`artifacts/integration-runtime/up-final.json`: all nine checks passed,
`actions: []`, and CARE A/B PIDs remained 279440/279446. The seven local safety
tests and seven Helm template tests also passed (`artifacts/operations-final.log`).
The synthetic runtime supplies a separate trusted, tenant-bound CT catalogue
file per deployment. Missing mappings do not infer CT from an imaging title.

**The complete setup command has not been executed on a clean machine.** The
component builds/tests, actual clinical UI workflow and prepared-runtime replay
are separate evidence. Network restrictions, disk requirements, package tools,
provider provisioning and clean-machine sequencing still need an independent
fresh bootstrap run before claiming that gate. No released-host compatibility,
production deployment or clinical certification is asserted by this orchestrator.
