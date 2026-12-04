#!/usr/bin/env python3
"""Real HTTP assertions through the CARE preview's private streaming ingress.

Creates and revokes only this test's short-lived viewer session. Uses the seeded
synthetic account and study; no browser/API interception or archive mocks.
"""

import argparse
from datetime import datetime, timezone
from http.cookiejar import CookieJar
import json
from pathlib import Path
import sys
import unittest
from urllib.parse import urlencode, urlsplit
import urllib.error
import urllib.request


ROOT = Path(__file__).resolve().parents[2]


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class PreviewBoundary(unittest.TestCase):
    base_url = "http://127.0.0.1:3000"
    seed_path = ROOT / "artifacts/integration/seed-a.json"

    @classmethod
    def setUpClass(cls):
        if urlsplit(cls.base_url).hostname not in {"127.0.0.1", "localhost"}:
            raise RuntimeError("Only loopback synthetic preview origins are accepted")
        cls.seed = json.loads(cls.seed_path.read_text())
        if cls.seed.get("synthetic_only") is not True or not cls.seed.get(
            "tenant_id", ""
        ).startswith("synthetic-"):
            raise RuntimeError("Only explicitly synthetic tenant seeds are accepted")
        cls.cookies = CookieJar()
        cls.opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}),
            urllib.request.HTTPCookieProcessor(cls.cookies),
            NoRedirect(),
        )
        _, _, body = cls.request(
            "/api/v1/auth/login/",
            data={key: cls.seed[key] for key in ("username", "password")},
        )
        cls.access = json.loads(body)["access"]
        _, _, body = cls.request(
            f"/api/care_imaging/studies/{cls.seed['study_id']}/viewer-sessions/",
            data={},
            authenticated=True,
        )
        cls.session = json.loads(body)
        cls.gateway = f"/api/care_imaging/viewer/{cls.session['id']}/dicomweb/"
        _, _, body = cls.request(
            cls.gateway + f"studies/{cls.seed['study_uid']}/metadata"
        )
        cls.metadata = json.loads(body)

    @classmethod
    def request(
        cls,
        path,
        *,
        data=None,
        authenticated=False,
        headers=None,
        anonymous=False,
        method=None,
    ):
        values = dict(headers or {})
        if authenticated:
            values["Authorization"] = "Bearer " + cls.access
        if data is not None:
            values["Content-Type"] = "application/json"
        request = urllib.request.Request(
            cls.base_url.rstrip("/") + path,
            data=json.dumps(data).encode() if data is not None else None,
            headers=values,
            method=method,
        )
        opener = (
            urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
            if anonymous
            else cls.opener
        )
        with opener.open(request, timeout=30) as response:
            body = response.read(4 * 1024 * 1024 + 1)
            if len(body) > 4 * 1024 * 1024:
                raise RuntimeError("Synthetic response exceeded test bound")
            return response.status, response.headers, body

    @classmethod
    def tearDownClass(cls):
        if hasattr(cls, "session"):
            cls.request(
                f"/api/care_imaging/viewer-sessions/{cls.session['id']}/revoke/",
                data={},
                authenticated=True,
            )

    def assert_denied(
        self, path, *, headers=None, anonymous=False, expected=(400, 401, 403, 404, 405)
    ):
        with self.assertRaises(urllib.error.HTTPError) as raised:
            self.request(path, headers=headers, anonymous=anonymous)
        self.assertIn(raised.exception.code, expected)

    def instance_path(self):
        row = self.metadata[0]
        study = row["0020000D"]["Value"][0]
        series = row["0020000E"]["Value"][0]
        sop = row["00080018"]["Value"][0]
        return f"studies/{study}/series/{series}/instances/{sop}"

    def test_actual_metadata_and_frame_stream_preserve_scope_and_headers(self):
        self.assertEqual(len(self.metadata), 16)
        for row in self.metadata:
            self.assertEqual(row["0020000D"]["Value"], [self.seed["study_uid"]])
        status, headers, body = self.request(
            self.gateway + self.instance_path() + "/frames/1",
            headers={
                "Accept": 'multipart/related; type="application/octet-stream"; transfer-syntax=*'
            },
        )
        self.assertEqual(status, 200)
        self.assertIn("multipart/related", headers["Content-Type"])
        self.assertIn("boundary=", headers["Content-Type"])
        self.assertIn("no-store", headers.get("Cache-Control", ""))
        self.assertGreater(len(body), 32 * 1024)
        self.assertNotIn("X-Accel-Redirect", headers)

    def test_internal_streaming_location_is_not_directly_reachable(self):
        self.assert_denied(
            "/_care_imaging_archive/" + self.instance_path() + "/frames/1",
            expected=(404,),
        )

    def test_head_authorizes_the_same_pixel_resource_without_sending_body(self):
        path = self.gateway + self.instance_path() + "/frames/1"
        status, headers, body = self.request(
            path,
            method="HEAD",
            headers={
                "Accept": 'multipart/related; type="application/octet-stream"; transfer-syntax=*'
            },
        )
        self.assertEqual(status, 200)
        self.assertIn("multipart/related", headers["Content-Type"])
        self.assertIn("no-store", headers.get("Cache-Control", ""))
        self.assertEqual(body, b"")
        with self.assertRaises(urllib.error.HTTPError) as raised:
            self.request(path, method="HEAD", anonymous=True)
        self.assertIn(raised.exception.code, {401, 403})

    def test_unsupported_range_and_html_negotiation_are_rejected(self):
        path = self.gateway + self.instance_path() + "/frames/1"
        self.assert_denied(
            path, headers={"Range": "bytes=0-1,5-6"}, expected=(400, 416)
        )
        self.assert_denied(path, headers={"Accept": "text/html"}, expected=(406,))

    def test_device_runtime_routes_are_not_exposed_by_preview_ingress(self):
        for path, payload in (
            ("/api/care_imaging/edge/worklist/", None),
            ("/api/care_imaging/edge/status/", {"queue_count": 0}),
        ):
            for authenticated in (False, True):
                with self.subTest(path=path, care_bearer=authenticated):
                    with self.assertRaises(urllib.error.HTTPError) as raised:
                        self.request(path, data=payload, authenticated=authenticated)
                    self.assertEqual(raised.exception.code, 403)

    def test_forged_internal_headers_are_rejected_at_ingress(self):
        path = self.gateway + self.instance_path() + "/frames/1"
        for header, value in (
            ("X-Accel-Redirect", "/_care_imaging_archive/studies"),
            ("X-Archive-URL", "http://169.254.169.254"),
            ("X-Imaging-Upstream", "http://127.0.0.1:8044"),
            ("X-Care-Imaging-Tenant", "synthetic-b"),
        ):
            with self.subTest(header=header):
                self.assert_denied(path, headers={header: value}, expected=(403,))

    def test_cookie_is_required_for_config_metadata_and_pixels(self):
        for path in (
            f"/api/care_imaging/viewer/{self.session['id']}/config.js",
            self.gateway + f"studies/{self.seed['study_uid']}/metadata",
            self.gateway + self.instance_path() + "/frames/1",
        ):
            with self.subTest(resource=path.rsplit("/", 1)[-1]):
                self.assert_denied(path, anonymous=True, expected=(401, 403))

    def test_broad_qido_foreign_study_series_sop_and_paths_are_denied(self):
        for suffix in (
            "studies",
            "studies?" + urlencode({"StudyInstanceUID": "2.25.999"}),
            "studies?"
            + urlencode(
                {"StudyInstanceUID": self.seed["study_uid"], "PatientID": "other"}
            ),
            "studies?StudyInstanceUID="
            + self.seed["study_uid"]
            + "&StudyInstanceUID=2.25.999",
            "system",
            "tools/find",
            "studies/2.25.999/metadata",
            f"studies/{self.seed['study_uid']}/series/2.25.999/instances",
            self.instance_path().rsplit("/", 1)[0] + "/2.25.999/frames/1",
            "http://169.254.169.254/latest/meta-data/",
            f"studies/{self.seed['study_uid']}/%252e%252e/system",
        ):
            with self.subTest(suffix=suffix):
                self.assert_denied(self.gateway + suffix)
        status, _, body = self.request(
            self.gateway
            + "studies?"
            + urlencode({"StudyInstanceUID": self.seed["study_uid"]})
        )
        self.assertEqual(status, 200)
        rows = json.loads(body)
        self.assertEqual(len(rows), 1)
        retrieve = rows[0].get("00081190", {}).get("Value", [])
        self.assertFalse(
            retrieve,
            "Ordinary viewer metadata must omit unsupported original-export Retrieve URLs",
        )

    def test_viewer_session_does_not_authorize_original_dicom_export(self):
        instance = self.instance_path()
        series = instance.rsplit("/instances/", 1)[0]
        study = instance.split("/series/", 1)[0]
        for resource in (study, series, instance):
            for method in ("GET", "HEAD"):
                with self.subTest(resource_depth=resource.count("/"), method=method):
                    with self.assertRaises(urllib.error.HTTPError) as raised:
                        self.request(
                            self.gateway + resource,
                            method=method,
                            headers={
                                "Accept": 'multipart/related; type="application/dicom"'
                            },
                        )
                    self.assertIn(raised.exception.code, {403, 404, 405})

    def test_bulk_data_links_are_rewritten_and_retrievable_inside_session(self):
        links = []

        def visit(item):
            if isinstance(item, dict):
                for key, value in item.items():
                    if key == "BulkDataURI":
                        links.append(value)
                    else:
                        visit(value)
            elif isinstance(item, list):
                for value in item:
                    visit(value)

        visit(self.metadata)
        self.assertTrue(links, "Synthetic metadata must exercise bulk-data rewrite")
        for link in links:
            self.assertTrue(link.startswith(self.gateway + "studies/"))
            self.assertEqual(urlsplit(link).netloc, "")
        status, headers, body = self.request(links[0])
        self.assertEqual(status, 200)
        self.assertGreater(len(body), 0)
        self.assertIn("no-store", headers.get("Cache-Control", ""))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default=PreviewBoundary.base_url)
    parser.add_argument("--seed", type=Path, default=PreviewBoundary.seed_path)
    parser.add_argument(
        "--output", type=Path, default=ROOT / "artifacts/security-preview.json"
    )
    args = parser.parse_args()
    PreviewBoundary.base_url = args.base_url
    PreviewBoundary.seed_path = args.seed
    result = unittest.TextTestRunner(verbosity=2).run(
        unittest.defaultTestLoader.loadTestsFromTestCase(PreviewBoundary)
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(
            {
                "timestamp_utc": datetime.now(timezone.utc).isoformat(),
                "scope": "Actual synthetic CARE HTTP ingress/session/membership/streaming boundary",
                "tests_run": result.testsRun,
                "failures": len(result.failures),
                "errors": len(result.errors),
                "passed": result.wasSuccessful(),
                "credentials_in_evidence": False,
            },
            indent=2,
        )
        + "\n"
    )
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main())
