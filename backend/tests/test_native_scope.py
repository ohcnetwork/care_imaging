"""Independent native CARE association policy checks using real host permissions.

Run with CARE's test runner and the isolated PostgreSQL test database. No archive,
authorization, clinical API, permission role or ORM result is mocked. The archive
address is deliberately unreachable: these denial/list checks must not perform
archive I/O. Real custody and viewer rendering are separate live proofs.
"""

import uuid

from django.test import override_settings
from model_bakery import baker

from care.emr.models import Procedure
from care.security.permissions.encounter import EncounterPermissions
from care.security.permissions.service_request import ServiceRequestPermissions
from care.utils.tests.base import CareAPITestBase
from care_imaging.models import (
    ImagingOrder,
    ImagingStudy,
    ProcedureStep,
    StudyClinicalLink,
)


@override_settings(
    CARE_IMAGING_TENANT_ID="native-security-a",
    CARE_IMAGING_LEGACY_WORKFLOW_ENABLED=False,
    CARE_IMAGING_ARCHIVE_ID="native-security-archive",
    CARE_IMAGING_ARCHIVE_URL="http://127.0.0.1:9",
    CARE_IMAGING_ARCHIVE_ALLOWLIST=["http://127.0.0.1:9"],
    CARE_IMAGING_ARCHIVE_USERNAME="synthetic-fixture",
    CARE_IMAGING_ARCHIVE_PASSWORD="synthetic-only-unreachable-archive",
)
class NativeAssociationPolicyTests(CareAPITestBase):
    def setUp(self):
        super().setUp()
        self.admin = self.create_super_user()
        self.facility = self.create_facility(user=self.admin)
        self.patient = self.create_patient()
        self.encounter = self.encounter_for(self.patient)
        self.sr = self.create_service_request(
            patient=self.patient,
            facility=self.facility,
            encounter=self.encounter,
            title="Generated native security request",
            category="imaging",
            status="active",
            intent="order",
            priority="routine",
            created_by=self.admin,
        )
        self.study = ImagingStudy.objects.create(
            patient=self.patient,
            facility=self.facility,
            archive_id="native-security-archive",
            study_uid="2.25." + str(uuid.uuid4().int),
            availability="available",
            instance_count=1,
            created_by=self.admin,
        )
        self.link = StudyClinicalLink.objects.create(
            service_request=self.sr, study=self.study, created_by=self.admin
        )
        self.procedure = self.procedure_for(self.patient, self.encounter)
        self.images_url = (
            f"/api/care_imaging/native/service-requests/{self.sr.external_id}/images/"
        )
        self.associate_url = f"/api/care_imaging/native/service-requests/{self.sr.external_id}/studies/{self.study.external_id}/procedure/"

    def encounter_for(self, patient):
        return self.create_encounter(
            patient=patient,
            facility=self.facility,
            organization=self.facility.default_internal_organization,
        )

    def procedure_for(self, patient, encounter, *, status="unknown"):
        return baker.make(
            Procedure,
            patient=patient,
            encounter=encounter,
            status=status,
            code={
                "system": "http://snomed.info/sct",
                "code": "77477000",
                "display": "Computed tomography",
            },
        )

    def user_with(self, permissions):
        user = self.create_user(is_active=True)
        role = self.create_role_with_permissions(permissions)
        self.attach_role_facility_organization_user(
            self.facility.default_internal_organization, user, role
        )
        return user

    def test_native_read_positive_control_does_not_create_parallel_workflow(self):
        self.client.force_authenticate(self.admin)
        response = self.client.get(self.images_url)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(
            response.data["service_request"]["id"], str(self.sr.external_id)
        )
        self.assertEqual(
            [row["id"] for row in response.data["studies"]],
            [str(self.study.external_id)],
        )
        self.assertFalse(ImagingOrder.objects.exists())
        self.assertFalse(ProcedureStep.objects.exists())

    def test_anonymous_and_unrelated_user_cannot_read_native_image_associations(self):
        for actor in (None, self.create_user(is_active=True)):
            self.client.force_authenticate(actor)
            with self.subTest(authenticated=actor is not None):
                self.assertIn(
                    self.client.get(self.images_url).status_code, {401, 403, 404}
                )
                result = self.client.post(
                    self.associate_url,
                    {"procedure_id": str(self.procedure.external_id)},
                    format="json",
                )
                self.assertIn(result.status_code, {401, 403, 404})
        self.link.refresh_from_db()
        self.assertIsNone(self.link.procedure_id)

    def test_import_permission_does_not_replace_native_service_request_read(self):
        importer = self.user_with(["can_import_imaging"])
        self.client.force_authenticate(importer)
        self.assertIn(self.client.get(self.images_url).status_code, {403, 404})

    def test_request_reader_without_clinical_read_cannot_inspect_procedures(self):
        self.link.procedure = self.procedure
        self.link.save()
        reader = self.user_with(
            [ServiceRequestPermissions.can_read_service_request.name]
        )
        self.client.force_authenticate(reader)
        response = self.client.get(self.images_url)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["procedures"], [])
        self.assertEqual(response.data["associations"][0]["procedure_id"], None)
        self.assertFalse(response.data["permissions"]["can_associate_procedure"])

    def test_clinical_reader_without_clinical_write_cannot_associate_procedure(self):
        reader = self.user_with(
            [
                ServiceRequestPermissions.can_read_service_request.name,
                EncounterPermissions.can_read_encounter_clinical_data.name,
            ]
        )
        self.client.force_authenticate(reader)
        response = self.client.get(self.images_url)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(
            [row["id"] for row in response.data["procedures"]],
            [str(self.procedure.external_id)],
        )
        self.assertFalse(response.data["permissions"]["can_associate_procedure"])
        result = self.client.post(
            self.associate_url,
            {"procedure_id": str(self.procedure.external_id)},
            format="json",
        )
        self.assertEqual(result.status_code, 403, result.data)
        self.link.refresh_from_db()
        self.assertIsNone(self.link.procedure_id)

    def test_procedure_listing_stays_within_the_real_patient_and_encounter(self):
        self.procedure_for(self.patient, self.encounter_for(self.patient))
        other_patient = self.create_patient()
        self.procedure_for(other_patient, self.encounter_for(other_patient))
        self.client.force_authenticate(self.admin)
        response = self.client.get(self.images_url)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(
            [row["id"] for row in response.data["procedures"]],
            [str(self.procedure.external_id)],
        )

    def test_procedure_association_never_completes_the_native_procedure(self):
        self.client.force_authenticate(self.admin)
        response = self.client.post(
            self.associate_url,
            {"procedure_id": str(self.procedure.external_id)},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.procedure.refresh_from_db()
        self.link.refresh_from_db()
        self.assertEqual(self.procedure.status, "unknown")
        self.assertEqual(self.link.procedure_id, self.procedure.pk)

    def test_procedure_cannot_be_linked_across_patient_or_encounter(self):
        wrong_encounter = self.procedure_for(
            self.patient, self.encounter_for(self.patient)
        )
        other_patient = self.create_patient()
        wrong_patient = self.procedure_for(
            other_patient, self.encounter_for(other_patient)
        )
        self.client.force_authenticate(self.admin)
        for procedure in (wrong_encounter, wrong_patient):
            with self.subTest(procedure=procedure.external_id):
                result = self.client.post(
                    self.associate_url,
                    {"procedure_id": str(procedure.external_id)},
                    format="json",
                )
                self.assertEqual(result.status_code, 400, result.data)
        self.link.refresh_from_db()
        self.assertIsNone(self.link.procedure_id)

    def test_unknown_study_or_request_does_not_grant_an_association(self):
        self.client.force_authenticate(self.admin)
        for path in (
            self.associate_url.replace(str(self.study.external_id), str(uuid.uuid4())),
            self.associate_url.replace(str(self.sr.external_id), str(uuid.uuid4())),
        ):
            with self.subTest(path=path):
                result = self.client.post(
                    path,
                    {"procedure_id": str(self.procedure.external_id)},
                    format="json",
                )
                self.assertEqual(result.status_code, 404, result.data)

    def test_encounterless_request_has_no_invented_procedure_context(self):
        sr = self.create_service_request(
            patient=self.patient,
            facility=self.facility,
            encounter=None,
            title="Generated encounterless imaging request",
            category="imaging",
            status="active",
            intent="order",
            priority="routine",
            created_by=self.admin,
        )
        self.client.force_authenticate(self.admin)
        response = self.client.get(
            f"/api/care_imaging/native/service-requests/{sr.external_id}/images/"
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertIsNone(response.data["service_request"]["encounter_id"])
        self.assertEqual(response.data["procedures"], [])
        self.assertFalse(response.data["permissions"]["can_associate_procedure"])

    def test_trusted_tenant_row_scope_hides_other_tenant_study_links(self):
        # This is a model/query row-scope check, not a separate-deployment or
        # shared-runtime isolation claim. Those require two actual processes.
        self.client.force_authenticate(self.admin)
        with override_settings(CARE_IMAGING_TENANT_ID="native-security-b"):
            response = self.client.get(self.images_url)
            self.assertEqual(response.status_code, 200, response.data)
            self.assertEqual(response.data["studies"], [])
            result = self.client.post(
                self.associate_url,
                {"procedure_id": str(self.procedure.external_id)},
                format="json",
            )
            self.assertEqual(result.status_code, 404, result.data)
