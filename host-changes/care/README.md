# Separate generic CARE changes

Apply these eight patches in order to the exact upstream discovery commit
`cdc603dd0fef1d3e8977fcad92c8e888fe20c1f0`. The first seven were implemented in
the isolated `integration/care` worktree. The eighth extends the local demo.
No upstream pull request or publication has been created.

| Patch | Local commit | Result |
| --- | --- | --- |
| 0001 | `64c7d43` | Correct clinical SR category from ActivityDefinition classification, with a real DB regression reproducing the catalogue category-object mismatch |
| 0002 | `074ac0a` | Lock final reports against mutation; create preliminary amendment revisions with actor/reason and independent observations; generic finalization registry; migration and 15 tests |
| 0003 | `f10e316` | Emit standard Django user_logged_out after validated JWT logout so plugins can revoke their own sessions; four tests |
| 0004 | `5009172` | Exact security dependency pins and Pipenv lock; preserve OpenAPI filtering contracts after DRF removes obsolete CoreAPI exports |
| 0005 | `963a69d` | Preserve logout invalidation until each validated access/refresh token expires; three additional regressions |
| 0006 | `04a1eb4` | Safely serialize model-supported absent encounters and use existing facility organization permissions; seven real DB regressions |
| 0007 | `da120d0` | Replace incompatible custom CPython3.12 magic wheel with official universal Python distribution and explicit native libmagic runtime; strengthen real MIME API test |
| [0008](0008-validate-diagnostic-report-images.patch) | See [series.json](series.json) | Check draft revisions, validate and protect inline attachments and copy referenced images into amendments |

Apply only to a new isolated checkout/worktree at the exact base:

```sh
git am /path/to/care_imaging/host-changes/care/000*.patch
```

The first seven patches replayed with `git am` into a fresh exact-base worktree.
Its tree matched `d2e806ce4ae33b1faac2b965f9ff52a3ed59861e`. For the current
series, `python scripts/apply_host_patches.py --host care --check` checks the
isolated integration worktree against `integration_tree` in `series.json`.
See [ADR 0007](../../docs/adr/0007-python-security-baseline.md) for selected
versions, the explicit Anymail/SES compatibility constraint and retained
raw-token cache-key compatibility.

## Executed validation

The report panel saves through CARE's existing update endpoint. Patch 0008
also supports an optional revision check for callers that send
`expected_modified_date`. The single-author report panel omits this field.
The imaging plugin handles saved views and the [report API mapping](../../docs/limitations.md#report-api).
See [series.json](series.json)
for focused checks. The amendment test mocked storage copy operations. The
full-suite results below cover earlier patches.

The initial three patches passed all 2,992 core tests in 549.988 seconds on the
original lock. After the security and nullable-encounter changes, the complete
plugin-disabled suite passed **3,004 tests in 365.639 seconds** on Python
3.13.18, Django 6.0.8 and DRF 3.18.2, four workers, seed `8037165706`. Separate
focused suites passed 58 auth/report/schema tests and 39 ServiceRequest tests;
34 enabled-plugin workflow/edge tests passed in a different test database.
The security-only isolated/live audits reported zero known advisories in 162
audited packages, skipping the editable first-party plugin and custom magic
distribution. The final official-native isolated audit covers 163 packages and
skips only the first-party plugin; it also reports zero known advisories.

The seventh native dependency patch passed package checks, real PDF MIME smoke
and 27 file/referral API tests in 15.642 seconds. Its complete suite then passed
**3,004 tests in 400.332 seconds**, with the same seed and an independent
exit-code/result JSON. See `series.json`. Container
Dockerfiles include libmagic1, but new CARE image builds were not run.

The maintained synthetic A/B web runtime was stopped at a coordinated writer
checkpoint and upgraded to the tested security lock. All applicable lock
versions matched, pydicom became 3.0.2 and nine prepared-runtime checks passed.
Credentials, clinical records, archive endpoints and isolation configuration
were preserved. The final native update, migration0003, roles and narrow six-AD configuration
passed all ten stages in 40.383 seconds; no full seed ran. Both tenants retain
separate databases/cache namespaces and private tenant-bound protocol files.
The final live package check passes and its audit covers 163 distributions,
skipping only first-party editable care-imaging, with zero known advisories.
Final HTTP/browser results are recorded separately from the isolated tests.
Logs are under ignored
`artifacts/supply-chain/security-upgrade/`.

An initial baseline full run required collectstatic for the error-page favicon;
its identical-seed rerun passed. A later full run was deliberately interrupted
to include the discovered nullable-encounter regression and is explicitly marked
incomplete. Neither failed/partial run is counted as complete acceptance.

## Limits

Final report metadata records actor/time; cryptographic signatures and
jurisdiction-specific signing policy remain clinical requirements. Existing final
reports receive no fabricated historical signing timestamp during migration.
The model guard does not protect arbitrary ORM bulk updates or direct SQL;
application paths must use the maintained guarded operations. The generic
validator registry scopes plugin checks to resources they own, preserving
unrelated report finalization when no validator applies.

Native MIME validation is Linux-only and depends on libmagic. AWS SES delivery,
new Docker builds, released-host compatibility, other third-party plugin
combinations and production deployment were not validated by these tests.

## Upstream source license

The patches include source and context from `ohcnetwork/care@cdc603dd0fef1d3e8977fcad92c8e888fe20c1f0`.
Its exact MIT copyright and permission notice is preserved in
[UPSTREAM-LICENSE](UPSTREAM-LICENSE). New repository code does not relicense that
upstream source.
