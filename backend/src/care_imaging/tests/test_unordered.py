from django.test import override_settings
from care.utils.tests.base import CareAPITestBase
from care.emr.models.patient import PatientUser
from care.emr.models.service_request import ServiceRequest
from care_imaging.models import (
    ImagingStudy,
    IngestSession,
    ReconciliationCase,
    OrderStudyLink,
)


@override_settings(
    CARE_IMAGING_LEGACY_WORKFLOW_ENABLED=True,
    CARE_IMAGING_TENANT_ID="unordered-a",
    CARE_IMAGING_ARCHIVE_ID="unordered-archive",
    CARE_IMAGING_ARCHIVE_URL="http://127.0.0.1:9",
    CARE_IMAGING_ARCHIVE_USERNAME="fixture",
    CARE_IMAGING_ARCHIVE_PASSWORD="synthetic-fixture-only",
    CARE_IMAGING_ARCHIVE_ALLOWLIST=["http://127.0.0.1:9"],
)
class UnorderedImportTests(CareAPITestBase):
    def setUp(self):
        super().setUp()
        self.admin = self.create_super_user()
        self.reconciler = self.create_user()
        self.facility = self.create_facility(user=self.admin)
        self.patient = self.create_patient()
        self.other_patient = self.create_patient()
        facility_role = self.create_role_with_permissions(
            ["can_import_imaging", "can_reconcile_imaging", "can_read_service_request"]
        )
        self.attach_role_facility_organization_user(
            facility_organization=self.facility.default_internal_organization,
            user=self.reconciler,
            role=facility_role,
        )
        patient_role = self.create_role_with_permissions(
            ["can_list_patients", "can_view_clinical_data"]
        )
        self.patient_grant = PatientUser.objects.create(
            patient=self.patient, user=self.reconciler, role=patient_role
        )
        self.study = ImagingStudy.objects.create(
            facility=self.facility,
            archive_id="unordered-archive",
            study_uid="2.25.1029384756",
            availability="quarantined",
            provenance={"source": "manual_upload"},
        )
        self.ingest = IngestSession.objects.create(
            facility=self.facility, state="quarantined", study=self.study
        )
        self.case = ReconciliationCase.objects.create(
            facility=self.facility,
            ingest=self.ingest,
            study=self.study,
            kind="identity_review",
            reason="External import requires explicit patient review",
        )
        self.url = f"/api/care_imaging/reconciliation/{self.case.external_id}/resolve/"
        self.client.force_authenticate(user=self.reconciler)

    def test_patient_only_resolution_uses_core_access_and_creates_no_fake_order(self):
        before = ServiceRequest.objects.count()
        response = self.client.post(
            self.url,
            {
                "patient_id": str(self.patient.external_id),
                "reason": "Explicit synthetic external study review",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.study.refresh_from_db()
        self.assertEqual(self.study.patient_id, self.patient.pk)
        self.assertEqual(self.study.availability, "receiving")
        self.assertEqual(
            self.study.provenance["link_method"], "patient_only_manual_review"
        )
        self.assertFalse(OrderStudyLink.objects.filter(study=self.study).exists())
        self.assertEqual(ServiceRequest.objects.count(), before)
        detail = self.client.get(f"/api/care_imaging/studies/{self.study.external_id}/")
        self.assertEqual(detail.status_code, 200, detail.data)
        self.assertTrue(detail.data["orderless"])
        self.assertFalse(detail.data["reporting_supported"])

    def test_facility_reconciliation_permission_does_not_grant_other_patient_access(
        self,
    ):
        response = self.client.post(
            self.url,
            {
                "patient_id": str(self.other_patient.external_id),
                "reason": "Unauthorized patient",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 403, response.data)
        self.study.refresh_from_db()
        self.assertIsNone(self.study.patient_id)

    def test_removed_core_patient_role_revokes_unordered_study_access(self):
        response = self.client.post(
            self.url,
            {
                "patient_id": str(self.patient.external_id),
                "reason": "Synthetic matching review",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.patient_grant.delete()
        response = self.client.get(
            f"/api/care_imaging/studies/{self.study.external_id}/"
        )
        self.assertEqual(response.status_code, 403, response.data)

    def test_case_facility_cannot_rebind_another_facility_study(self):
        another = self.create_facility(user=self.admin)
        self.case.facility = another
        self.case.save()
        self.client.force_authenticate(user=self.admin)
        response = self.client.post(
            self.url,
            {
                "patient_id": str(self.patient.external_id),
                "reason": "Wrong facility review",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 400, response.data)
        self.study.refresh_from_db()
        self.assertIsNone(self.study.patient_id)
