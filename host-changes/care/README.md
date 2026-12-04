# Separate generic CARE changes

These patches apply to exact upstream discovery commit
`cdc603dd0fef1d3e8977fcad92c8e888fe20c1f0`. They were implemented and executed in
the isolated `integration/care` worktree; `host-references/care` remains untouched.
No upstream pull request or publication has been created.

| Patch | Local commit | Result |
| --- | --- | --- |
| 0001 | `64c7d43` | Correct clinical SR category from ActivityDefinition classification, with real DB regression reproducing the catalogue category-object mismatch |
| 0002 | `074ac0a` | Lock final reports against content/status mutation; create preliminary amendment revisions with actor/reason and independent observations; add generic deterministic finalization validation registry; migration plus 15 tests |
| 0003 | `f10e316` | Emit standard Django `user_logged_out` after validated JWT logout, allowing plugins to revoke their own scoped sessions; four tests |

Apply only to a new isolated checkout/worktree at the exact base:

```sh
git am /path/to/care_imaging/host-changes/care/000*.patch
```

The patch series passes `git apply --check` against the untouched base.
Runtime evidence lives under ignored `artifacts/host/`. Final report metadata
records actor/time; cryptographic signatures and jurisdiction-specific signing
policy remain separate clinical requirements. Existing final reports receive
no fabricated historical signing timestamp during migration.

The model save guard does not protect arbitrary ORM bulk updates or direct SQL;
application write paths must use the maintained guarded operations. The generic
validator registry scopes plugin checks to resources they own. With no plugins
registered, existing unrelated report finalization is preserved.

## Executed validation

- Exact host Pipenv lock sync, Python 3.13.18 / Django 6.0: succeeded.
- Core system check: no issues; `makemigrations --check --dry-run`: no changes.
- Report integrity/registry/concurrency: 15 tests passed.
- Catalogue regression and four JWT logout tests passed in the focused run.
- Full suite with the plugin disabled: **2,992 tests passed in 549.988 seconds**,
  four workers, shuffle seed `8037165706`.
- Log: `artifacts/host/full-core-after-static.log`. An earlier full run had one
  error because the error-page favicon manifest had not yet been collected.
  After `collectstatic`, the affected module's 11 tests passed and the full
  identical-seed rerun passed. No failed core behavior was hidden or waived.

This validates the generic changes on the pinned discovery host. Enabled-plugin
security and UI tests are separate evidence; compatibility with other installed
third-party plugins and released host pairs is not established by this suite.
