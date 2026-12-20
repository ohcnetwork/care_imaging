# CARE Imaging middleware

A small facility service pulls authorized native CARE ServiceRequests and automatically uploads acquired DICOM instances from a private local Orthanc. It keeps a durable SQLite queue, retries transport failures and checks central receipts against the original bytes. Clinicians continue ordering, documenting Procedures and reviewing reports in CARE. There is no additional staff console, clinical workflow database or required MPPS service.

Local Orthanc remains the upstream DICOM receiver and custody buffer. The middleware uses its supported REST interface; it does not read Orthanc database tables or storage files. A watched-folder receiver is not implemented. The tested platform is Linux/amd64 with Python 3.13; Windows and representative equipment remain unvalidated.

## Configure once

1. Configure the private upstream Orthanc for the modality's exact AE/IP, bounded storage in **Reject** mode and a restricted REST credential. Keep it off the public internet. Provision an encrypted OS volume before clinical use.
2. In CARE, use an active, available Device. An authorized CARE administrator issues its imaging device credential with the station AE, timezone, permitted source networks and authorized native order `location_ids`. CARE checks access to each selected location. Configure imaging ActivityDefinitions/protocols and a trusted patient identifier issuer in CARE.
3. Write one private mode-0600 configuration file using the issued tenant/facility/archive bindings and credential. This example shows its shape; the values must come from the configured deployment:

```json
{
  "tenant_id": "tenant-issued-by-care",
  "facility_id": "00000000-0000-0000-0000-000000000001",
  "station_aet": "CT_ROOM_1",
  "archive_id": "configured-archive-id",
  "care_url": "https://care.example.org",
  "care_token": "issued-device-credential",
  "orthanc_url": "https://orthanc.internal",
  "orthanc_username": "scoped-local-retrieval-user",
  "orthanc_password": "provisioned-local-secret",
  "state_dir": "/var/lib/care-imaging-edge"
}
```

The credential is a narrow `ImagingDevice` token, not a clinician password or a general CARE JWT. Requests go to the plugin's device transport API, which reads CARE's native orders and checks current CARE authorization. Tenant identity and archive destinations come from trusted deployment configuration. Neither DICOM tags nor client query parameters choose them.

4. Install the independently built wheel and supervise this single command:

```sh
care-imaging-edge --config /etc/care-imaging/edge.json run
```

[The example systemd unit](deploy/care-imaging-edge.service) uses a dedicated OS user, private writable state directory and restrictive umask. Provision its paths and credentials, then install/enable the unit through the site's operating procedure; the repository does not install it automatically. Keep local Orthanc supervised by its ordinary service. There is no new Django server or worker database to operate at the facility.

HTTPS verifies the certificate chain and refuses redirects. A facility CA can be configured with `ca_file`. HTTP is accepted only with an explicit loopback synthetic-test option. Device tokens may be rotated in the same private file without changing queue identity; a different tenant, facility, station, archive or endpoint needs a separately provisioned state directory. Do not rebuild an empty state directory to bypass a failed upgrade.

## Routine operation

The service polls the configured native order scope. Draft, revoked/cancelled and do-not-perform requests do not become acquisition work. The cache contains transport references to ServiceRequest UUIDs, not a second clinical order or Procedure state machine. The middleware does not create or complete a CARE Procedure, finalize a ServiceRequest or sign a report.

Acquired instances arrive through standard C-STORE at local Orthanc. Its durable change cursor feeds the bounded queue. The middleware streams one original at a time, sends the authorized native request reference and a stable idempotency key, then verifies the returned archive ID, SHA256 and byte count. A modality-created Study UID can be correlated only with an exact, unambiguous cached patient ID, nonempty trusted issuer and accession; CARE independently rechecks the native request and matching data before linking. Ambiguous or unsupported data stays retained for an authorized exception workflow.

Polling, discovery, upload delivery and status updates have independent failure boundaries. A worklist polling failure does not stop an existing upload queue from draining. Network failures, rate limits and server failures retain the original and retry with jitter and a capped backoff. A server-declared retryable admission remains queued under the same key; the native server reauthorizes safe retained retries. Deterministic conflicts, policy denials and invalid receipts remain exceptions. A verified archive receipt establishes byte custody, not clinical interpretation or a signed report. The middleware never automatically deletes source images.

Defaults are a five-second idle poll, 1,000 retained queue entries, a 64 MiB instance limit and a 256 MiB free-space watermark. Explicit `poll_interval_seconds`, `queue_limit`, `max_instance_bytes` and `min_free_bytes` tune those bounds. Successful delivery drains promptly between polling cycles. Queue/receipt metadata also has a hard bound; retention and maintenance need an explicit site policy. No quota uses silent patient recycling.

For local status or an authorized recovery action:

```sh
care-imaging-edge --config /etc/care-imaging/edge.json status
care-imaging-edge --config /etc/care-imaging/edge.json reconcile
care-imaging-edge --config /etc/care-imaging/edge.json retry-blocked
```

`reconcile` repairs a bounded local Orthanc change-history gap. `retry-blocked` is an operator action for a resolved exception; it does not bypass CARE authorization or resolve a clinical identity conflict. Normal transport retries require no upload button. Logs contain bounded stage/error types and queue counts, not raw DICOM, names or tokens.

`status` reads the running queue without taking its writer lock. Stop the service before `reconcile` or `retry-blocked`, then restart it with the same configuration and state directory.

## Verification

Local fault/contract checks:

```sh
edge/.venv/bin/python edge/tests/test_middleware.py
```

The real native integration runner accepts a fresh, explicitly generated CARE fixture and starts the actual unattended CLI. It pulls the authorized ServiceRequest, sends generated CT instances to real upstream C-STORE and waits for every original-hash central receipt:

```sh
edge/.venv/bin/python edge/tests/care_relay.py \
  --fixture artifacts/native-flow/fixture.json \
  --output artifacts/native-flow/relay.json
```

The fixture and output must be newly prepared for the isolated synthetic runtime; the command refuses existing results. It leaves the native ServiceRequest active for the separate clinician Procedure/report/viewer test. Full private logs and originals stay under ignored `artifacts/`. Runtime observations are recorded only after execution; [the sanitized middleware evidence](docs/native-middleware-evidence.json) separates real network checks from injected local fault tests.

The executed 2026-12-07 native run pulled the active generated ServiceRequest, excluded draft/revoked/do-not-perform siblings, accepted 16 CT instances through real upstream C-STORE and automatically obtained 16 matching SHA256/size receipts. Every ingestion was archived, with one study and no MWL/MPPS enabled. The ServiceRequest remained active for the clinician journey. The private result is `artifacts/native/relay-a.json`; it includes exact instance receipts and the unattended worker log path. The first attempt found the task-local receiver stopped; its failed log was preserved, the same receiver volume was restarted, and the successful second attempt is recorded separately. This is generated-data software evidence, not physical equipment qualification.

The independent real readmission case first pointed its isolated test process at a closed loopback archive port. The actual device API returned 503 and retained the failed ingestion and original. Reposting the same original/key after restoring that test process's trusted archive endpoint automatically reused the same ingestion and produced a real verified Orthanc receipt; a third replay reused that receipt. No operator retry route was called, and no ImagingOrder or ProcedureStep was created. The one test ran in its own PostgreSQL test database; the running CARE applications were unchanged. This closes the earlier native transient-admission gap described in the historical profile, without claiming power-loss recovery.

## Optional native DICOM modality worklist

The default pull cache correlates acquisitions; it is not itself a scanner-facing DICOM worklist endpoint. If the scanner needs standard MWL C-FIND, install the package's `protocols` extra and enable publication plus the guarded listener in the same middleware configuration:

```json
{
  "publish_mwl": true,
  "mwl_host": "127.0.0.1",
  "mwl_port": 4244,
  "mwl_aet": "CARE_WORKLIST",
  "mwl_allowed_aets": ["CARE_SYNTH"],
  "mwl_allowed_cidrs": ["127.0.0.1/32"],
  "upstream_dicom_host": "127.0.0.1",
  "upstream_dicom_port": 4243
}
```

These are the tested loopback settings to add to a base configuration already enrolled for station `CARE_SYNTH`. A facility deployment must bind its approved isolated interface and actual modality AE/network. AE title alone is not authentication. Enable official upstream Orthanc Worklists 1.0.0 and restrict its direct worklist access to the middleware's private upstream caller; modalities must use the guarded listener. The listener enforces expiry, station and managed native-request membership while upstream Orthanc handles standard matching. No separate service or clinical database is added.

`edge/tests/native_mwl.py` exercised this optional path against the first retained active native fixture: actual C-FIND returned exactly one row with the expected patient ID, trusted issuer, accession, Study UID and station; a wrong-station query returned 0xA900. All 51 existing local original hashes and sizes remained unchanged. The owned listener was stopped and only its newly created test worklist row was removed. This validates the declared synthetic transaction, not a physical scanner or a full MWL conformance statement.

## Optional protocols and remaining gates

The default does not publish a separate DICOM MWL listener or start MPPS. Upstream worklist publication and its guarded listener remain explicit options for separately qualified equipment; they are not required for the native pull/upload path. MPPS and Storage Commitment experiments remain outside the default native workflow. [The dated 2026-12-04 laboratory profile](docs/historical-protocol-proof.md) preserves their exact observations and limits. Do not enable a direct stale worklist path as a shortcut around authorization or expiry.

The reference filesystem's encryption is not verified. DICOM TLS/mTLS, physical equipment, Windows, power/disk loss, signed upgrade/rollback and a complete DICOM conformance statement remain clinical-release gates. The immediate-peer network check does not authenticate a device's original IP through an arbitrary proxy; use a dedicated trusted device ingress policy.

A material upstream default also remains: `OverwriteInstances=false` can acknowledge a same-SOP/different-byte incoming object as AlreadyStored while retaining the first object. An ordinary change-feed consumer cannot quarantine incoming bytes already discarded by Orthanc. The central adapter rejects different-byte conflicts, but complete edge custody requires a qualified received-instance filter or equivalent supported collision policy. The current software proof does not establish complete enterprise modality conformance.
