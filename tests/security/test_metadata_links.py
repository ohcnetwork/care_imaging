"""Adversarial DICOM JSON link values complement live ingress URI checks."""

import json
from types import SimpleNamespace
from uuid import uuid4

from django.test import SimpleTestCase
from rest_framework.exceptions import PermissionDenied

from care_imaging.viewer import rewrite_metadata


class MetadataLinkSecurityTests(SimpleTestCase):
    def setUp(self):
        self.session = SimpleNamespace(
            external_id=uuid4(),
            study=SimpleNamespace(study_uid="2.25.123"),
        )
        # No network/membership method exists on this object: malicious origins
        # and unscoped paths must be rejected before any archive interaction.
        self.adapter = SimpleNamespace(
            config=SimpleNamespace(base_url="http://archive.internal:8042")
        )

    def assert_rejected_or_removed(self, payload, unsafe):
        try:
            result = rewrite_metadata(payload, self.session, self.adapter)
        except PermissionDenied:
            return
        self.assertNotIn(unsafe, json.dumps(result))

    def test_encoded_dicom_uri_tags_do_not_leak_external_destinations(self):
        for tag in ("00081190", "0040E010", "00287FE0", "77770010"):
            for unsafe in (
                "http://169.254.169.254/latest/meta-data/",
                "https://external.invalid/image",
                "//external.invalid/image",
                "file:///etc/passwd",
                "javascript:alert(1)",
            ):
                with self.subTest(tag=tag, scheme=unsafe.split(":", 1)[0]):
                    self.assert_rejected_or_removed(
                        {tag: {"vr": "UR", "Value": [unsafe]}}, unsafe
                    )

    def test_nested_sequence_uri_tags_are_checked(self):
        unsafe = "http://archive.internal:8042/system"
        self.assert_rejected_or_removed(
            {
                "0040A730": {
                    "vr": "SQ",
                    "Value": [{"00081190": {"vr": "UR", "Value": [unsafe]}}],
                }
            },
            unsafe,
        )

    def test_same_archive_wrong_study_uri_is_not_forwarded(self):
        unsafe = "http://archive.internal:8042/dicom-web/studies/2.25.999"
        self.assert_rejected_or_removed(
            {"00081190": {"vr": "UR", "Value": [unsafe]}}, unsafe
        )

    def test_bulk_uri_cannot_escape_archive_origin_or_study(self):
        for unsafe in (
            "https://external.invalid/dicom-web/studies/2.25.123/metadata",
            "http://archive.internal:8042/dicom-web/studies/2.25.999/metadata",
            "http://archive.internal:8042/system",
            "//external.invalid/dicom-web/studies/2.25.123",
        ):
            with self.subTest(uri_kind=unsafe.split(":", 1)[0]):
                self.assert_rejected_or_removed(
                    {"7FE00010": {"vr": "OW", "BulkDataURI": unsafe}}, unsafe
                )

    def test_unsupported_original_export_references_are_omitted(self):
        # Even same-study URLs are unusable with an ordinary viewer grant.
        # No membership network method exists on this adapter: strip them first.
        uri = "http://archive.internal:8042/dicom-web/studies/2.25.123"
        result = rewrite_metadata(
            {"00081190": {"vr": "UR", "Value": [uri]}, "RetrieveURL": uri},
            self.session,
            self.adapter,
        )
        self.assertNotIn(uri, json.dumps(result))
        self.assertFalse(result.get("00081190", {}).get("Value"))
        self.assertFalse(result.get("RetrieveURL"))
