from django.test import override_settings
from model_bakery import baker
from care.utils.tests.base import CareAPITestBase
from care.emr.models import ActivityDefinition, Procedure
from care_imaging.models import (
    ImagingOrder,
    ProcedureStep,
    ImagingStudy,
    StudyClinicalLink,
)


@override_settings(
    CARE_IMAGING_TENANT_ID="native-test",
    CARE_IMAGING_PATIENT_ID_ISSUER="NATIVE",
    CARE_IMAGING_LEGACY_WORKFLOW_ENABLED=False,
    CARE_IMAGING_ARCHIVE_ID="native-archive",
    CARE_IMAGING_ARCHIVE_URL="http://127.0.0.1:9",
    CARE_IMAGING_ARCHIVE_USERNAME="native-fixture",
    CARE_IMAGING_ARCHIVE_PASSWORD="native-test-only",
    CARE_IMAGING_ARCHIVE_ALLOWLIST=["http://127.0.0.1:9"],
)
class NativeTests(CareAPITestBase):
    def setUp(self):
        super().setUp()
        self.user = self.create_super_user()
        self.facility = self.create_facility(user=self.user)
        self.patient = self.create_patient()
        self.encounter = self.create_encounter(
            patient=self.patient,
            facility=self.facility,
            organization=self.facility.default_internal_organization,
        )
        self.activity = baker.make(
            ActivityDefinition, facility=self.facility, classification="imaging"
        )
        self.sr = self.create_service_request(
            patient=self.patient,
            facility=self.facility,
            encounter=self.encounter,
            activity_definition=self.activity,
            status="active",
            intent="order",
            category="imaging",
            priority="routine",
            created_by=self.user,
        )
        self.client.force_authenticate(self.user)
        self.url = (
            f"/api/care_imaging/native/service-requests/{self.sr.external_id}/images/"
        )

    def test_native_default_has_no_duplicate_workflow(self):
        self.assertFalse(ImagingOrder.objects.exists())
        self.assertFalse(ProcedureStep.objects.exists())
        config = self.client.get("/api/care_imaging/config/")
        self.assertEqual(config.data["workflow_mode"], "native")
        self.assertFalse(config.data["capabilities"]["scheduling"])
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(
            response.data["service_request"]["id"], str(self.sr.external_id)
        )
        self.assertEqual(response.data["studies"], [])

    def test_native_procedure_link_is_explicit_and_identity_checked(self):
        study = ImagingStudy.objects.create(
            patient=self.patient,
            facility=self.facility,
            archive_id="test",
            study_uid="2.25.19",
            availability="available",
        )
        StudyClinicalLink.objects.create(service_request=self.sr, study=study)
        procedure = baker.make(
            Procedure,
            patient=self.patient,
            encounter=self.encounter,
            status="unknown",
            code={"code": "71388002", "system": "http://snomed.info/sct"},
        )
        url = f"/api/care_imaging/native/service-requests/{self.sr.external_id}/studies/{study.external_id}/procedure/"
        response = self.client.post(
            url, {"procedure_id": str(procedure.external_id)}, format="json"
        )
        self.assertEqual(response.status_code, 200, response.data)
        procedure.refresh_from_db()
        self.assertEqual(procedure.status, "unknown")
        other_patient = self.create_patient()
        other_encounter = self.create_encounter(
            patient=other_patient,
            facility=self.facility,
            organization=self.facility.default_internal_organization,
            created_by=self.user,
        )
        other = baker.make(
            Procedure,
            patient=other_patient,
            encounter=other_encounter,
            created_by=self.user,
        )
        response = self.client.post(
            url, {"procedure_id": str(other.external_id)}, format="json"
        )
        self.assertEqual(response.status_code, 400, response.data)

    def native_binding(self):
        from care_imaging.native import binding_for

        return binding_for(self.sr)

    def test_cancelled_request_rejected_before_file_spooling(self):
        from care_imaging.ingestion import ingest_file
        from rest_framework.exceptions import ValidationError

        binding = self.native_binding()
        self.sr.status = "revoked"
        self.sr.save()
        with self.assertRaises(ValidationError):
            ingest_file(self.user, None, self.facility, native_request=binding)
        self.assertFalse(ImagingOrder.objects.exists())

    def test_native_identifier_mismatch_quarantines_before_archive_io(self):
        from pathlib import Path
        from care_imaging.ingestion import _archive_ingest
        from care_imaging.models import IngestSession, SOPReceipt

        binding = self.native_binding()
        ingest = IngestSession.objects.create(
            facility=self.facility, native_request=binding, created_by=self.user
        )
        tags = {
            "issuer": "WRONG",
            "patient_id": str(self.patient.external_id),
            "accession": binding.accession,
        }
        result = _archive_ingest(
            ingest,
            Path("/not-opened"),
            "f" * 64,
            1,
            tags,
            self.user,
            self.facility,
            None,
            binding,
        )
        self.assertEqual(result.state, "quarantined")
        self.assertFalse(SOPReceipt.objects.exists())

    def test_native_idempotency_cannot_rebind_other_request(self):
        import tempfile
        from pathlib import Path
        from care_imaging.ingestion import reserve_ingest, Conflict
        from care_imaging.native import binding_for

        binding = self.native_binding()
        other = self.create_service_request(
            patient=self.patient,
            facility=self.facility,
            encounter=self.encounter,
            status="active",
            intent="order",
            category="imaging",
            priority="routine",
        )
        other_binding = binding_for(other)
        with tempfile.TemporaryDirectory() as directory:
            original = Path(directory) / "first.dcm"
            original.write_bytes(b"same synthetic bytes")
            reserve_ingest(
                self.user,
                self.facility,
                None,
                "native-same-key",
                original,
                "f" * 64,
                20,
                "native-archive",
                binding,
            )
            duplicate = Path(directory) / "second.dcm"
            duplicate.write_bytes(b"same synthetic bytes")
            with self.assertRaises(Conflict):
                reserve_ingest(
                    self.user,
                    self.facility,
                    None,
                    "native-same-key",
                    duplicate,
                    "f" * 64,
                    20,
                    "native-archive",
                    other_binding,
                )
            self.assertTrue(original.exists())
            self.assertFalse(duplicate.exists())
