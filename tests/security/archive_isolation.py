#!/usr/bin/env python3
"""Independent, read-only adversarial checks of two synthetic tenant archives.

Prerequisite: the enterprise storage fixture has populated both archives. This
does not establish CARE authorization or a shared-runtime tenancy contract.
Credentials are read from an ignored local file and never included in evidence.
"""

import argparse
import base64
from datetime import datetime, timezone
from email.parser import BytesParser
from email.policy import default
import hashlib
import json
from pathlib import Path
import sys
import unittest
import urllib.error
import urllib.request
from urllib.parse import urlsplit


ROOT = Path(__file__).resolve().parents[2]


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class ArchiveIsolation(unittest.TestCase):
    profile_dir = ROOT / "artifacts/enterprise"
    secrets_path = ROOT / "artifacts/enterprise/secrets.json"

    @classmethod
    def setUpClass(cls):
        cls.archives = json.loads(cls.secrets_path.read_text())["archives"]
        cls.manifests = {
            tenant: json.loads(
                (cls.profile_dir / f"synthetic-{tenant}/manifest.json").read_text()
            )
            for tenant in ("a", "b")
        }
        cls.opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}), NoRedirect()
        )
        for tenant in ("a", "b"):
            archive = cls.archives[tenant]
            endpoint = urlsplit(archive["url"])
            if (
                endpoint.hostname not in {"localhost", "127.0.0.1"}
                or endpoint.scheme != "http"
                or endpoint.username
                or endpoint.password
                or endpoint.query
                or endpoint.fragment
            ):
                raise RuntimeError(
                    "Only trusted loopback synthetic archive profiles are accepted"
                )
            secret = f"{archive['username']}:{archive['password']}".encode()
            request = urllib.request.Request(
                archive["url"].rstrip("/") + "/system",
                headers={"Authorization": "Basic " + base64.b64encode(secret).decode()},
            )
            try:
                with cls.opener.open(request, timeout=5) as response:
                    if response.status != 200:
                        raise RuntimeError()
            except (OSError, RuntimeError):
                raise RuntimeError(
                    f"Archive {tenant.upper()} fixture is unavailable; provision and populate it first"
                ) from None

    def request(
        self, tenant, path, *, credential_tenant=None, anonymous=False, accept=None
    ):
        archive = self.archives[tenant]
        headers = {}
        if not anonymous:
            credentials = self.archives[credential_tenant or tenant]
            secret = f"{credentials['username']}:{credentials['password']}".encode()
            headers["Authorization"] = "Basic " + base64.b64encode(secret).decode()
        if accept:
            headers["Accept"] = accept
        request = urllib.request.Request(
            archive["url"].rstrip("/") + path, headers=headers
        )
        with self.opener.open(request, timeout=30) as response:
            body = response.read(4 * 1024 * 1024 + 1)
            self.assertLessEqual(
                len(body), 4 * 1024 * 1024, "Unexpected fixture response size"
            )
            return response.status, response.headers, body

    def query(self, tenant, path):
        return json.loads(self.request(tenant, path)[2])

    def retrieve_instance(self, tenant, instance):
        manifest = self.manifests[tenant]
        path = (
            f"/dicom-web/studies/{manifest['study_uid']}"
            f"/series/{manifest['series_uid']}/instances/{instance['sop_uid']}"
        )
        status, headers, body = self.request(
            tenant,
            path,
            accept='multipart/related; type="application/dicom"; transfer-syntax=*',
        )
        self.assertEqual(status, 200)
        message = BytesParser(policy=default).parsebytes(
            f"Content-Type: {headers['Content-Type']}\r\nMIME-Version: 1.0\r\n\r\n".encode()
            + body
        )
        self.assertTrue(message.is_multipart())
        parts = [part.get_payload(decode=True) for part in message.iter_parts()]
        self.assertEqual(len(parts), 1)
        return parts[0]

    def test_identical_dicom_identifiers_are_present_in_both_archives(self):
        a, b = self.manifests["a"], self.manifests["b"]
        self.assertEqual(a["study_uid"], b["study_uid"])
        self.assertEqual(a["series_uid"], b["series_uid"])
        self.assertEqual(
            [row["sop_uid"] for row in a["instances"]],
            [row["sop_uid"] for row in b["instances"]],
        )
        self.assertNotEqual(a["instances"][0]["sha256"], b["instances"][0]["sha256"])
        summaries = {}
        for tenant in ("a", "b"):
            with self.subTest(tenant=tenant):
                rows = self.query(
                    tenant, "/dicom-web/studies?StudyInstanceUID=" + a["study_uid"]
                )
                self.assertEqual(len(rows), 1)
                summaries[tenant] = rows[0]
                self.assertEqual(rows[0]["0020000D"]["Value"], [a["study_uid"]])
                metadata = self.query(
                    tenant, f"/dicom-web/studies/{a['study_uid']}/metadata"
                )
                self.assertEqual(len(metadata), len(a["instances"]))
                self.assertEqual(
                    sorted(item["00080018"]["Value"][0] for item in metadata),
                    sorted(item["sop_uid"] for item in a["instances"]),
                )
        for tag in ("00100020", "00080050"):
            self.assertTrue(
                summaries["a"][tag]["Value"], "Fixture must contain identity collision"
            )
            self.assertEqual(summaries["a"][tag]["Value"], summaries["b"][tag]["Value"])

    def test_every_instance_retrieves_its_own_tenant_bytes(self):
        for tenant in ("a", "b"):
            for instance in self.manifests[tenant]["instances"]:
                with self.subTest(tenant=tenant, instance=instance["path"]):
                    actual = self.retrieve_instance(tenant, instance)
                    self.assertEqual(
                        hashlib.sha256(actual).hexdigest(), instance["sha256"]
                    )

    def test_same_sop_uid_has_distinct_content_in_the_two_archives(self):
        first_a = self.manifests["a"]["instances"][0]
        first_b = self.manifests["b"]["instances"][0]
        self.assertEqual(first_a["sop_uid"], first_b["sop_uid"])
        self.assertNotEqual(
            hashlib.sha256(self.retrieve_instance("a", first_a)).digest(),
            hashlib.sha256(self.retrieve_instance("b", first_b)).digest(),
        )

    def test_other_archive_credentials_cannot_query_or_administer(self):
        for tenant, foreign in (("a", "b"), ("b", "a")):
            for path in ("/system", "/studies", "/dicom-web/studies"):
                with self.subTest(tenant=tenant, path=path):
                    with self.assertRaises(urllib.error.HTTPError) as raised:
                        self.request(tenant, path, credential_tenant=foreign)
                    self.assertEqual(raised.exception.code, 401)

    def test_anonymous_cannot_query_metadata_pixels_or_admin(self):
        for tenant in ("a", "b"):
            manifest = self.manifests[tenant]
            sop = manifest["instances"][0]["sop_uid"]
            study = f"/dicom-web/studies/{manifest['study_uid']}"
            instance = f"{study}/series/{manifest['series_uid']}/instances/{sop}"
            for path in (
                "/system",
                "/plugins",
                "/studies",
                study + "/metadata",
                instance,
                instance + "/frames/1",
            ):
                with self.subTest(tenant=tenant, path=path):
                    with self.assertRaises(urllib.error.HTTPError) as raised:
                        self.request(tenant, path, anonymous=True)
                    self.assertEqual(raised.exception.code, 401)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--profile-dir", type=Path, default=ArchiveIsolation.profile_dir
    )
    parser.add_argument("--secrets", type=Path)
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
    )
    args = parser.parse_args()
    ArchiveIsolation.profile_dir = args.profile_dir
    ArchiveIsolation.secrets_path = args.secrets or args.profile_dir / "secrets.json"
    args.output = args.output or args.profile_dir / "security-isolation.json"
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(ArchiveIsolation)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(
            {
                "timestamp_utc": datetime.now(timezone.utc).isoformat(),
                "scope": "Read-only synthetic Orthanc archive credential/data isolation; not CARE API or clinical tenancy validation",
                "tests_run": result.testsRun,
                "failures": len(result.failures),
                "errors": len(result.errors),
                "passed": result.wasSuccessful(),
                "credential_values_recorded": False,
            },
            indent=2,
        )
        + "\n"
    )
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main())
