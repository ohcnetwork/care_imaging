"""Adversarial API checks using CARE authorization and the real clinical DB.

Run through the isolated CARE integration settings with Django's test runner.
These are not a substitute for the live two-deployment/archive tests. No mocked
authorization, ORM or archive response is used. Denial-only viewer checks use an
unreachable archive URL so accidental upstream access fails rather than passing.
"""

from datetime import timedelta
from copy import deepcopy
import hashlib
from io import BytesIO
import json
from tempfile import TemporaryDirectory
from uuid import uuid4

from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.exceptions import ValidationError as DjangoValidationError
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from model_bakery import baker

from care.emr.models.activity_definition import ActivityDefinition
from care.emr.models.diagnostic_report import DiagnosticReport
from care.emr.resources.activity_definition.spec import (
    ActivityDefinitionCategoryOptions,
    ActivityDefinitionKindOptions,
)
from care.security.permissions.service_request import ServiceRequestPermissions
from care.utils.tests.base import CareAPITestBase
from care_imaging.models import (
    ImagingOrder,
    ImagingStudy,
    OrderStudyLink,
    ViewerSession,
)
from care_imaging.tenancy import ConfigurationUnavailable, archive_config


PREFIX = "/api/care_imaging/"
TENANT = "security-a"
ARCHIVE = "security-archive-a"
STUDY_UID = "2.25.168027033221587947644798676857436915001"
SERIES_UID = "2.25.168027033221587947644798676857436915002"
SOP_UID = "2.25.168027033221587947644798676857436915003"
DENIED = {400, 401, 403, 404, 405}


@override_settings(
    CARE_IMAGING_LEGACY_WORKFLOW_ENABLED=True,
    CARE_IMAGING_TENANT_ID=TENANT,
    CARE_IMAGING_ARCHIVE_ID=ARCHIVE,
    CARE_IMAGING_ARCHIVE_URL="http://127.0.0.1:9",
    CARE_IMAGING_ARCHIVE_USERNAME="security-fixture",
    CARE_IMAGING_ARCHIVE_PASSWORD="synthetic-test-secret-do-not-return",
    CARE_IMAGING_ARCHIVE_ALLOWLIST=["http://127.0.0.1:9"],
)
class ImagingAuthorizationTests(CareAPITestBase):
    def setUp(self):
        super().setUp()
        self.admin = self.create_super_user()
        self.reader = self.create_user()
        self.stranger = self.create_user()
        self.patient = self.create_patient()
        self.facility = self.create_facility(user=self.admin)
        self.protocols = {"tenant_id": TENANT, "protocols": {}}
        self.protocol_profile = override_settings(CARE_IMAGING_PROTOCOLS=self.protocols)
        self.protocol_profile.enable()
        self.addCleanup(self.protocol_profile.disable)
        self.activity = self.make_activity(self.facility)
        self.encounter = self.create_encounter(
            patient=self.patient,
            facility=self.facility,
            organization=self.facility.default_internal_organization,
        )
        self.sr = self.create_service_request(
            patient=self.patient,
            facility=self.facility,
            encounter=self.encounter,
            status="active",
            intent="order",
            category="imaging",
            priority="routine",
            title="Synthetic security order",
            activity_definition=self.activity,
            created_by=self.admin,
        )
        self.order = ImagingOrder.objects.get(service_request=self.sr)
        self.study = ImagingStudy.objects.create(
            patient=self.patient,
            facility=self.facility,
            archive_id=ARCHIVE,
            study_uid=STUDY_UID,
            availability="available",
            created_by=self.admin,
        )
        OrderStudyLink.objects.create(
            order=self.order,
            study=self.study,
            method="manual",
            reason="Synthetic identity verified",
            created_by=self.admin,
        )
        role = self.create_role_with_permissions(
            [ServiceRequestPermissions.can_read_service_request.name]
        )
        self.role_assignment = self.attach_role_facility_organization_user(
            facility_organization=self.facility.default_internal_organization,
            user=self.reader,
            role=role,
        )
        self.detail = f"{PREFIX}orders/{self.order.external_id}/"
        self.study_detail = f"{PREFIX}studies/{self.study.external_id}/"

    def make_activity(self, facility):
        activity = baker.make(
            ActivityDefinition,
            facility=facility,
            status="active",
            slug=ActivityDefinition.calculate_slug_from_facility(
                facility.external_id, "synthetic-ct-" + uuid4().hex
            ),
            classification=ActivityDefinitionCategoryOptions.imaging.value,
            kind=ActivityDefinitionKindOptions.service_request.value,
            title="Generated CT protocol fixture",
        )
        self.protocols["protocols"][str(activity.external_id)] = {"modality": "CT"}
        return activity

    def make_session(self, *, revoked=False, expired=False, user=None):
        user = user or self.reader
        secret = "synthetic-viewer-capability-" + uuid4().hex
        session = ViewerSession.objects.create(
            user=user,
            study=self.study,
            archive_id=ARCHIVE,
            token_hash=hashlib.sha256(secret.encode()).hexdigest(),
            expires_at=timezone.now() + timedelta(minutes=-1 if expired else 5),
            revoked_at=timezone.now() if revoked else None,
            created_by=user,
            auth_fingerprint=hashlib.sha256(user.password.encode()).hexdigest(),
        )
        self.client.cookies[f"care_imaging_viewer_{session.external_id.hex}"] = secret
        return session

    def gateway(self, session, suffix):
        return f"{PREFIX}viewer/{session.external_id}/dicomweb/{suffix}"

    def clear_auth_preserving_cookies(self):
        # DRF force_authenticate(None) also logs out the test client and clears
        # cookies. Preserve them to exercise the actual capability validation.
        cookies = deepcopy(self.client.cookies)
        self.client.force_authenticate(user=None)
        self.client.cookies = cookies

    def test_actual_order_reader_can_retrieve_order(self):
        self.client.force_authenticate(user=self.reader)
        response = self.client.get(self.detail)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(str(response.data["id"]), str(self.order.external_id))

    def test_anonymous_cannot_list_orders_or_launch_viewer(self):
        self.clear_auth_preserving_cookies()
        for method, path in (
            (self.client.get, PREFIX + "orders/"),
            (self.client.get, self.detail),
            (self.client.get, self.study_detail),
            (self.client.post, self.study_detail + "viewer-sessions/"),
        ):
            with self.subTest(path=path):
                self.assertIn(method(path).status_code, {401, 403})

    def test_no_role_cannot_retrieve_or_launch_another_users_study(self):
        self.client.force_authenticate(user=self.stranger)
        for path in (self.detail, self.study_detail):
            with self.subTest(path=path):
                self.assertIn(self.client.get(path).status_code, {403, 404})
        response = self.client.post(
            self.study_detail + "viewer-sessions/", {}, format="json"
        )
        self.assertIn(response.status_code, {403, 404})

    def test_order_read_permission_does_not_leak_report_content(self):
        conclusion = "SYNTHETIC REPORT CONTENT WITH DISTINCT PERMISSION"
        baker.make(
            DiagnosticReport,
            patient=self.patient,
            facility=self.facility,
            encounter=self.encounter,
            service_request=self.sr,
            status="preliminary",
            conclusion=conclusion,
            created_by=self.admin,
        )
        self.client.force_authenticate(user=self.reader)
        for path in (self.detail, PREFIX + "orders/"):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 200, response.data)
                self.assertNotIn(conclusion, json.dumps(response.data, default=str))

    def test_order_reader_cannot_mutate_fulfillment(self):
        self.client.force_authenticate(user=self.reader)
        response = self.client.post(
            self.detail + "transition/",
            {"status": "arrived", "reason": "Unauthorized attempt"},
            format="json",
        )
        self.assertEqual(response.status_code, 403, response.data)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, "requested")

    def test_client_tenant_selector_does_not_change_resource_scope(self):
        self.client.force_authenticate(user=self.reader)
        response = self.client.get(
            self.detail + "?tenant_id=security-b&archive_id=foreign",
            HTTP_X_TENANT_ID="security-b",
        )
        self.assertIn(response.status_code, {200, 400})
        self.order.refresh_from_db()
        self.assertEqual(self.order.tenant_id, TENANT)
        self.assertEqual(archive_config().tenant_id, TENANT)
        self.assertEqual(archive_config().archive_id, ARCHIVE)

    def test_foreign_tenant_row_is_not_returned_even_to_superuser(self):
        # One DB fixture characterizes explicit row scoping only. Live separate
        # process/DB tests are independently required to prove deployment scope.
        with override_settings(CARE_IMAGING_TENANT_ID="security-b"):
            foreign = ImagingStudy.objects.create(
                patient=self.patient,
                facility=self.facility,
                archive_id="security-archive-b",
                study_uid=STUDY_UID,
                availability="available",
                created_by=self.admin,
            )
        self.client.force_authenticate(user=self.admin)
        response = self.client.get(f"{PREFIX}studies/{foreign.external_id}/")
        self.assertEqual(response.status_code, 404, response.data)
        response = self.client.get(PREFIX + "studies/")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertNotIn(
            str(foreign.external_id), json.dumps(response.data, default=str)
        )

    def test_expired_or_revoked_cookie_cannot_read_metadata(self):
        self.clear_auth_preserving_cookies()
        for options in ({"expired": True}, {"revoked": True}):
            with self.subTest(options=options):
                session = self.make_session(**options)
                response = self.client.get(
                    self.gateway(session, f"studies/{STUDY_UID}/metadata")
                )
                self.assertIn(response.status_code, {401, 403, 404})

    def test_wrong_cookie_and_missing_cookie_cannot_read_frames(self):
        session = self.make_session()
        path = self.gateway(
            session,
            f"studies/{STUDY_UID}/series/{SERIES_UID}/instances/{SOP_UID}/frames/1",
        )
        self.clear_auth_preserving_cookies()
        self.client.cookies.clear()
        self.assertIn(self.client.get(path).status_code, {401, 403, 404})
        self.client.cookies[f"care_imaging_viewer_{session.external_id.hex}"] = (
            "wrong-secret"
        )
        self.assertIn(self.client.get(path).status_code, {401, 403, 404})

    def test_scoped_cookie_authorizes_config_without_exposing_archive_secret(self):
        self.client.force_authenticate(user=self.reader)
        response = self.client.post(
            self.study_detail + "viewer-sessions/", {}, format="json"
        )
        self.assertEqual(response.status_code, 201, response.data)
        session = ViewerSession.objects.get(external_id=response.data["id"])
        cookie = response.cookies[f"care_imaging_viewer_{session.external_id.hex}"]
        self.assertTrue(cookie["httponly"])
        self.assertEqual(cookie["samesite"], "Strict")
        self.assertNotIn("token", response.data)
        self.clear_auth_preserving_cookies()
        config = self.client.get(f"{PREFIX}viewer/{session.external_id}/config.js")
        self.assertEqual(config.status_code, 200, config.content[:200])
        self.assertIn("no-store", config.get("Cache-Control", ""))
        for secret in (b"synthetic-test-secret-do-not-return", b"http://127.0.0.1:9"):
            self.assertNotIn(secret, config.content)

    def test_actual_core_logout_revokes_scoped_viewer_cookie(self):
        from rest_framework_simplejwt.tokens import RefreshToken

        self.client.force_authenticate(user=self.reader)
        issued = self.client.post(
            self.study_detail + "viewer-sessions/", {}, format="json"
        )
        self.assertEqual(issued.status_code, 201, issued.data)
        session = ViewerSession.objects.get(external_id=issued.data["id"])
        other_user = self.make_session(user=self.admin)
        refresh = RefreshToken.for_user(self.reader)
        access = str(refresh.access_token)
        self.clear_auth_preserving_cookies()
        self.client.credentials(HTTP_AUTHORIZATION="Bearer " + access)
        response = self.client.post(
            "/api/v1/auth/logout/",
            {"access": access, "refresh": str(refresh)},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        session.refresh_from_db()
        self.assertIsNotNone(session.revoked_at)
        other_user.refresh_from_db()
        self.assertIsNone(other_user.revoked_at)
        self.client.credentials()
        config = self.client.get(f"{PREFIX}viewer/{session.external_id}/config.js")
        self.assertIn(config.status_code, {401, 403, 404})

    def test_rejected_care_logout_keeps_viewer_session(self):
        from rest_framework_simplejwt.tokens import RefreshToken

        session = self.make_session()
        refresh = RefreshToken.for_user(self.reader)
        access = str(refresh.access_token)
        self.client.credentials(HTTP_AUTHORIZATION="Bearer " + access)
        response = self.client.post(
            "/api/v1/auth/logout/",
            {"access": access, "refresh": str(RefreshToken.for_user(self.stranger))},
            format="json",
        )
        self.assertEqual(response.status_code, 400, response.data)
        session.refresh_from_db()
        self.assertIsNone(session.revoked_at)

    def test_foreign_authenticated_actor_cannot_reuse_viewer_cookie(self):
        from rest_framework_simplejwt.tokens import AccessToken

        session = self.make_session()
        self.clear_auth_preserving_cookies()
        self.client.credentials(
            HTTP_AUTHORIZATION="Bearer " + str(AccessToken.for_user(self.stranger))
        )
        response = self.client.get(
            self.gateway(session, f"studies/{STUDY_UID}/metadata")
        )
        self.assertIn(response.status_code, {401, 403, 404})

    def test_owner_can_revoke_session_and_other_actor_cannot(self):
        session = self.make_session()
        path = f"{PREFIX}viewer-sessions/{session.external_id}/revoke/"
        self.client.force_authenticate(user=self.stranger)
        self.assertIn(self.client.post(path).status_code, {403, 404})
        session.refresh_from_db()
        self.assertIsNone(session.revoked_at)
        self.client.force_authenticate(user=self.reader)
        self.assertEqual(self.client.post(path).status_code, 204)
        session.refresh_from_db()
        self.assertIsNotNone(session.revoked_at)

    def test_lost_clinical_permission_invalidates_cookie(self):
        session = self.make_session()
        self.role_assignment.delete()
        self.clear_auth_preserving_cookies()
        response = self.client.get(f"{PREFIX}viewer/{session.external_id}/config.js")
        self.assertIn(response.status_code, {401, 403, 404})

    def test_disabled_user_and_password_change_invalidate_cookie(self):
        for change in ("disable", "password"):
            with self.subTest(change=change):
                session = self.make_session()
                if change == "disable":
                    self.reader.is_active = False
                else:
                    self.reader.is_active = True
                    self.reader.set_password("new-synthetic-password")
                self.reader.save()
                self.clear_auth_preserving_cookies()
                response = self.client.get(
                    f"{PREFIX}viewer/{session.external_id}/config.js"
                )
                self.assertIn(response.status_code, {401, 403, 404})

    def test_nonavailable_study_invalidates_cookie(self):
        session = self.make_session()
        self.study.availability = "receiving"
        self.study.save()
        self.clear_auth_preserving_cookies()
        response = self.client.get(f"{PREFIX}viewer/{session.external_id}/config.js")
        self.assertIn(response.status_code, {401, 403, 404})

    def test_different_deployment_cannot_resolve_session(self):
        session = self.make_session()
        self.clear_auth_preserving_cookies()
        with override_settings(CARE_IMAGING_TENANT_ID="security-b"):
            response = self.client.get(
                f"{PREFIX}viewer/{session.external_id}/config.js"
            )
        self.assertIn(response.status_code, {401, 403, 404})

    def test_study_archive_binding_change_invalidates_cookie(self):
        session = self.make_session()
        self.study.archive_id = "different-archive"
        with self.assertRaises(DjangoValidationError):
            self.study.save()
        self.study.refresh_from_db()
        self.assertEqual(self.study.archive_id, ARCHIVE)
        self.clear_auth_preserving_cookies()
        with override_settings(CARE_IMAGING_ARCHIVE_ID="different-archive"):
            response = self.client.get(
                f"{PREFIX}viewer/{session.external_id}/config.js"
            )
        self.assertIn(response.status_code, {401, 403, 404})

    def test_broad_queries_admin_paths_wrong_study_and_methods_deny(self):
        session = self.make_session()
        self.clear_auth_preserving_cookies()
        for suffix in (
            "studies",
            "series",
            "instances",
            "system",
            "tools/find",
            "http://127.0.0.1:9/system",
            "studies/2.25.999/metadata",
            f"studies/{STUDY_UID}/../../system",
            f"studies/{STUDY_UID}/%2e%2e/%2e%2e/system",
            f"studies/{STUDY_UID}/metadata?StudyInstanceUID=2.25.999",
            f"studies/{STUDY_UID}/metadata?limit=1&limit=2",
        ):
            with self.subTest(suffix=suffix):
                self.assertIn(
                    self.client.get(self.gateway(session, suffix)).status_code, DENIED
                )
        path = self.gateway(session, f"studies/{STUDY_UID}/metadata")
        for method in (
            self.client.post,
            self.client.put,
            self.client.patch,
            self.client.delete,
        ):
            with self.subTest(method=method.__name__):
                self.assertIn(method(path).status_code, DENIED)

    def test_ordinary_viewer_cookie_cannot_export_original_dicom(self):
        session = self.make_session()
        self.clear_auth_preserving_cookies()
        study = f"studies/{STUDY_UID}"
        series = study + f"/series/{SERIES_UID}"
        instance = series + f"/instances/{SOP_UID}"
        for suffix in (study, series, instance):
            for method in (self.client.get, self.client.head):
                with self.subTest(suffix=suffix, method=method.__name__):
                    response = method(
                        self.gateway(session, suffix),
                        HTTP_ACCEPT='multipart/related; type="application/dicom"',
                    )
                    # The archive is intentionally unreachable: this must deny
                    # before upstream lookup/streaming, not return an I/O error.
                    self.assertIn(response.status_code, {403, 404, 405})

    def test_unallowlisted_or_credentialed_upstream_is_rejected(self):
        for url in (
            "http://169.254.169.254",
            "http://user:secret@127.0.0.1:9",
            "http://127.0.0.1:9?upstream=http://169.254.169.254",
            "http://127.0.0.1:9/../../system",
            "file:///etc/passwd",
        ):
            with self.subTest(url=url), override_settings(CARE_IMAGING_ARCHIVE_URL=url):
                with self.assertRaises(ConfigurationUnavailable):
                    archive_config()

    def test_direct_core_api_cannot_finalize_imaging_report_before_qc(self):
        self.client.force_authenticate(user=self.admin)
        path = reverse(
            "diagnostic_report-list",
            kwargs={"patient_external_id": self.patient.external_id},
        )
        response = self.client.post(
            path,
            {
                "service_request": str(self.sr.external_id),
                "status": "final",
                "conclusion": "Attempt without available QC-approved workflow",
                "category": {
                    "system": "http://terminology.hl7.org/CodeSystem/v2-0074",
                    "code": "RAD",
                    "display": "Radiology",
                },
            },
            format="json",
        )
        self.assertEqual(response.status_code, 400, response.data)
        self.assertFalse(
            DiagnosticReport.objects.filter(
                service_request=self.sr, status="final"
            ).exists()
        )

    def test_other_facility_study_uid_is_quarantined_before_archive_write(self):
        from pydicom.dataset import FileDataset, FileMetaDataset
        from pydicom.uid import CTImageStorage, ExplicitVRLittleEndian

        from care_imaging.ingestion import ingest_file

        other_facility = self.create_facility(user=self.admin)
        other_encounter = self.create_encounter(
            patient=self.patient,
            facility=other_facility,
            organization=other_facility.default_internal_organization,
        )
        sr = self.create_service_request(
            patient=self.patient,
            facility=other_facility,
            encounter=other_encounter,
            status="active",
            intent="order",
            category="imaging",
            priority="routine",
            title="Other facility synthetic order",
            activity_definition=self.make_activity(other_facility),
            created_by=self.admin,
        )
        other_order = ImagingOrder.objects.get(service_request=sr)
        meta = FileMetaDataset()
        meta.MediaStorageSOPClassUID = CTImageStorage
        meta.MediaStorageSOPInstanceUID = SOP_UID
        meta.TransferSyntaxUID = ExplicitVRLittleEndian
        data = FileDataset(None, {}, file_meta=meta, preamble=b"\0" * 128)
        data.SOPClassUID = CTImageStorage
        data.SOPInstanceUID = SOP_UID
        data.StudyInstanceUID = STUDY_UID
        data.SeriesInstanceUID = SERIES_UID
        data.PatientID = str(self.patient.external_id)
        data.AccessionNumber = other_order.accession
        data.Modality = "CT"
        data.Rows = data.Columns = 1
        data.SamplesPerPixel = 1
        data.PhotometricInterpretation = "MONOCHROME2"
        data.BitsAllocated = data.BitsStored = 16
        data.HighBit = 15
        data.PixelRepresentation = 0
        data.PixelSpacing = [1, 1]
        data.ImageOrientationPatient = [1, 0, 0, 0, 1, 0]
        data.ImagePositionPatient = [0, 0, 0]
        data.PixelData = b"\x00\x00"
        payload = BytesIO()
        data.save_as(payload, enforce_file_format=True)
        upload = SimpleUploadedFile(
            "synthetic.dcm", payload.getvalue(), content_type="application/dicom"
        )
        with TemporaryDirectory(prefix="care-imaging-security-") as spool:
            with override_settings(CARE_IMAGING_QUARANTINE_ROOT=spool):
                # The configured archive is intentionally unreachable. A safe
                # facility collision is resolved before any archive I/O.
                ingest = ingest_file(self.admin, upload, other_facility, other_order)
        self.assertEqual(ingest.state, "quarantined")
        self.study.refresh_from_db()
        self.assertEqual(self.study.availability, "available")
        self.assertEqual(self.study.facility_id, self.facility.pk)
        self.assertFalse(other_order.study_links.exists())

    def reporting_draft(self):
        self.order.status = "reporting"
        self.order.qc_approved_at = timezone.now()
        self.order.qc_approved_by = self.admin
        self.order.save()
        category = {
            "system": "http://terminology.hl7.org/CodeSystem/v2-0074",
            "code": "RAD",
            "display": "Radiology",
        }
        report = baker.make(
            DiagnosticReport,
            patient=self.patient,
            facility=self.facility,
            encounter=self.encounter,
            service_request=self.sr,
            status="preliminary",
            category=category,
            conclusion="Original synthetic interpretation",
            created_by=self.admin,
            updated_by=self.admin,
        )
        path = reverse(
            "diagnostic_report-detail",
            kwargs={
                "patient_external_id": self.patient.external_id,
                "external_id": report.external_id,
            },
        )
        self.client.force_authenticate(user=self.admin)
        return report, path, category

    def test_core_finalization_requires_explicit_report_study_provenance(self):
        report, path, category = self.reporting_draft()
        response = self.client.patch(
            path, {"status": "final", "category": category}, format="json"
        )
        self.assertEqual(response.status_code, 400, response.data)
        report.refresh_from_db()
        self.assertEqual(report.status, "preliminary")

    def test_linked_qc_approved_report_can_finalize_with_a_source_snapshot(self):
        report, path, category = self.reporting_draft()
        linked = self.client.post(
            self.study_detail + "report-links/",
            {"report_id": str(report.external_id)},
            format="json",
        )
        self.assertEqual(linked.status_code, 201, linked.data)
        finalized = self.client.patch(
            path, {"status": "final", "category": category}, format="json"
        )
        self.assertEqual(finalized.status_code, 200, finalized.data)
        self.assertEqual(finalized.data["status"], "final")
        sources = self.client.get(self.study_detail + "report-links/")
        self.assertEqual(sources.status_code, 200, sources.data)
        snapshot = sources.data["results"][0]["source_snapshot"]
        self.assertEqual(snapshot["study_uid"], self.study.study_uid)

    def test_final_report_source_links_are_immutable_with_idempotent_replay(self):
        report, path, category = self.reporting_draft()
        original = self.client.post(
            self.study_detail + "report-links/",
            {"report_id": str(report.external_id)},
            format="json",
        )
        self.assertEqual(original.status_code, 201, original.data)
        finalized = self.client.patch(
            path, {"status": "final", "category": category}, format="json"
        )
        self.assertEqual(finalized.status_code, 200, finalized.data)
        replay = self.client.post(
            self.study_detail + "report-links/",
            {"report_id": str(report.external_id)},
            format="json",
        )
        self.assertEqual(replay.status_code, 201, replay.data)
        self.assertEqual(replay.data["id"], original.data["id"])
        another = ImagingStudy.objects.create(
            patient=self.patient,
            facility=self.facility,
            archive_id=ARCHIVE,
            study_uid="2.25.168027033221587947644798676857436915099",
            availability="available",
            created_by=self.admin,
        )
        OrderStudyLink.objects.create(
            order=self.order,
            study=another,
            method="manual",
            reason="Second synthetic study",
            created_by=self.admin,
        )
        denied = self.client.post(
            f"{PREFIX}studies/{another.external_id}/report-links/",
            {"report_id": str(report.external_id)},
            format="json",
        )
        self.assertEqual(denied.status_code, 400, denied.data)
