import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[2]
HELM = os.environ.get("HELM_BIN", str(ROOT / "artifacts/tools/helm"))
CHART = ROOT / "deploy/helm/tenant-archive"
IMAGE = "jodogne/orthanc-plugins:1.13.1@sha256:fcce4cfa93f6e98da82457a43c70b580b3ae6d07e9bbbcb837aee656309e03fa"


def values(tenant="a"):
    return {
        "tenant": {"id": tenant, "namespace": "imaging-" + tenant},
        "configuration": {"existingSecret": "orthanc-" + tenant + "-private"},
        "networkPolicy": {
            "trustedGateway": {
                "namespaceLabels": {"kubernetes.io/metadata.name": "care-" + tenant},
                "podLabels": {
                    "app.kubernetes.io/name": "care-gateway",
                    "care-imaging/tenant": tenant,
                },
            },
            "postgres": {"cidr": "10.30.1.2/32", "port": 5432},
            "s3": {"cidr": "10.30.2.3/32", "port": 443},
        },
    }


def helm(data, command="template", namespace=None):
    with tempfile.TemporaryDirectory() as temp:
        path = Path(temp) / "values.json"
        path.write_text(json.dumps(data))
        args = [HELM, command]
        if command == "template":
            args += ["test-archive", str(CHART)]
        else:
            args += [str(CHART), "--strict"]
        args += [
            "-f",
            str(path),
            "--namespace",
            namespace or data.get("tenant", {}).get("namespace", "default"),
        ]
        return subprocess.run(args, text=True, capture_output=True)


def documents(data):
    result = helm(data)
    if result.returncode:
        raise AssertionError(result.stderr)
    return {doc["kind"]: doc for doc in yaml.safe_load_all(result.stdout) if doc}


class HelmArchiveTemplateTests(unittest.TestCase):
    def test_helm_lint_accepts_complete_tenant_configuration(self):
        result = helm(values(), command="lint")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_distinct_tenant_secret_pvc_namespace_and_selectors(self):
        a, b = documents(values("a")), documents(values("b"))
        for kind in a:
            self.assertNotEqual(
                a[kind]["metadata"]["namespace"], b[kind]["metadata"]["namespace"]
            )
            self.assertNotEqual(
                a[kind]["metadata"]["labels"]["care-imaging/tenant"],
                b[kind]["metadata"]["labels"]["care-imaging/tenant"],
            )
        pod_a = a["Deployment"]["spec"]["template"]["spec"]
        pod_b = b["Deployment"]["spec"]["template"]["spec"]
        self.assertNotEqual(
            pod_a["volumes"][0]["secret"]["secretName"],
            pod_b["volumes"][0]["secret"]["secretName"],
        )
        self.assertNotEqual(
            pod_a["volumes"][1]["persistentVolumeClaim"]["claimName"],
            pod_b["volumes"][1]["persistentVolumeClaim"]["claimName"],
        )

    def test_private_service_pinned_image_and_bounded_pod(self):
        docs = documents(values())
        self.assertEqual(docs["Service"]["spec"]["type"], "ClusterIP")
        self.assertEqual([p["port"] for p in docs["Service"]["spec"]["ports"]], [8042])
        pod = docs["Deployment"]["spec"]["template"]["spec"]
        self.assertFalse(pod.get("hostNetwork", False))
        self.assertFalse(pod["automountServiceAccountToken"])
        container = pod["containers"][0]
        self.assertEqual(container["image"], IMAGE)
        self.assertIn("limits", container["resources"])
        self.assertIn("requests", container["resources"])
        self.assertIn("readinessProbe", container)
        self.assertIn("livenessProbe", container)
        self.assertFalse(container["securityContext"]["allowPrivilegeEscalation"])
        self.assertEqual(container["securityContext"]["capabilities"]["drop"], ["ALL"])
        self.assertNotIn("Secret", docs)

    def test_gateway_ingress_and_only_dns_postgres_s3_egress(self):
        policy = documents(values())["NetworkPolicy"]["spec"]
        self.assertEqual(policy["policyTypes"], ["Ingress", "Egress"])
        sender = policy["ingress"][0]["from"][0]
        self.assertTrue(sender["namespaceSelector"]["matchLabels"])
        self.assertEqual(
            sender["podSelector"]["matchLabels"]["care-imaging/tenant"], "a"
        )
        self.assertEqual(len(policy["egress"]), 3)
        targets = policy["egress"]
        self.assertEqual(targets[1]["to"][0]["ipBlock"]["cidr"], "10.30.1.2/32")
        self.assertEqual(targets[2]["to"][0]["ipBlock"]["cidr"], "10.30.2.3/32")
        self.assertTrue(targets[0]["to"][0]["podSelector"]["matchLabels"])

    def test_missing_secret_namespace_and_namespace_mismatch_fail_closed(self):
        for field in ["existingSecret", "namespace"]:
            data = values()
            data["configuration" if field == "existingSecret" else "tenant"][field] = ""
            result = helm(data)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(field + " is required", result.stderr)
        result = helm(values(), namespace="wrong-tenant")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("must equal the explicit release namespace", result.stderr)

    def test_wildcard_egress_and_unscoped_gateway_are_rejected(self):
        for target in ["postgres", "s3"]:
            data = values()
            data["networkPolicy"][target]["cidr"] = "0.0.0.0/0"
            result = helm(data)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("wildcard egress is forbidden", result.stderr)
        data = values()
        data["networkPolicy"]["trustedGateway"]["podLabels"] = {}
        result = helm(data)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("trusted gateway podLabels are required", result.stderr)

    def test_production_and_multiple_replicas_are_explicitly_blocked(self):
        for field, value, message in [
            ("production", True, "Production is blocked"),
            ("replicas", 2, "Only one archive replica is validated"),
        ]:
            data = values()
            data[field] = value
            result = helm(data)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(message, result.stderr)


if __name__ == "__main__":
    unittest.main()
