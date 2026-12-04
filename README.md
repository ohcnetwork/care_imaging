# CARE Imaging — M0

New clean-room discovery repository and synthetic Orthanc/OHIF interoperability
harness. **No clinical plugin has been implemented or installed.** Work is local
on branch `m0-discovery`; nothing has been pushed or published.

Start with the [M0 report](docs/m0-report.md), [decision log](docs/decision-log.md),
[limitations and M1 gates](docs/limitations.md). Backend/frontend discovery records
exact source references; `hosts.lock.json` freezes both inspected default branches
and separately identified release candidates. No released compatibility pair is
claimed. The excluded radiology repositories are neither dependencies nor sources.

## Reproduce host discovery

Requires Python 3.12+ and Git with public GitHub access. No CARE dependencies,
plugins, database, fixture loader or clinical service is installed by these commands.
Run from this repository:

```sh
python scripts/fetch_hosts.py ../host-references
python -m unittest discover -s tests/discovery -v
```

The fetcher refuses existing dirty or mismatched checkouts; it never resets them.
If references already live elsewhere, set `CARE_SOURCE` and `CARE_FE_SOURCE` when
running tests. Nineteen probes characterize pinned source and demonstrate gaps.
They do not pass any clinical, tenant-isolation or runtime host-compatibility gate.
The proposed real CARE report regression tests are stored under `docs/proposals/`
and have not been run against Django/PostgreSQL.

## Reproduce synthetic archive/viewer proof

See [runtime proof instructions and evidence](docs/runtime-proof.md). This uses
only generated CT data and loopback endpoints, with immutable upstream image pins
and hash-locked proof dependencies. It is not a CARE-authenticated gateway. Do not
upload patient data or expose this fixture on a network. It does not touch existing
CARE deployments or replace their plugins. No service preview is opened by scripts.

## Review map

| Artifact | Purpose |
|---|---|
| [Backend discovery](docs/discovery/backend.md) | Plugin mount, permissions, database/auth/workers, clinical resources and gaps |
| [Frontend discovery](docs/discovery/frontend.md) | Federation, released/develop ABI difference, UI slots and separate FE proposal |
| [Upstream review](docs/discovery/upstreams.md) | Image/source pins, no-AI finding, license and supply-chain limits |
| [ADRs](docs/adr/) | Clean-room scope, deployment-per-tenant isolation and integration gates |
| [Threat model](docs/security/threat-model.md) | Trust boundaries and pending security acceptance cases |
| [API draft](docs/architecture/api-draft.md) | Proposed routes/session contracts, not working endpoints |
| [Conformance matrix](docs/conformance/initial-matrix.md) | Tested profile versus untested/unsupported transactions |
| [Core report proposal](docs/proposals/core-report-integrity.md) | Separately reviewable generic core protection and regression target |

M1 expansion stops at the documented failed assumptions. Choose and test the host
release pair, review core clinical/event/UI gaps, and resolve the maintained no-AI
viewer distribution before claiming the secure clinical slice. No production
deployment, destructive clinical action, migration or external publication is
authorized by this deliverable. New original code is MIT; upstream licenses remain
separate and require a distribution review before shipping.
