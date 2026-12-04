# ADR 0007: Refresh the isolated CARE Python security baseline

Status: Accepted for the synthetic integration; separate generic CARE patch.
No production upgrade or upstream publication was performed.

## Evidence and decision

The pinned discovery host remains upstream commit
`cdc603dd0fef1d3e8977fcad92c8e888fe20c1f0`. Its initial installed environment
reported 119 known advisories affecting nine packages under `pip-audit==2.9.0`.
The source baseline was retained for comparison. Exact released PyPI candidates
were resolved with Pipenv, rather than suppressing advisories or relaxing pins.

| Package | Selected version |
| --- | --- |
| Authlib | 1.9.1 |
| cryptography | 50.0.0 |
| Django | 6.0.8 |
| Django REST framework | 3.18.2 |
| Pillow | 13.0.0 |
| PyJWT | 2.15.0 |
| urllib3 | 2.8.0 |
| Werkzeug | 3.1.9 |
| django-anymail | 15.1 with amazon-ses extra |
| python-magic | 0.4.27 official universal wheel |

The resulting Pipfile.lock hash is
`0c585373c778ef58cb7088dbf78d327cb952fe8b34958cf9c6f8fa706c164696`.
The committed lock records the complete transitive resolution and artifact hashes.
The new plugin independently selects pydicom 3.0.2.

Anymail is explicitly pinned to its official 15.1 release: 15.2 and the checked
15.3 release introduce `amazon-s3-encryption-client-python==4.0.0` through their
SES extra; that client requires cryptography below 49 and conflicts with the
selected security fix. Version 15.1 retains the boto3 SES integration without
that client. This is a documented compatibility constraint, not an unbounded
fallback. The local runtime uses console email, tests use the host test backend;
AWS SES delivery was not exercised and is outside the demonstrated support.
A future upgrade must resolve and retest this dependency constraint explicitly.

DRF 3.18 removed its obsolete CoreAPI compatibility exports. Two filter classes
were still importing those exports and failed application startup. Their old
`get_schema_fields` adapters were removed; their existing OpenAPI parameter
adapters remain and now have regression tests. Filtering behavior is unchanged.

## Independent generic correctness fixes

JWT logout invalidation now lasts until each validated access/refresh token's
own expiry, rounded upward. The previous fixed 30-minute cache TTL could allow
a still-valid one-hour access token to become usable again. Frozen-clock and
real-cache TTL regressions cover that interval. The existing raw-token cache-key
contract is retained for compatibility; these tests hash LocMem keys to prevent
synthetic token warnings. This does not claim a production revocation-key format
migration or guarantee that arbitrary cache logging is safe.

A real unordered-import UI attempt exposed a nullable ServiceRequest encounter
serialization failure. The model already permits absent encounters. Read specs
now preserve null, and authorization uses CARE's existing facility organization
permission check for that case. Encounter-scoped permission behavior is retained.
Seven real database tests cover authorized read/list/write and denied foreign or
insufficient facility access; no fabricated encounter is required.

## Executed validation

A new `.venv-security` isolated the upgrade from live CARE processes. All 160
applicable lock entries matched its installed versions. The final official-native
audit listed 164 distributions, audited 163 and
skipped the first-party editable care-imaging package. It reported **zero known
vulnerabilities** in audited packages. Earlier security-only scans audited 162:
they additionally skipped the custom python-magic 0.4.28 release absent from
PyPI, which motivated the final official-distribution fix. Advisory JSON and a
CycloneDX SBOM were generated; this is a time-bounded database result, not an
absence-of-vulnerabilities guarantee.

- 58 focused authentication/report/schema tests passed.
- 39 new and existing ServiceRequest tests passed.
- All 46 independent plugin security tests passed on the final source.
- All 34 enabled-plugin workflow/edge tests passed in a separate test database.
- Before the native wheel follow-up, the complete plugin-disabled core suite
  passed: **3,004 tests in 365.639 s**,
  four workers, shuffle seed `8037165706`.
- The final seven-patch suite passed **3,004 tests in 400.332 s** with that same
  seed, exact source `da120d0`, and an independently recorded exit status of zero.
- `makemigrations --check --dry-run`: no changes detected.
- Seven patches replayed with `git am` into a fresh exact-base worktree; its tree
  exactly matches `d2e806ce4ae33b1faac2b965f9ff52a3ed59861e`.

An earlier full run was deliberately interrupted to include the newly discovered
nullable-encounter regression. Its partial output is explicitly marked incomplete;
only the subsequent complete 3,004-test run supports this acceptance claim.

Reproducible logs, lock delta, installed-version comparison, advisory JSON and
SBOM are under ignored `artifacts/supply-chain/security-upgrade/`. The source
patches and `host-changes/care/series.json` are reviewable source artifacts.
Live-runtime dependency cutover and independent HTTP/browser results are recorded
separately from the isolated suite; they must pass before claiming final-runtime
validation. Released host compatibility and production rollout remain unproven.

## Final native runtime

After the isolated suite passed and all clinical/UI/performance writers reached
a checkpoint, only the two tracked synthetic CARE web processes were stopped.
The main environment was synchronized to the same lock and backend/pydicom
3.0.2 installed. The obsolete incompatible SES encryption client was removed.
All 160 applicable lock versions matched. Both CARE processes restarted with
unchanged Seaweed routing and data; all nine runtime health checks passed.

The inherited custom python-magic 0.4.28 wheel declared CPython 3.12 even though
CARE requires Python 3.13. A seventh separate patch replaces it with official
PyPI python-magic 0.4.27 (`py2.py3-none-any`), removes the custom index, and adds
libmagic1 to the Debian bookworm development/production runtime dependencies.
No upstream bytes were retagged. The official wheel SHA256 is
`c212960ad306f700aa0d01e5d7a325d20548ff97eb9920dcd29513174f0294d3`.
Native Linux hosts must supply libmagic; the bootstrap now checks library
resolution and actual synthetic PDF detection before provisioning databases.

In the isolated final environment, pip check passes, real PDF detection passes,
and 27 file/referral API tests passed in 15.642 seconds. The existing JPEG upload
test now supplies a false text/plain client hint and verifies real byte-derived
image/jpeg. The complete final-lock suite then passed all 3,004 tests.

At the final coordinated writer checkpoint, the native update, plugin migration
0003, permission sync, narrow six-AD configuration and web restart passed all
ten stages in 40.383 seconds. Existing clinical states, report content, image
objects and doctor credentials were preserved; no full seed ran. New separate
Staff fixtures were generated for live permission checks. Both clinical database
and cache namespaces remain separate, protocol bindings match each tenant, and
protocol/Staff files are mode 0600. All 160 applicable lock versions match the
live runtime. pip check and native MIME smoke pass. The final live audit lists
164 distributions, audits 163 and skips only first-party editable care-imaging;
zero known advisories were reported and a fresh CycloneDX SBOM was generated.
All nine runtime checks and the prepared `up` replay pass without any action.

Container source includes the explicit native package, but new
Docker image builds and Windows/macOS support were not validated.

A native-wheel full rerun lost its active runner during an execution-runtime /
turn interruption and produced no complete result. Its log was preserved as
`full-tests-magic-interrupted-*.log`, with an explicit incomplete-result record.
The exact frozen source was restarted under an independent detached runner with
a separate exit-code/result JSON; no partial run is counted as acceptance.
