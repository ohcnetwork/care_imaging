# Historical edge laboratory profile — 2026-12-04

This preserves the earlier protocol and legacy imaging-fulfillment observations. The native CARE middleware default introduced on 2026-12-07 supersedes its operational workflow. The original commands and result scopes belong to their dated commits and fixtures; they are not a claim about the new default. No historical source images or evidence were removed. The native default now automatically re-admits eligible failed transfers under the same key; the manual retry paragraph below describes the earlier legacy behavior.

# CARE Imaging Linux edge

This package relays original instances from a private upstream Orthanc to the CARE Imaging device API. It uses a bounded SQLite queue, fixed tenant/facility/station configuration, streamed instance downloads/uploads, hash-checked central receipts, idempotent retries with backoff, disk watermarks and expiring worklists. It does not process images, run AI, provide a remote shell or delete source images automatically.

The tested platform is Linux/amd64 with Python 3.13. Windows, representative modality equipment and clinical use are not validated.

## Executable local protocol checks

From the monorepo root, after the M0 fixture generator has produced `artifacts/synthetic`:

```sh
uv venv --python 3.13.18 edge/.venv
uv pip sync --python edge/.venv/bin/python --require-hashes edge/requirements.lock
edge/.venv/bin/python edge/deploy/prepare.py
docker --host=unix:///var/run/docker.sock compose -f edge/deploy/compose.yaml up -d orthanc
edge/.venv/bin/python edge/tests/protocols.py
docker --host=unix:///var/run/docker.sock compose -f edge/deploy/compose.yaml --profile proof run --rm simulator python edge/tests/protocols.py
docker --host=unix:///var/run/docker.sock compose -f edge/deploy/compose.yaml --profile proof run --rm simulator python edge/tests/storage_commitment.py
edge/.venv/bin/python edge/tests/mpps_protocol.py
edge/.venv/bin/python edge/tests/capacity.py
edge/.venv/bin/python edge/tests/test_state.py
# Restrict native MWL to the trusted relay, retaining direct modality C-STORE:
edge/.venv/bin/python edge/deploy/prepare.py --lease-gateway
docker --host=unix:///var/run/docker.sock compose -f edge/deploy/compose.yaml restart orthanc
edge/.venv/bin/python edge/tests/mwl_lease.py
```

The private proof Orthanc listens only on host loopback: REST 8046 and DICOM 4243. It loads the official Worklists 1.0.0 library pinned by SHA256; source tag `1.0.0` is commit `f67e29799758ee222c4eb5a787b92d3033a734ea`. Its image is the same immutable upstream Orthanc 1.13.1 used by the archive tests. The Worklists plugin is separate from the legacy sample file worklist plugin. The simulator's official Python image is pinned by digest. The new MPPS SCP uses pinned pynetdicom 3.0.4; it does not pretend that core Orthanc implements MPPS.

The proof archive has a deliberately tiny 1 MB image quota in **Reject** mode. A 2 MB synthetic C-STORE must return 0xA700 while preserving earlier images. Increase that explicit local quota for further synthetic workloads and restart the edge container; do not enable Recycle mode for a clinical custody buffer. This is an archive quota test, not a physical disk-full or power-loss test.

Evidence is written under ignored `artifacts/edge/`: real C-ECHO/C-STORE/MWL results, asynchronous Storage Commitment results, MPPS create/set/duplicate/restart results, quota refusal and persistent queue checks. Default Orthanc Storage Commitment proves index presence/class agreement for this test; it does not prove original object recovery, central custody or a power-safe durability guarantee.

## CARE device contract

A CARE user with `can_administer_imaging` enrolls an active, available core CARE Device through `POST /api/care_imaging/devices/{device_id}/edge-credentials/`. The body contains `station_aet`, IANA `timezone`, `allowed_cidrs` and `expires_in_hours` (1–720). The response contains a one-time opaque token. Only its hash is stored centrally. Revoke with `POST /api/care_imaging/edge-credentials/{id}/revoke/`.

Every device request uses `Authorization: ImagingDevice <credential UUID>.<secret>`. The backend checks the configured deployment tenant, device/facility binding, current CARE Device status, expiry/revocation, immediate peer CIDR and the provisioning CARE user's current active/import permission. That delegated token is accepted only by the narrow plugin device views; it is not a general CARE user JWT.

Implemented device routes are `GET /edge/worklist/`, `POST /edge/ingestions/`, `GET /edge/receipts/{ingestion_id}/`, `POST /edge/status/` and `POST /edge/mpps/` under `/api/care_imaging/`. Worklists contain only active clinical imaging orders scheduled for the credential's facility/station within the bounded window. Drafts and other facilities/stations are excluded. Patient issuer comes from trusted `CARE_IMAGING_PATIENT_ID_ISSUER`; accession issuer is represented separately. If patient issuer is unconfigured, automatic patient matching remains unavailable and reconciliation is required.

The network CIDR check uses **raw REMOTE_ADDR**, the immediate TCP peer. Behind a reverse proxy it checks the proxy address. It does not trust arbitrary forwarded headers or authenticate the original device IP through that proxy. Production requires a dedicated trusted device ingress/mTLS policy or direct trusted source routing. The public CARE browser preview must not expose device-only routes.

The agent checks worklist tenant/facility/station and clock/lease bounds before sync. The running agent prunes managed rows and applies cancellation/update. A separate narrow standard pynetdicom MWL listener in the same agent process enforces the lease on every C-FIND, then delegates actual DICOM matching to the private upstream Orthanc plugin. It filters responses to the authorized station and managed study/procedure-step membership. The gateway profile denies direct modality C-FIND at Orthanc while retaining C-STORE, so losing the agent stops worklist serving without disabling local image custody. Expired leases, an expired monotonic deadline or a changed Linux boot identity fail closed; a reboot needs a fresh CARE synchronization. Real tests cover the independent lease check, untracked same-station rows, wrong station/AE, direct bypass, process SIGKILL and restart with expired state. A durable pre-create intent permits cleanup after a crash between Orthanc worklist creation and local acknowledgement. Raw DICOM identifiers do not select a tenant; they can identify a procedure only within the already trusted device scope, and CARE validates that relationship again.

Uploads send one bounded instance with a SHA256-shaped idempotency key. A valid central receipt must match the configured archive ID, SHA256 and byte count. A quarantine/reconciliation state does not make a study available to clinicians. MPPS events are separately durable and ordered; completed MPPS does not complete the clinical order or prove image availability/QC.

## Packaging and service

```sh
uv build edge --wheel --out-dir artifacts/edge/dist
uv pip install --python edge/.venv/bin/python --no-deps artifacts/edge/dist/care_imaging_edge-0.1.0-py3-none-any.whl
```

The wheel builds and installs locally. `edge/deploy/care-imaging-edge.service` is an example hardened Linux unit and has not been installed into the shared machine. Provision its service user, private mode-0600 `/etc/care-imaging/edge.json`, encrypted state/archive volume, upstream Orthanc service and TLS outside this proof. `UMask=0077`, the private state directory and a single-worker filesystem lock protect local state. HTTPS with certificate validation is required for non-loopback endpoints. HTTP is available only via the explicit loopback synthetic test option; there is no general TLS-verification bypass.

The configuration contains fixed `tenant_id`, `facility_id`, `station_aet`, `archive_id`, `care_url`, private `care_token`, `orthanc_url`, private `orthanc_username`/`orthanc_password`, `state_dir`, and bounded queue/instance/free-space limits. Optional MPPS and MWL listening each require explicit calling AE and CIDR allowlists. For guarded modality worklists, configure `mwl_host`, `mwl_port` (tested 4244), `mwl_aet`, `mwl_allowed_aets`, `mwl_allowed_cidrs`, and the private `upstream_dicom_host`/`upstream_dicom_port`; apply the restricted Orthanc `--lease-gateway` profile and expose only the guarded MWL route to modalities. Separate C-STORE remains on Orthanc. The MPPS implementation validates only the documented tested attribute subset and is not a complete equipment conformance claim. No credentials belong in URLs. Changing deployment identity requires a separately provisioned state directory; rotating a token for the same device identity does not change the queue identity.

Run `care-imaging-edge --config /etc/care-imaging/edge.json run` for the service, `once` for a single cycle, `status` for PHI-free local counts, `retry-blocked` for a supervised retry, or `reconcile` to repopulate a bounded instance inventory after a change-history gap/rollback. Source images remain in Orthanc. Completed receipts and local metadata have hard capacity limits; explicit retention/maintenance policy is required before a long-running clinical installation.

## Open clinical-release gates

The proof filesystem's at-rest encryption is **not verified**. Private permissions are not encryption. DICOM TLS and device mTLS are not tested. Anonymous/private-network assumptions are not a validated production network policy. Windows, representative equipment, signed upgrades/rollback, reboot mid-transfer, physical disk loss, clock-skew equipment behavior and a complete DICOM conformance statement remain release gates.

A material upstream default matters: `OverwriteInstances=false` can acknowledge a same-SOP/different-byte incoming modality object as AlreadyStored while retaining the first object. A normal change-feed consumer cannot quarantine bytes that Orthanc discarded before emitting a new instance. The central CARE adapter rejects different-byte conflicts, but complete edge custody requires an upstream received-instance filter/plugin contract tested against that case. Therefore these protocol results do not establish complete enterprise modality support or complete M3 acceptance.

A central transfer that has already been recorded as failed is not automatically re-admitted by resending its idempotency key. Fix the archive/provider, then an authorized CARE operator must invoke `POST /api/care_imaging/ingestions/{id}/retry/` before a supervised retry of the same edge original/key can obtain a verified receipt. The local retry queue retains the original during this condition, but full automatic recovery from this admission failure is an open M3 automation gap. The measured [provider-capacity recovery](../../docs/evidence/seaweed-capacity-recovery-local.json) used that explicit operator action.

## Observed CARE relay evidence

`artifacts/edge/care-relay-proof.json` records the real local journey: CARE login, authorized core-device enrollment, station worklist sync, a newly acquired Explicit VR Little Endian CT C-STORE, original-hash central receipt, identical replay using the same ingestion, a real connection-refusal retry retaining the source, and clinical cancellation removing its managed local worklist. The newly imported study remained quarantined for explicit reconciliation because no trusted patient issuer was configured. It was not promoted to available. The test used a fresh `seed_imaging_edge` order and did not modify earlier seeded source orders. The final post-cutover run verified the configured ActivityDefinition protocol and recovered its exact timed-out original through authorized operator retry after the laboratory provider slot limit was increased; the failed attempt remains separately retained.

To repeat that write test in an explicitly enabled synthetic CARE process, create a new source order with the `seed_imaging_edge` management command (requires the existing private seed manifest and `CARE_IMAGING_ALLOW_SYNTHETIC_SEED=true`), then run `edge/.venv/bin/python edge/tests/care_relay.py --seed artifacts/integration/seed-a.json --order artifacts/edge/source-order.json`. It creates its own private one-hour device credential/configuration; never reuse this procedure for a clinical database. Coordinate any archive-copy/restore test window before running it.
