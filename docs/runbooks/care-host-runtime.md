# Local CARE integration runtime

This profile contains generated synthetic data only. It uses exact discovery
commit `cdc603dd0fef1d3e8977fcad92c8e888fe20c1f0` with separately reviewable generic
core patches, not a released-host compatibility claim or production deployment.
Keep the read-only checkout in `host-references/care`; all core modifications and
the application environment live in `integration/care` outside this monorepo.

## Startup components

`scripts/host_bootstrap.sh` prepares Python 3.13.18 and Pipenv 2025.0.4, installs
the exact host `Pipfile.lock` runtime/development categories, starts the pinned
PostgreSQL 17 / Redis 7.4 Compose profile, creates synthetic application roles,
applies migrations and collects static files. The managed Docker socket is
explicitly `/var/run/docker.sock`. It does not call the host plugin installer or
modify existing deployments or plugin lists.

If this Debian Cloud image lacks `pg_config`, `scripts/host_toolchain.py` extracts
the Debian `libpq-dev` package matching the installed `libpq5` 17.12 into a user
directory and verifies SHA256. It changes no system packages. Other systems
should install their matching development package normally. This helper is
deliberately limited to Debian 13 x86_64.

After applying the reviewed core patches and installing the imaging backend
editable package, run plugin migrations and seed commands with `ADDITIONAL_PLUGS`
set only for the new runtime. The unified integration setup owns the sequence;
the host scripts do not automatically patch a preexisting checkout.

## Two fixed deployments

| Process | Clinical database / role | Cache / broker | Private HTTP | Archive |
| --- | --- | --- | --- | --- |
| synthetic-a | care_imaging / care_imaging_app | Redis DB0 / DB1 | 127.0.0.1:9000 | 127.0.0.1:8043 |
| synthetic-b | care_imaging_b / care_imaging_b_app | Redis DB2 / DB3 | 127.0.0.1:9002 | 127.0.0.1:8044 |

Each process receives its configured tenant ID, distinct Django signing key,
archive identity/credentials, and private quarantine directory. The start script
rejects a runtime database whose name does not match its selected deployment.
The clinical DB roles are not superusers and `PUBLIC CONNECT` is revoked on
each tenant database. The local roles have `CREATEDB` solely for Django tests;
remove this privilege in production. Known Compose development credentials are
restricted to this synthetic profile.

These are independent configured CARE processes, not verified shared-runtime
database routing. Redis logical DBs do not provide production credential
isolation. Both processes share a development OS account; this does not prove
independent production service identities or secret access boundaries.

```sh
CARE_IMAGING_ARCHIVE_PROFILE=enterprise bash scripts/host_start.sh
CARE_IMAGING_TENANT=synthetic-b CARE_IMAGING_ARCHIVE_PROFILE=enterprise \
  bash scripts/host_start.sh
```

`host_runtime.py` reads generated archive secret files without printing them and
launches Django's **development** server on loopback with `--noreload`. Tracked
PID/log files are `artifacts/runtime/host-synthetic-{a,b}.{pid,log}`. A successful
launch message is not readiness: verify `/ping/` and an authenticated imaging
request. The runner rejects duplicate live PIDs; stop only the matching tracked
development process when restarting after source changes.

The runner generates ignored `care_integration_settings.py`, inheriting the
host's local settings. It trusts `X-Forwarded-Proto: https` from the local ingress
so viewer cookies receive `Secure` through the authenticated TLS preview. The
ingress must strip/set routing headers; no backend port is exposed publicly.
Modern self-hosted OHIF uses the scoped datasource extension and a bootstrap
configuration URL. Binary frames use the configured Nginx internal acceleration
prefix `/_care_imaging_archive/` after backend authorization. Direct local API
tests use the unaccelerated response path by omitting that runtime-only setting.

## Test commands and evidence

```sh
bash scripts/host_manage.sh test care.emr.tests.test_diagnostic_report_integrity \
  --keepdb --noinput
bash scripts/host_manage.sh test care.users.tests.test_jwt_logout_signal \
  --keepdb --noinput
bash scripts/host_manage.sh test --keepdb --parallel 4 --shuffle --noinput
bash scripts/host_manage.sh makemigrations --check --dry-run
```

`host_manage.sh test` explicitly selects the host's test settings. Test caches
use the host's randomized test prefix. Independent plugin security tests use
base DB `care_imaging_security` and its separate test DB to avoid concurrent
flush/migration interference with the core suite. Override `DATABASE_URL` after
sourcing the environment when invoking that independent runner.

Logs are under `artifacts/host/`: exact Pipenv sync, system/schema checks,
migrations, collection of static files, focused regressions and the full suite.
The catalogue regression first reproduced the classification/category mismatch;
the evidence is `catalogue-before.log`. `report-integrity.log` contains the
passing report registry, amendment, immutability and concurrency cases. Report
finalization records actor/time metadata; this is not a cryptographic signature
or evidence of approved jurisdiction-specific signing policy.

The full plugin-disabled core suite passed **2,992 tests in 549.988 seconds**
with four workers and shuffle seed `8037165706`, recorded in
`artifacts/host/full-core-after-static.log`. The initial run's sole error was
an uncollected favicon manifest in the host's error-page template. Collecting
static assets, rerunning the affected 11-test module, and rerunning the full
suite with the same seed resolved that environment setup error.

## Security-refreshed integration baseline

The later six-patch series refreshes the host's exact dependency lock to Django
6.0.8 and DRF 3.18.2, fixes logout invalidation lifetime, and handles authorized
ServiceRequests without encounters. A separate environment passed the complete
3,004-test suite in 365.639 seconds (same seed). The live synthetic A/B processes
were then synchronized to the identical lock at a coordinated writer checkpoint;
all 160 applicable versions matched, pydicom was updated to 3.0.2, and all nine
prepared-runtime health checks passed. The security-only live audit found zero known advisories in 162 audited
packages (164 listed; editable first-party plugin and custom magic skipped).
Clinical records, credentials, database/cache namespaces and
maintained Seaweed archive endpoints were preserved.

The seventh patch replaces the inherited Python 3.12-only custom magic artifact
with official PyPI python-magic 0.4.27 and explicit Linux libmagic. The final
isolated environment passed pip check, real PDF detection, 27 file/referral API
tests and all 3,004 core tests in 400.332 seconds. Its audit covered 163 packages,
skipping only the editable first-party plugin, with zero known advisories.

The final coordinated live update passed ten stages in 40.383 seconds: native
package sync/check/smoke, each tenant's migration 0003, permission registration
and narrow trusted synthetic protocol configuration, then web restart. No full
seed command ran. Staff fixtures are private separate users; existing clinical
states, reports, images and doctor credentials were preserved. Both tenants
retained separate database/cache namespaces and six tenant-bound mode 0600
protocol mappings. All 160 applicable lock versions match; final live pip check
and native MIME smoke pass. Final live audit: 164 listed, 163 audited, only the
editable first-party package skipped, zero known advisories. A fresh live SBOM
was generated. All nine health checks and prepared `up` replay pass.

Exact pins, the Anymail SES compatibility decision and evidence are in
[ADR 0007](../adr/0007-python-security-baseline.md), `host-changes/care/series.json`
and ignored `artifacts/supply-chain/security-upgrade/`. New CARE Docker image
builds and a clean-machine complete bootstrap were not run. Released-host
compatibility, other native platforms and production deployment remain separate
gates. Final HTTP/browser results are recorded by the independent security tests.

## Private local signing keys before source publication

The live synthetic A/B deployments now use separate random 64-byte signing
keys, stored only in ignored `artifacts/runtime/signing/synthetic-a.key` and
`synthetic-b.key`. The directory is mode 0700 and files are mode 0600.
`host_signing_keys.py` creates them atomically once and reuses them; its CLI
prints only the path. It rejects symlinks, unknown tenants, unsafe permissions
and malformed files. `host_env.sh` reads the fixed tenant file and rejects an
inherited mismatch; `host_runtime.py` validates the same binding before launch.
There is no fallback to published example keys or SECRET_KEY_FALLBACKS.

Preserve these private files across ordinary restarts. Do not delete keys as a
demo reset. Planned signing-key replacement requires a coordinated web stop,
audited viewer-grant revocation and restart, followed by fresh logins. The
maintenance entry point accepts an explicit revocation reason:

```sh
python scripts/restart_synthetic_hosts.py --profile seaweed \
  --revoke-viewers-reason 'Planned local signing-key replacement'
```

For the pre-publication replacement, old access and refresh JWTs were captured
privately, A/B web was stopped once, outstanding viewer grants were revoked,
and both processes restarted. Old access/refresh JWTs then returned 403; fresh
logins returned 200, new viewer grants 201 and authorized metadata 200 with 16
instances per tenant. Wrong-tenant fresh JWTs returned 403. All nine health
checks passed. Sixteen focused key/trust tests, Ruff and shell checks passed.
Sanitized evidence is in `docs/evidence/private-signing-local.json`; raw tokens
and key material remain ignored and were never printed.

Django signing keys protect token/session/reset-token integrity. CARE password
hashes, clinical records, Orthanc objects, S3 credentials, backup encryption
keys and edge credential hashes do not derive from them. This replacement did
not require a clinical migration or change existing passwords/storage/edge
credentials. Viewer grants use independent random capabilities, so explicit
revocation was necessary. This is local synthetic runtime provisioning, not a
production secret-manager implementation.
