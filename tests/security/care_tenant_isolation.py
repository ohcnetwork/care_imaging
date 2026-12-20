#!/usr/bin/env python3
"""Concurrent two-CARE-process isolation using identical synthetic identifiers.

Requires A/B private ingress and seeded independent clinical DB/archive/storage
identities. Performs real authentication, policy checks and DICOMweb retrieval.
Creates and revokes only this test's viewer sessions, preserving seeded records.
"""

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from email.parser import BytesParser
from email.policy import default
import hashlib
from http.cookiejar import CookieJar
import json
from pathlib import Path
import sys
import time
import unittest

import pydicom

from urllib.parse import urlsplit
import urllib.error
import urllib.request


ROOT = Path(__file__).resolve().parents[2]


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class CareTenantIsolation(unittest.TestCase):
    origins = {"a": "http://127.0.0.1:3000", "b": "http://127.0.0.1:3002"}
    identities = {}
    profile_dir = ROOT / "artifacts/seaweed"

    @classmethod
    def setUpClass(cls):
        for tenant, origin in cls.origins.items():
            if urlsplit(origin).hostname not in {"localhost", "127.0.0.1"}:
                raise RuntimeError("Only loopback synthetic CARE origins are accepted")
            seed = json.loads(
                (ROOT / f"artifacts/integration/seed-{tenant}.json").read_text()
            )
            if seed.get("synthetic_only") is not True or not seed.get(
                "tenant_id", ""
            ).startswith("synthetic-"):
                raise RuntimeError(
                    "Only explicitly synthetic tenant seeds are accepted"
                )
            fixture_dir = cls.profile_dir / f"synthetic-{tenant}"
            manifest = json.loads((fixture_dir / "manifest.json").read_text())
            instance = manifest["instances"][0]
            fixture = fixture_dir / instance["path"]
            if hashlib.sha256(fixture.read_bytes()).hexdigest() != instance["sha256"]:
                raise RuntimeError("Fixture original no longer matches its manifest")
            pixel_hash = hashlib.sha256(pydicom.dcmread(fixture).PixelData).hexdigest()
            jar = CookieJar()
            cls.identities[tenant] = {
                "seed": seed,
                "manifest": manifest,
                "pixel_hash": pixel_hash,
                "cookies": jar,
                "opener": urllib.request.build_opener(
                    urllib.request.ProxyHandler({}),
                    urllib.request.HTTPCookieProcessor(jar),
                    NoRedirect(),
                ),
            }
            _, _, body = cls.request(
                tenant,
                "/api/v1/auth/login/",
                data={key: seed[key] for key in ("username", "password")},
            )
            cls.identities[tenant]["access"] = json.loads(body)["access"]
            _, _, body = cls.request(
                tenant,
                f"/api/care_imaging/studies/{seed['study_id']}/viewer-sessions/",
                data={},
                authenticated=True,
            )
            cls.identities[tenant]["session"] = json.loads(body)

    @classmethod
    def request(
        cls,
        tenant,
        path,
        *,
        data=None,
        authenticated=False,
        token_tenant=None,
        cookie_tenant=None,
    ):
        identity = cls.identities[tenant]
        headers = {}
        if authenticated or token_tenant:
            headers["Authorization"] = (
                "Bearer " + cls.identities[token_tenant or tenant]["access"]
            )
        if data is not None:
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(
            cls.origins[tenant].rstrip("/") + path,
            data=json.dumps(data).encode() if data is not None else None,
            headers=headers,
        )
        opener = (
            cls.identities[cookie_tenant]["opener"]
            if cookie_tenant
            else identity["opener"]
        )
        with opener.open(request, timeout=30) as response:
            body = response.read(4 * 1024 * 1024 + 1)
            if len(body) > 4 * 1024 * 1024:
                raise RuntimeError("Synthetic response exceeds bounded test size")
            return response.status, response.headers, body

    @classmethod
    def tearDownClass(cls):
        for tenant, identity in cls.identities.items():
            if "session" in identity:
                cls.request(
                    tenant,
                    f"/api/care_imaging/viewer-sessions/{identity['session']['id']}/revoke/",
                    data={},
                    authenticated=True,
                )

    def test_colliding_clinical_and_dicom_identifiers_are_real(self):
        a, b = (self.identities[tenant]["seed"] for tenant in ("a", "b"))
        for field in ("user_id", "patient_id", "accession", "study_uid"):
            with self.subTest(field=field):
                self.assertEqual(a[field], b[field])
        self.assertNotEqual(a["tenant_id"], b["tenant_id"])
        self.assertNotEqual(
            self.identities["a"]["pixel_hash"],
            self.identities["b"]["pixel_hash"],
        )

    def test_native_request_images_resolve_only_their_deployment_archive(self):
        def images(tenant):
            seed = self.identities[tenant]["seed"]
            _, _, body = self.request(
                tenant,
                f"/api/care_imaging/native/service-requests/{seed['service_request_id']}/images/",
                authenticated=True,
            )
            return {row["id"] for row in json.loads(body)["studies"]}

        with ThreadPoolExecutor(max_workers=2) as pool:
            a, b = list(pool.map(images, ("a", "b")))
        own_a = self.identities["a"]["seed"]["study_id"]
        own_b = self.identities["b"]["seed"]["study_id"]
        self.assertIn(own_a, a)
        self.assertIn(own_b, b)
        self.assertNotIn(own_b, a)
        self.assertNotIn(own_a, b)

    def test_wrong_origin_jwt_is_denied_even_with_same_user_uuid(self):
        for tenant, foreign in (("a", "b"), ("b", "a")):
            with self.subTest(tenant=tenant):
                with self.assertRaises(urllib.error.HTTPError) as raised:
                    self.request(
                        tenant, "/api/care_imaging/orders/", token_tenant=foreign
                    )
                self.assertIn(raised.exception.code, {401, 403})

    def test_other_deployments_cookie_cannot_resolve_session(self):
        for tenant, foreign in (("a", "b"), ("b", "a")):
            session = self.identities[foreign]["session"]["id"]
            with self.subTest(tenant=tenant):
                with self.assertRaises(urllib.error.HTTPError) as raised:
                    self.request(
                        tenant,
                        f"/api/care_imaging/viewer/{session}/config.js",
                        cookie_tenant=foreign,
                    )
                self.assertIn(raised.exception.code, {401, 403, 404})

    def test_foreign_care_study_reference_is_not_resolved(self):
        for tenant, foreign in (("a", "b"), ("b", "a")):
            seed, other = (
                self.identities[tenant]["seed"],
                self.identities[foreign]["seed"],
            )
            self.assertNotEqual(seed["study_id"], other["study_id"])
            with self.subTest(tenant=tenant):
                with self.assertRaises(urllib.error.HTTPError) as raised:
                    self.request(
                        tenant,
                        f"/api/care_imaging/studies/{other['study_id']}/",
                        authenticated=True,
                    )
                self.assertEqual(raised.exception.code, 404)

    def assert_own_metadata_and_pixels(self, tenant):
        identity = self.identities[tenant]
        seed = identity["seed"]
        _, _, body = self.request(
            tenant, "/api/care_imaging/config/", authenticated=True
        )
        config = json.loads(body)
        self.assertEqual(config["tenant"]["id"], seed["tenant_id"])
        _, _, body = self.request(
            tenant, f"/api/care_imaging/studies/{seed['study_id']}/", authenticated=True
        )
        study = json.loads(body)
        self.assertEqual(study["study_uid"], seed["study_uid"])
        self.assertEqual(study["patient"]["id"], seed["patient_id"])
        gateway = f"/api/care_imaging/viewer/{identity['session']['id']}/dicomweb/"
        _, _, body = self.request(
            tenant, gateway + f"studies/{seed['study_uid']}/metadata"
        )
        metadata = json.loads(body)
        self.assertEqual(len(metadata), 16)
        instance = identity["manifest"]["instances"][0]
        series = identity["manifest"]["series_uid"]
        path = (
            gateway
            + f"studies/{seed['study_uid']}/series/{series}/instances/{instance['sop_uid']}/frames/1"
        )
        # This is the actual authorized pixel stream, not a manually followed
        # X-Accel instruction or direct archive credential request. Ordinary
        # viewer sessions do not grant original DICOM export.
        request = urllib.request.Request(
            self.origins[tenant] + path,
            headers={
                "Accept": 'multipart/related; type="application/octet-stream"; transfer-syntax=*'
            },
        )
        with identity["opener"].open(request, timeout=30) as response:
            self.assertEqual(response.status, 200)
            content_type = response.headers["Content-Type"]
            body = response.read(1024 * 1024)
            self.assertNotIn("X-Accel-Redirect", response.headers)
        message = BytesParser(policy=default).parsebytes(
            f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode() + body
        )
        self.assertTrue(message.is_multipart())
        parts = [part.get_payload(decode=True) for part in message.iter_parts()]
        self.assertEqual(len(parts), 1)
        self.assertEqual(hashlib.sha256(parts[0]).hexdigest(), identity["pixel_hash"])

    def test_viewer_session_does_not_grant_original_dicom_export(self):
        for tenant in ("a", "b"):
            identity = self.identities[tenant]
            manifest = identity["manifest"]
            root = f"/api/care_imaging/viewer/{identity['session']['id']}/dicomweb/"
            study = f"studies/{identity['seed']['study_uid']}"
            series = study + f"/series/{manifest['series_uid']}"
            instance = series + f"/instances/{manifest['instances'][0]['sop_uid']}"
            for resource in (study, series, instance):
                with self.subTest(tenant=tenant, depth=resource.count("/")):
                    with self.assertRaises(urllib.error.HTTPError) as raised:
                        self.request(tenant, root + resource)
                    self.assertIn(raised.exception.code, {403, 404, 405})

    def test_concurrent_requests_keep_clinical_metadata_and_archive_bytes_scoped(self):
        with ThreadPoolExecutor(max_workers=10) as pool:
            futures = [
                pool.submit(self.assert_own_metadata_and_pixels, tenant)
                for _ in range(5)
                for tenant in ("a", "b")
            ]
            for future in futures:
                future.result(timeout=90)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--origin-a", default=CareTenantIsolation.origins["a"])
    parser.add_argument("--origin-b", default=CareTenantIsolation.origins["b"])
    parser.add_argument(
        "--profile-dir", type=Path, default=CareTenantIsolation.profile_dir
    )
    parser.add_argument(
        "--output", type=Path, default=ROOT / "artifacts/security-care-tenants.json"
    )
    args = parser.parse_args()
    CareTenantIsolation.origins = {"a": args.origin_a, "b": args.origin_b}
    CareTenantIsolation.profile_dir = args.profile_dir.resolve()
    started = time.monotonic()
    result = unittest.TextTestRunner(verbosity=2).run(
        unittest.defaultTestLoader.loadTestsFromTestCase(CareTenantIsolation)
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(
            {
                "timestamp_utc": datetime.now(timezone.utc).isoformat(),
                "scope": "Two actual isolated CARE processes/databases/archives and private streaming ingresses; synthetic identifiers collide",
                "collisions": [
                    "user_external_id",
                    "patient_external_id",
                    "accession",
                    "StudyInstanceUID",
                    "SeriesInstanceUID",
                    "SOPInstanceUID",
                ],
                "concurrent_request_journeys": 10,
                "tests_run": result.testsRun,
                "failures": len(result.failures),
                "errors": len(result.errors),
                "passed": result.wasSuccessful(),
                "elapsed_seconds": round(time.monotonic() - started, 3),
                "credentials_in_evidence": False,
            },
            indent=2,
        )
        + "\n"
    )
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main())
