# Tenant archive chart — template validation only

This chart has **not been deployed or tested in Kubernetes**. `production: true`
is explicitly rejected. No cluster/CNI enforcement, non-root operation, restore,
upgrade, CSI behavior or readiness of the external services is claimed.

It packages the exact archive distribution exercised in the local PostgreSQL/S3
proof: Orthanc 1.13.1, PostgreSQL plugin 5.0, S3 plugin 2.5.4, image
`jodogne/orthanc-plugins:1.13.1@sha256:fcce4cfa93f6e98da82457a43c70b580b3ae6d07e9bbbcb837aee656309e03fa`.
No PostgreSQL/S3 server, shared viewer, new archive implementation, Secret or
namespace is provisioned by this chart.

## Required operator configuration

- Existing tenant namespace, passed both as release namespace and
  `tenant.namespace`; a mismatch fails rendering.
- Unique tenant ID and an existing **tenant-specific Secret**. Its configured
  key contains the complete Orthanc JSON, including external PostgreSQL index
  endpoint/role/database and S3 endpoint/bucket/scoped credentials. No secret
  value is committed, rendered into a ConfigMap, or embedded in probe headers.
- The Secret must use the validated PostgreSQL index/S3 settings and plugin
  paths from the enterprise profile, authentication enabled, public/anonymous
  access disabled, DICOM server disabled and Orthanc Explorer disabled.
  `StorageDirectory`/`IndexDirectory` must be `/var/lib/orthanc/db`.
- Exact bounded IPv4 CIDRs/ports for the external PostgreSQL and S3 endpoints.
  They must match the actual destinations configured inside the Secret. This
  chart cannot inspect an unmounted external Secret during template validation.
- Explicit trusted gateway namespace **and** pod selectors. The gateway pod
  must carry the same `care-imaging/tenant` label; neither selector may be empty.
- Cluster-specific DNS selectors, appropriate CSI storage class and reviewed
  resource sizing. The displayed requests/limits are unmeasured starting values.

The only Service is ClusterIP TCP/8042. There is no Ingress, public load balancer,
NodePort, hostNetwork, hostPort, exposed DICOM port or console route. NetworkPolicy
permits ingress from the selected gateway and egress only to selected DNS pods,
the declared PostgreSQL CIDR/port and declared S3 CIDR/port. Wildcard CIDRs are
rejected. One replica uses Recreate and a unique working PVC; detailed image
index/storage remain external PostgreSQL and S3. No speculative multiwriter
scaling is offered.

Secret files are mounted read-only with mode 0400; service-account token mounting
is disabled, privilege escalation is disabled and Linux capabilities are dropped.
The selected upstream image was validated locally with its default user; the
chart does not assert non-root compatibility. TCP probes prove port reachability
only, not authentication, archive integrity or object-store durability.

Namespaces and label selectors alone are **not** a hard tenant boundary. Before
any deployment, test enforced CNI policies, independent service identities,
least-privilege database/S3 roles, Secret encryption/access controls, resource
limits, TLS, non-root filesystem permissions, policy admission, rollback and
tenant-specific backup/restore on the real target cluster. Cloud S3 destinations
with changing IP ranges need a separately validated egress design; this chart
does not promise portable FQDN policy behavior.

## Reproducible template checks

Helm v4.3.2 is installed from the official release archive using the SHA256 pinned
in `scripts/operations/helm.lock.json`. No system package or cluster is changed.

```sh
python scripts/operations/install_helm.py
../integration/care/.venv/bin/python -m unittest discover -s tests/operations -v
```

Seven executable tests invoke actual `helm lint --strict` and `helm template`.
They verify two tenants' separate namespaces, Secrets, PVCs and selectors; the
immutable image/private Service/probes/resources; explicit ingress/egress; and
specific rejection messages for missing configuration, namespace mismatch,
wildcard egress, unscoped gateways, production mode and multiple replicas.
The executed evidence is `artifacts/restore-lab/helm-tests.log`.
