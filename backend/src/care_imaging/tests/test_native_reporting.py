import base64
import json
from copy import deepcopy
from hashlib import sha256
from io import BytesIO
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.utils import timezone
from model_bakery import baker
from PIL import Image

from care.emr.models import (
    ActivityDefinition,
    DiagnosticReport,
    FileUpload,
    Observation,
    ObservationDefinition,
    Procedure,
)
from care.utils.tests.base import CareAPITestBase
from care_imaging.archive import Orthanc
from care_imaging.models import (
    AuditEvent,
    ImagingOrder,
    ImagingStudy,
    IngestSession,
    OrderStudyLink,
    ProcedureStep,
    ReportStudyLink,
    ReconciliationCase,
    SOPReceipt,
    StudyClinicalLink,
)
from care_imaging.tests.test_profiles import instance

IMAGE_METADATA = [
    {
        "0020000D": {"Value": ["2.25.9301"]},
        "0020000E": {"Value": ["2.25.9311"]},
        "00080018": {"Value": ["2.25.9321"]},
        "00280011": {"Value": [20]},  # Source columns, not the 8px capture.
        "00280010": {"Value": [12]},
    }
]


FIGURE_POLICY = {
    "tenant_id": "native-report-a",
    "modalities": {
        "CT": [
            {"provider": "Local", "model": "Synthetic", "ct_task": "segmentation"},
        ]
    },
}


@override_settings(
    CARE_IMAGING_TENANT_ID="native-report-a",
    CARE_IMAGING_LEGACY_WORKFLOW_ENABLED=False,
    CARE_IMAGING_ARCHIVE_ID="native-report-archive",
    CARE_IMAGING_ARCHIVE_URL="http://127.0.0.1:9",
    CARE_IMAGING_ARCHIVE_USERNAME="synthetic-fixture",
    CARE_IMAGING_ARCHIVE_PASSWORD="synthetic-fixture-only",
    CARE_IMAGING_ARCHIVE_ALLOWLIST=["http://127.0.0.1:9"],
)
class NativeReportTests(CareAPITestBase):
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
        self.request = self.create_service_request(
            patient=self.patient,
            facility=self.facility,
            encounter=self.encounter,
            title="Synthetic native imaging request",
            status="active",
            intent="order",
            category="imaging",
            priority="routine",
            created_by=self.user,
        )
        self.client.force_authenticate(self.user)

    def study(self, number=1, *, complete=True, procedure=None, original=None):
        study = ImagingStudy.objects.create(
            patient=self.patient,
            facility=self.facility,
            archive_id="native-report-archive",
            study_uid=f"2.25.930{number}",
            availability="available",
            instance_count=1,
            series_count=1,
            created_by=self.user,
        )
        StudyClinicalLink.objects.create(
            service_request=self.request,
            study=study,
            procedure=procedure,
            reason="Synthetic native clinical source",
            created_by=self.user,
        )
        if complete:
            ingest = IngestSession.objects.create(
                facility=self.facility,
                study=study,
                state="completed",
                created_by=self.user,
            )
            SOPReceipt.objects.create(
                ingest=ingest,
                archive_id=study.archive_id,
                study_uid=study.study_uid,
                series_uid=f"2.25.931{number}",
                sop_uid=f"2.25.932{number}",
                checksum=sha256(original).hexdigest() if original else "a" * 64,
                byte_count=len(original) if original else 100,
                archive_instance_id=f"synthetic-instance-{number}",
                verified_at=timezone.now(),
                created_by=self.user,
            )
        return study

    def report(self, **extra):
        defaults = {
            "facility": self.facility,
            "patient": self.patient,
            "encounter": self.encounter,
            "service_request": self.request,
            "status": "preliminary",
            "category": {
                "system": "http://terminology.hl7.org/CodeSystem/v2-0074",
                "code": "RAD",
            },
            "conclusion": "Synthetic native interpretation",
            "created_by": self.user,
            "updated_by": self.user,
        }
        defaults.update(extra)
        return DiagnosticReport.objects.create(**defaults)

    def test_native_order_creation_does_not_materialize_parallel_workflow(self):
        self.assertFalse(ImagingOrder.objects.exists())
        self.assertFalse(ProcedureStep.objects.exists())
        self.request.save()
        self.assertFalse(ImagingOrder.objects.exists())

    def test_native_draft_save_automatically_records_source(self):
        study = self.study()
        report = self.report()
        link = ReportStudyLink.objects.get(report=report, study=study)
        self.assertNotIn("source_snapshot", link.meta)
        self.assertFalse(ImagingOrder.objects.exists())

    def test_native_final_save_freezes_receipts_without_custom_qc_or_procedure(self):
        study = self.study()
        report = self.report()
        report.status = "final"
        report.save()
        snapshot = ReportStudyLink.objects.get(report=report, study=study).meta[
            "source_snapshot"
        ]
        self.assertEqual(snapshot["instance_count"], 1)
        self.assertEqual(len(snapshot["receipt_ids"]), 1)
        self.assertEqual(snapshot["service_request_id"], str(self.request.external_id))
        self.assertIsNone(snapshot["procedure_id"])
        self.assertFalse(ImagingOrder.objects.exists())
        self.assertFalse(Procedure.objects.exists())

    def test_direct_native_final_creation_captures_sources(self):
        study = self.study()
        report = self.report(status="final")
        self.assertIn(
            "source_snapshot",
            ReportStudyLink.objects.get(report=report, study=study).meta,
        )

    def test_receipt_incomplete_source_blocks_finality(self):
        self.study(complete=False)
        report = self.report()
        report.status = "final"
        with self.assertRaises(ValidationError):
            report.save()
        report.refresh_from_db()
        self.assertEqual(report.status, "preliminary")

    def test_procedure_identity_rechecked_at_finality(self):
        study = self.study()
        foreign_patient = self.create_patient()
        foreign_encounter = self.create_encounter(
            patient=foreign_patient,
            facility=self.facility,
            organization=self.facility.default_internal_organization,
        )
        foreign = baker.make(
            Procedure,
            patient=foreign_patient,
            encounter=foreign_encounter,
            status="completed",
        )
        # The model/API validates association writes; also defend against stale
        # imported/bulk-updated relationships at the final clinical boundary.
        StudyClinicalLink.objects.filter(study=study).update(procedure=foreign)
        report = self.report()
        report.status = "final"
        with self.assertRaises(ValidationError):
            report.save()

    def test_entered_in_error_procedure_blocks_report_finality(self):
        procedure = baker.make(
            Procedure,
            patient=self.patient,
            encounter=self.encounter,
            status="unknown",
        )
        self.study(procedure=procedure)
        # A valid association can later become invalid through CARE's native
        # Procedure editor. Finality must recheck current clinical authority.
        procedure.status = "entered_in_error"
        procedure.save(update_fields=["status"])
        report = self.report()
        report.status = "final"
        with self.assertRaises(ValidationError):
            report.save()

    def test_legacy_study_is_technical_source_in_native_default(self):
        study = self.study()
        StudyClinicalLink.objects.filter(study=study).delete()
        order = ImagingOrder.objects.create(
            service_request=self.request,
            facility=self.facility,
            accession="LEGACYNATIVE1",
            modality="CT",
            status="requested",
            created_by=self.user,
        )
        OrderStudyLink.objects.create(
            order=order,
            study=study,
            method="manual_review",
            reason="Retained old association",
            created_by=self.user,
        )
        report = self.report(status="final")
        self.assertIn(
            "source_snapshot",
            ReportStudyLink.objects.get(report=report, study=study).meta,
        )
        order.refresh_from_db()
        self.assertEqual(order.status, "requested")
        self.assertIsNone(order.qc_approved_at)

    def test_native_procedure_status_is_preserved_not_inferred_from_images(self):
        procedure = baker.make(
            Procedure, patient=self.patient, encounter=self.encounter, status="unknown"
        )
        study = self.study(procedure=procedure)
        report = self.report(status="final")
        procedure.refresh_from_db()
        self.assertEqual(procedure.status, "unknown")
        snapshot = ReportStudyLink.objects.get(report=report, study=study).meta[
            "source_snapshot"
        ]
        self.assertEqual(snapshot["procedure_id"], str(procedure.external_id))
        self.assertEqual(snapshot["procedure_status"], "unknown")

    def test_source_inserted_after_validation_is_not_silently_signed(self):
        from care_imaging.reporting import validate_imaging_final

        first = self.study()
        report = self.report()

        def validate_then_source_arrives(proposed):
            validated = validate_imaging_final(proposed)
            self.study(number=2)
            return validated

        with patch(
            "care_imaging.reporting.validate_imaging_final",
            side_effect=validate_then_source_arrives,
        ):
            report.status = "final"
            report.save()
        links = ReportStudyLink.objects.filter(report=report)
        self.assertEqual(links.count(), 1)
        self.assertEqual(links.get().study_id, first.pk)
        self.assertIn("source_snapshot", links.get().meta)

    def test_partial_save_without_status_does_not_freeze_a_draft(self):
        study = self.study()
        report = self.report()
        report.status = "final"
        report.note = "Only the note is being saved"
        report.save(update_fields=["note"])
        report.refresh_from_db()
        self.assertEqual(report.status, "preliminary")
        link = ReportStudyLink.objects.get(report=report, study=study)
        self.assertNotIn("source_snapshot", link.meta)

    def test_final_noop_does_not_attach_late_new_source(self):
        first = self.study()
        report = self.report(status="final")
        before = deepcopy(ReportStudyLink.objects.get(report=report, study=first).meta)
        self.study(number=2)
        report.save()
        self.assertEqual(ReportStudyLink.objects.filter(report=report).count(), 1)
        self.assertEqual(
            ReportStudyLink.objects.get(report=report, study=first).meta, before
        )

    def test_approval_through_care_records_the_validated_source(self):
        study = self.study()
        report = self.report()
        response = self.client.patch(
            f"/api/v1/patient/{self.patient.external_id}/diagnostic_report/{report.external_id}/",
            {"status": "final", "category": report.category},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["status"], "final")
        source = ReportStudyLink.objects.get(report=report, study=study)
        self.assertEqual(source.meta["source_snapshot"]["study_uid"], study.study_uid)

    def test_registered_imaging_request_cannot_finalize_without_sources(self):
        from care_imaging.native import binding_for

        binding_for(self.request)
        response = self.client.post(
            f"/api/v1/patient/{self.patient.external_id}/diagnostic_report/",
            {
                "service_request": str(self.request.external_id),
                "status": "final",
                "category": {
                    "system": "http://terminology.hl7.org/CodeSystem/v2-0074",
                    "code": "RAD",
                },
                "conclusion": "No matched images",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 400, response.data)
        self.assertFalse(DiagnosticReport.objects.exists())

    def test_hidden_source_cannot_finalize(self):
        study = self.study()
        ImagingStudy.objects.filter(pk=study.pk).update(hidden_at=timezone.now())
        with self.assertRaises(ValidationError):
            self.report(status="final")

    def test_open_reconciliation_source_cannot_finalize(self):
        study = self.study()
        ingest = IngestSession.objects.get(study=study)
        ReconciliationCase.objects.create(
            facility=self.facility,
            ingest=ingest,
            study=study,
            kind="late_image",
            reason="Synthetic unresolved review",
            created_by=self.user,
        )
        with self.assertRaises(ValidationError):
            self.report(status="final")

    @override_settings(CARE_IMAGING_TENANT_ID="")
    def test_unconfigured_plugin_preserves_core_finalization(self):
        report = self.report(status="final")
        self.assertEqual(report.status, "final")

    def test_unregistered_imaging_order_uses_care_approval(self):
        report = self.report(status="final")
        self.assertEqual(report.status, "final")
        self.assertFalse(ReportStudyLink.objects.filter(report=report).exists())

    def test_unlinked_core_report_finalization_remains_core_behavior(self):
        self.request.category = "laboratory"
        self.request.activity_definition = None
        self.request.save()
        report = self.report(status="final")
        self.assertEqual(report.status, "final")
        self.assertFalse(ReportStudyLink.objects.filter(report=report).exists())

    def key_image_data(self, modality="CT", original=None):
        study = self.study(original=original)
        study.modality = modality
        study.save(update_fields=["modality"])
        report = self.report()
        session = self.client.post(
            f"/api/care_imaging/studies/{study.external_id}/viewer-sessions/",
            {},
            format="json",
        )
        self.assertEqual(session.status_code, 201, session.data)
        return {
            "session_id": session.data["id"],
            "report_id": str(report.external_id),
            "series_uid": "2.25.9311",
            "sop_uid": "2.25.9321",
            "name": f"{modality} image 1",
        }

    def attach(self, fields, content=None):
        if content is None:
            stream = BytesIO()
            Image.new("RGB", (8, 8), "white").save(stream, "PNG")
            content = stream.getvalue()
        return self.client.post(
            f"/api/care_imaging/native/service-requests/{self.request.external_id}/key-images/",
            {**fields, "image": SimpleUploadedFile("frame.png", content, "image/png")},
            format="multipart",
        )

    def test_disabled_assistant_keeps_manual_image_upload(self):
        fields = self.key_image_data()
        url = f"/api/care_imaging/native/service-requests/{self.request.external_id}/key-images/"
        with (
            override_settings(CARE_IMAGING_AI_POLICY=None),
            patch.object(FileUpload.files_manager, "put_object") as put,
        ):
            result = self.client.post(
                url, {**fields, "suggested_regions": "[]"}, format="multipart"
            )
            self.assertEqual(result.status_code, 403)
            put.assert_not_called()
            self.assertEqual(self.attach(fields).status_code, 201)
            put.assert_called_once()

    @override_settings(CARE_IMAGING_AI_POLICY=FIGURE_POLICY)
    @patch("care_imaging.ai.previews.suggested_figure")
    @patch.object(FileUpload.files_manager, "put_object")
    def test_suggested_image_keeps_source_and_requires_one_input(self, put, render):
        fields = self.key_image_data()
        fields["suggested_regions"] = "[[100,100,200,200]]"
        url = f"/api/care_imaging/native/service-requests/{self.request.external_id}/key-images/"
        self.assertEqual(self.attach(fields).status_code, 400)
        self.assertEqual(
            self.client.post(
                url, {**fields, "include_measurements": True}, format="multipart"
            ).status_code,
            400,
        )
        render.assert_not_called()
        render.return_value = BytesIO(b"fixture"), {"marks": []}
        response = self.client.post(url, fields, format="multipart")
        self.assertEqual(response.status_code, 201, response.data)
        row = FileUpload.objects.get(external_id=response.data["id"])
        source = row.meta["care_imaging"]
        self.assertTrue(source["suggested"])
        self.assertFalse(source["include_measurements"])
        self.assertEqual(
            source["receipt_id"], str(SOPReceipt.objects.get().external_id)
        )
        put.assert_called_once()

    @override_settings(CARE_IMAGING_AI_POLICY=FIGURE_POLICY)
    @patch.object(FileUpload.files_manager, "put_object")
    @patch.object(Orthanc, "retrieve_instance")
    def test_ct_contour_round_trip_uses_verified_source_and_saved_view(
        self, retrieve, put
    ):
        ds = instance("CT")
        ds.BurnedInAnnotation = "NO"
        ds.StudyInstanceUID = "2.25.9301"
        ds.SeriesInstanceUID = "2.25.9311"
        ds.SOPInstanceUID = ds.file_meta.MediaStorageSOPInstanceUID = "2.25.9321"
        ds.Rows, ds.Columns = 601, 1201
        ds.PixelData = bytes(ds.Rows * ds.Columns * 2)
        from care_imaging.tests.test_imaging_ai import encode, response

        original = encode(ds)
        fields = self.key_image_data(original=original)
        retrieve.return_value = response(original)
        contour = [[600, 100], [900, 100], [900, 400], [600, 400]]
        base = f"/api/care_imaging/native/service-requests/{self.request.external_id}/"
        submitted = {
            **fields,
            "suggested_regions": "[[100,600,400,900]]",
            "suggested_contour": json.dumps(contour),
        }
        self.assertEqual(self.attach(submitted).status_code, 400)
        self.assertEqual(
            self.attach(
                {**fields, "suggested_contour": json.dumps(contour)}
            ).status_code,
            400,
        )
        for changes in (
            {"suggested_regions": "[]"},
            {"suggested_contour": " " * 4096 + json.dumps(contour)},
            {"suggested_contour": "[[1,1],[2,2],[3,3]]"},
        ):
            self.assertEqual(
                self.client.post(
                    base + "key-images/", {**submitted, **changes}, format="multipart"
                ).status_code,
                400,
            )
        retrieve.assert_not_called()
        put.assert_not_called()
        created = self.client.post(base + "key-images/", submitted, format="multipart")
        self.assertEqual(created.status_code, 201, created.data)
        retrieve.assert_called_once()
        put.assert_called_once()
        with Image.open(put.call_args.args[1]) as image:
            self.assertEqual(image.width, 1024)
            self.assertEqual(
                image.getpixel(
                    (round((image.width - 1) * 0.6), round((image.height - 1) * 0.25))
                ),
                (32, 211, 194),
            )
            self.assertIn((255, 202, 71), [color for _, color in image.getcolors()])
        views = self.client.get(base + f"reports/{fields['report_id']}/views/")
        self.assertEqual(views.status_code, 200, views.data)
        view = views.data["views"][0]
        self.assertEqual(view["id"], created.data["id"])
        self.assertEqual(view["sopUID"], fields["sop_uid"])
        state = view["presentation"]
        self.assertEqual(state["contour"], contour)
        self.assertEqual(state["marks"][0]["kind"], "arrow")
        self.assertEqual(state["marks"][0]["points"][0], [900, 150])
        # Browser captures cannot smuggle a contour into ordinary annotations.
        self.assertEqual(
            self.attach({**fields, "presentation": json.dumps(state)}).status_code, 400
        )
        put.assert_called_once()

    @patch.object(FileUpload.files_manager, "put_object")
    def test_key_image_is_native_attachment_with_verified_source(self, put):
        fields = self.key_image_data()
        response = self.attach(fields)
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["report_id"], fields["report_id"])
        row = FileUpload.objects.get(external_id=response.data["id"])
        self.assertEqual(row.associating_id, fields["report_id"])
        self.assertEqual(row.file_type, "diagnostic_report")
        self.assertTrue(row.upload_completed)
        self.assertEqual(row.get_extension(), ".png")
        self.assertEqual(row.meta["mime_type"], "image/png")
        source = row.meta["care_imaging"]
        self.assertEqual(
            source["receipt_id"], str(SOPReceipt.objects.get().external_id)
        )
        put.assert_called_once()
        stored = put.call_args.args[1]
        self.assertEqual(sha256(stored.getvalue()).hexdigest(), source["sha256"])
        self.assertEqual(Image.open(stored).size, (8, 8))
        self.assertEqual(DiagnosticReport.objects.get().status, "preliminary")

    @patch.object(FileUpload.files_manager, "put_object")
    def test_key_image_rejects_foreign_receipt_and_revoked_grant(self, put):
        fields = self.key_image_data()
        self.study(number=2)
        foreign = {**fields, "series_uid": "2.25.9312", "sop_uid": "2.25.9322"}
        self.assertEqual(self.attach(foreign).status_code, 404)
        self.client.post(
            f"/api/care_imaging/viewer-sessions/{fields['session_id']}/revoke/",
            {},
            format="json",
        )
        self.assertEqual(self.attach(fields).status_code, 403)
        put.assert_not_called()

    @patch.object(FileUpload.files_manager, "put_object")
    def test_key_image_requires_draft_on_same_order_and_report_permission(self, put):
        fields = self.key_image_data()
        with patch(
            "care_imaging.key_images.AuthorizationController.call",
            side_effect=lambda permission, *_: (
                permission != "can_write_diagnostic_report"
            ),
        ):
            self.assertEqual(self.attach(fields).status_code, 403)
        other = self.create_service_request(
            patient=self.patient,
            facility=self.facility,
            encounter=self.encounter,
            category="imaging",
            status="active",
            intent="order",
        )
        unrelated = self.report(service_request=other)
        self.assertEqual(
            self.attach(
                {**fields, "report_id": str(unrelated.external_id)}
            ).status_code,
            404,
        )
        report = DiagnosticReport.objects.get(external_id=fields["report_id"])
        report.status = "final"
        report.save()
        self.assertEqual(self.attach(fields).status_code, 400)
        put.assert_not_called()

    @patch.object(FileUpload.files_manager, "put_object", side_effect=OSError)
    def test_key_image_rejects_malformed_png_and_rolls_back_failed_storage(self, put):
        fields = self.key_image_data()
        self.assertEqual(self.attach(fields, b"invalid").status_code, 400)
        oversized = BytesIO()
        Image.new("RGB", (4097, 1)).save(oversized, "PNG")
        self.assertEqual(self.attach(fields, oversized.getvalue()).status_code, 400)
        put.assert_not_called()
        self.assertEqual(self.attach(fields).status_code, 503)
        self.assertFalse(FileUpload.objects.exists())
        self.assertFalse(
            AuditEvent.objects.filter(action="native.key_image_attached").exists()
        )

    def record_native_distance(self, report):
        distance = {
            "system": "http://dicom.nema.org/resources/ontology/DCM",
            "code": "121206",
            "display": "Distance",
        }
        mm = {"system": "http://unitsofmeasure.org", "code": "mm", "display": "mm"}
        definition = ObservationDefinition.objects.create(
            facility=self.facility,
            slug="image-length",
            title="Image length",
            category="imaging",
            status="active",
            code=distance,
            permitted_data_type="decimal",
            permitted_unit=mm,
        )
        self.request.activity_definition = ActivityDefinition.objects.create(
            facility=self.facility,
            classification="imaging",
            observation_result_requirements=[definition.pk],
        )
        self.request.save(update_fields=["activity_definition"])
        response = self.client.post(
            f"/api/v1/patient/{self.patient.external_id}/diagnostic_report/{report.external_id}/upsert_observations/",
            {
                "observations": [
                    {
                        "observation_definition": definition.slug,
                        "observation": {
                            "status": status,
                            "value_type": "decimal",
                            "effective_datetime": "2026-03-09T10:48:52.947Z",
                            "value": {"value": value, "unit": mm},
                        },
                    }
                    for status, value in [
                        ("final", "5.25"),
                        ("entered_in_error", "999"),
                    ]
                ]
            },
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        return Observation.objects.get(diagnostic_report=report, status="final")

    def test_native_result_keeps_recorded_identity_time_unit_and_verified_study(self):
        study = self.study()
        study.modality = "MR"
        study.save(update_fields=["modality"])
        report = self.report()
        row = self.record_native_distance(report)
        # Later configuration edits must not change an existing measurement.
        ObservationDefinition.objects.update(
            code={"code": "changed"}, permitted_unit={"code": "cm"}
        )
        path = f"/api/care_imaging/native/service-requests/{self.request.external_id}/reports/{report.external_id}/fhir/"
        response = self.client.get(path)
        self.assertEqual(response.status_code, 200, response.data)
        resources = {
            item["fullUrl"]: item["resource"] for item in response.data["entry"]
        }
        diagnostic = resources[report.external_id.urn]
        self.assertEqual(diagnostic["result"], [{"reference": row.external_id.urn}])
        self.assertNotIn("media", diagnostic)
        observation = resources[row.external_id.urn]
        self.assertEqual(observation["status"], "final")
        self.assertEqual(diagnostic["status"], "preliminary")
        self.assertEqual(observation["code"]["coding"], [row.main_code])
        self.assertEqual(
            observation["effectiveDateTime"], row.effective_datetime.isoformat()
        )
        self.assertEqual(
            observation["valueQuantity"],
            {
                "value": 5.25,
                "code": "mm",
                "unit": "mm",
                "system": "http://unitsofmeasure.org",
            },
        )
        self.assertNotIn("derivedFrom", observation)
        source = resources[diagnostic["study"][0]["reference"]]
        self.assertEqual(source["identifier"][0]["value"], "urn:oid:" + study.study_uid)
        self.assertNotIn("series", source)
        self.assertEqual(len(resources), 3)
        report.status = "final"
        report.save()
        self.study(number=2)
        approved = self.client.get(path)
        self.assertEqual(approved.status_code, 200, approved.data)
        final = approved.data["entry"][0]["resource"]
        self.assertEqual(final["study"], diagnostic["study"])
        self.assertEqual(final["status"], "final")
        self.assertNotIn("issued", final)

    def test_native_measurement_source_must_be_authorized_and_verified(self):
        study = self.study()
        report = self.report()
        self.record_native_distance(report)
        path = f"/api/care_imaging/native/service-requests/{self.request.external_id}/reports/{report.external_id}/fhir/"
        with patch("care_imaging.imaging_bundle.study_allowed", return_value=False):
            self.assertEqual(self.client.get(path).status_code, 403)
        ImagingStudy.objects.filter(pk=study.pk).update(instance_count=2)
        self.assertEqual(self.client.get(path).status_code, 400)

    @patch.object(Orthanc, "metadata", return_value=IMAGE_METADATA)
    @patch.object(FileUpload.files_manager, "put_object")
    def test_manual_and_viewer_measurements_are_distinct_even_at_same_value(
        self, put, metadata
    ):
        data = self.key_image_data()
        report = DiagnosticReport.objects.get()
        row = self.record_native_distance(report)
        state = {
            "width": 80,
            "level": 40,
            "rotation": 0,
            "invert": False,
            "marks": [
                {
                    "kind": "length",
                    "points": [[1, 1], [6.25, 1]],
                    "unit": "mm",
                    "value": 5.25,
                }
            ],
        }
        capture = self.attach(
            {**data, "presentation": json.dumps(state), "include_measurements": "true"}
        )
        self.assertEqual(capture.status_code, 201, capture.data)
        report.conclusion = f"![View](care-report-image:{capture.data['id']}/50/center)"
        report.save()
        with patch.object(
            FileUpload.files_manager,
            "get_object",
            return_value={"Body": BytesIO(put.call_args.args[1].getvalue())},
        ):
            response = self.client.get(
                f"/api/care_imaging/native/service-requests/{self.request.external_id}/reports/{report.external_id}/fhir/"
            )
        self.assertEqual(response.status_code, 200, response.data)
        resources = {
            item["fullUrl"]: item["resource"] for item in response.data["entry"]
        }
        diagnostic = resources[report.external_id.urn]
        self.assertEqual(len(diagnostic["study"]), 1)
        self.assertEqual(len(diagnostic["result"]), 2)
        manual, viewer = [resources[ref["reference"]] for ref in diagnostic["result"]]
        self.assertEqual(manual["id"], str(row.external_id))
        self.assertEqual(manual["valueQuantity"], viewer["valueQuantity"])
        self.assertNotIn("derivedFrom", manual)
        self.assertEqual(
            resources[viewer["derivedFrom"][0]["reference"]]["resourceType"],
            "ImagingSelection",
        )

    @patch.object(Orthanc, "metadata", return_value=IMAGE_METADATA)
    @patch.object(FileUpload.files_manager, "put_object")
    def test_marked_view_roundtrip_and_fhir_references(self, put, metadata):
        fields = self.key_image_data()
        state = {
            "width": 80,
            "level": 40,
            "rotation": 0,
            "invert": False,
            "center": [20, 12],
            "zoom": 1,
            "marks": [
                {
                    "kind": "length",
                    "points": [[1, 1], [4, 5]],
                    "unit": "mm",
                    "value": 5,
                },
                {"kind": "probe", "points": [[2, 3]], "unit": "1", "value": 20},
                {"kind": "probe", "points": [[10.25, 5]], "unit": "HU", "value": -12},
                {
                    "kind": "ellipse",
                    "points": [[8, 7], [8, 3], [4, 5], [12, 5]],
                    "unit": "mm2",
                    "value": 25.13,
                },
            ],
        }
        response = self.attach(
            {
                **fields,
                "presentation": json.dumps(state),
                "include_measurements": "true",
            }
        )
        self.assertEqual(response.status_code, 201, response.data)
        file_id = response.data["id"]
        base = f"/api/care_imaging/native/service-requests/{self.request.external_id}/reports/{fields['report_id']}/"
        views = self.client.get(base + "views/")
        self.assertEqual(views.status_code, 200, views.data)
        view = views.data["views"][0]
        self.assertEqual(view["presentation"], state)
        self.assertEqual(view["sopUID"], fields["sop_uid"])
        report = DiagnosticReport.objects.get()
        report.conclusion = (
            f"Finding\n\n![Site \\[A\\]](care-report-image:{file_id}/50/left)"
            f"\n\n![Comparison](care-report-image:{file_id}/75/right)"
        )
        report.save()
        payload = put.call_args.args[1].getvalue()
        with patch.object(
            FileUpload.files_manager,
            "get_object",
            side_effect=lambda _: {"Body": BytesIO(payload)},
        ):
            bundle = self.client.get(
                base + "fhir/", HTTP_ACCEPT="application/fhir+json"
            )
            metadata.assert_called_once_with("2.25.9301")
            repeat = self.client.get(base + "fhir/", HTTP_ACCEPT="application/json")
        self.assertEqual(bundle.status_code, 200, bundle.data)
        self.assertEqual(bundle["Content-Type"], "application/fhir+json")
        self.assertEqual(repeat["Content-Type"], "application/json")
        self.assertEqual(repeat.data, bundle.data)
        resources = {item["fullUrl"]: item["resource"] for item in bundle.data["entry"]}
        self.assertEqual(len(resources), len(bundle.data["entry"]))
        diagnostic = resources[report.external_id.urn]
        self.assertNotIn("imagingStudy", diagnostic)
        study = resources[diagnostic["study"][0]["reference"]]
        self.assertEqual(study["series"][0]["modality"]["coding"][0]["code"], "CT")
        for resource in (diagnostic, study):
            self.assertEqual(resource["meta"]["tag"][0]["code"], "SUBSETTED")
        self.assertNotEqual(study["id"], str(ImagingStudy.objects.get().external_id))
        self.assertEqual(
            [item["comment"] for item in diagnostic["media"]],
            ["Site [A]", "Comparison"],
        )
        self.assertEqual(diagnostic["media"][0]["link"], diagnostic["media"][1]["link"])
        files = FileUpload.objects.get(external_id=file_id)
        (provenance,) = [
            r for r in resources.values() if r["resourceType"] == "Provenance"
        ]
        self.assertEqual(provenance["target"], [diagnostic["media"][0]["link"]])
        self.assertEqual(provenance["recorded"], files.created_date.isoformat())
        self.assertEqual(
            provenance["agent"][0]["who"]["identifier"]["value"],
            self.user.external_id.urn,
        )
        source_refs = [entity["what"] for entity in provenance["entity"]]
        self.assertEqual(len(source_refs), 4)
        for source, (kind, coordinates) in zip(
            source_refs,
            [
                ("polyline", [1.5, 1.5, 4.5, 5.5]),
                ("point", [2.5, 3.5]),
                ("point", [10.75, 5.5]),
                ("ellipse", [4.5, 5.5, 12.5, 5.5, 8.5, 7.5, 8.5, 3.5]),
            ],
            strict=True,
        ):
            selection = resources[source["reference"]]
            self.assertEqual(selection["resourceType"], "ImagingSelection")
            self.assertEqual(selection["derivedFrom"], diagnostic["study"])
            self.assertEqual(selection["studyUid"], "2.25.9301")
            self.assertEqual(selection["seriesUid"], fields["series_uid"])
            (instance,) = selection["instance"]
            self.assertEqual(instance["uid"], fields["sop_uid"])
            self.assertEqual(
                instance["imageRegion2D"],
                [{"regionType": kind, "coordinate": coordinates}],
            )
        image = diagnostic["media"][0]["link"]
        document = resources[image["reference"]]
        self.assertEqual(document["resourceType"], "DocumentReference")
        attachment = document["content"][0]["attachment"]
        self.assertEqual(attachment["contentType"], "image/png")
        self.assertEqual(base64.b64decode(attachment["data"]), payload)
        for result, (index, code) in zip(
            diagnostic["result"], [(0, "mm"), (2, "[hnsf'U]"), (3, "mm2")], strict=True
        ):
            obs = resources[result["reference"]]
            self.assertEqual(obs["valueQuantity"]["code"], code)
            self.assertEqual(
                obs["valueQuantity"]["value"], state["marks"][index]["value"]
            )
            self.assertEqual(obs["derivedFrom"], [source_refs[index], image])
        self.assertNotIn("care-report-image:", str(bundle.data))
        self.assertNotIn("presentation", str(bundle.data))
        self.assertNotIn("http://127.", str(bundle.data))
        with patch.object(
            FileUpload.files_manager,
            "get_object",
            return_value={"Body": BytesIO(b"different")},
        ):
            self.assertEqual(self.client.get(base + "fhir/").status_code, 400)
        self.client.force_authenticate(None)
        self.assertIn(self.client.get(base + "views/").status_code, (401, 403))
        self.assertIn(self.client.get(base + "fhir/").status_code, (401, 403))

    @patch.object(Orthanc, "metadata", return_value=IMAGE_METADATA)
    @patch.object(FileUpload.files_manager, "put_object")
    def test_projection_exports_only_confirmed_angles_without_verified_calibration(
        self, put, metadata
    ):
        fields = self.key_image_data("DX")
        points = [[2, 2], [4, 2], [4, 4], [2, 4]]
        state = {
            "width": 4096,
            "level": 2048,
            "rotation": 90,
            "invert": False,
            "marks": [
                {"kind": "length", "points": points[:2], "unit": "mm", "value": 2},
                {
                    "kind": "ellipse",
                    "points": [[3, 4], [3, 2], [2, 3], [4, 3]],
                    "unit": "mm2",
                    "value": 3,
                },
                {"kind": "angle", "points": points[:3], "unit": "deg", "value": 90},
                {"kind": "arrow", "points": points[:2], "text": "Example"},
            ],
        }
        figures = []
        for confirmation in ({}, {"include_measurements": "true"}):
            response = self.attach(
                {**fields, "presentation": json.dumps(state), **confirmation}
            )
            self.assertEqual(response.status_code, 201, response.data)
            figures.append(
                f"![View](care-report-image:{response.data['id']}/50/center)"
            )
        report = DiagnosticReport.objects.get()
        report.conclusion = "".join(figures)
        report.save()
        payload = put.call_args.args[1].getvalue()
        with patch.object(
            FileUpload.files_manager,
            "get_object",
            side_effect=lambda _: {"Body": BytesIO(payload)},
        ):
            response = self.client.get(
                f"/api/care_imaging/native/service-requests/{self.request.external_id}/reports/{report.external_id}/fhir/"
            )
        self.assertEqual(response.status_code, 200, response.data)
        metadata.assert_called_once_with("2.25.9301")
        resources = {
            item["fullUrl"]: item["resource"] for item in response.data["entry"]
        }
        diagnostic = resources[report.external_id.urn]
        self.assertEqual(len(diagnostic["media"]), 2)
        self.assertEqual(len(diagnostic["result"]), 1)
        obs = resources[diagnostic["result"][0]["reference"]]
        self.assertEqual(obs["valueQuantity"]["code"], "deg")
        self.assertEqual(obs["derivedFrom"][1], diagnostic["media"][1]["link"])
        selection = resources[obs["derivedFrom"][0]["reference"]]
        self.assertEqual(
            selection["instance"][0]["imageRegion2D"],
            [{"regionType": "polyline", "coordinate": [2.5, 2.5, 4.5, 2.5, 4.5, 4.5]}],
        )
        arrows = [
            r
            for r in resources.values()
            if r["resourceType"] == "ImagingSelection"
            and "Example" in r["code"]["text"]
        ]
        self.assertEqual(len(arrows), 2)
        self.assertEqual(
            arrows[0]["instance"][0]["imageRegion2D"],
            [{"regionType": "polyline", "coordinate": [2.5, 2.5, 4.5, 2.5]}],
        )
        origins = [
            r["target"][0]
            for r in resources.values()
            if r["resourceType"] == "Provenance"
        ]
        self.assertCountEqual(origins, [item["link"] for item in diagnostic["media"]])

    @patch.object(FileUpload.files_manager, "put_object")
    def test_export_rejects_invalid_and_foreign_image_references(self, put):
        fields = self.key_image_data()
        figure_id = self.attach(fields).data["id"]
        other = self.report()
        path = f"/api/care_imaging/native/service-requests/{self.request.external_id}/reports/{other.external_id}/fhir/"
        for reference in (
            f"care-report-image:{figure_id}/50/left",  # Same order, different report.
            f"care-report-image:{figure_id}/35/right",
            f"care-report-image&#58;{figure_id}/50/center",
        ):
            with self.subTest(reference=reference):
                DiagnosticReport.objects.filter(pk=other.pk).update(
                    conclusion=f"![View]({reference})"
                )
                self.assertEqual(self.client.get(path).status_code, 400)

    @patch.object(FileUpload.files_manager, "put_object")
    def test_legacy_capture_keeps_source_without_fabricating_a_region(self, put):
        fields = self.key_image_data("MR")
        figure_id = self.attach(fields).data["id"]
        self.attach(fields)  # A saved figure that was never inserted.
        report = DiagnosticReport.objects.get()
        report.conclusion = f"![Only figure](care-report-image:{figure_id}/100/center)"
        report.save()
        with patch.object(
            FileUpload.files_manager,
            "get_object",
            return_value={"Body": BytesIO(put.call_args.args[1].getvalue())},
        ) as get:
            response = self.client.get(
                f"/api/care_imaging/native/service-requests/{self.request.external_id}/reports/{report.external_id}/fhir/"
            )
        self.assertEqual(response.status_code, 200, response.data)
        get.assert_called_once()
        resources = [entry["resource"] for entry in response.data["entry"]]
        (report,) = [r for r in resources if r["resourceType"] == "DiagnosticReport"]
        self.assertNotIn("result", report)
        self.assertEqual(len(report["media"]), 1)
        (selection,) = [r for r in resources if r["resourceType"] == "ImagingSelection"]
        self.assertEqual(selection["instance"][0]["uid"], fields["sop_uid"])
        self.assertNotIn("imageRegion2D", selection["instance"][0])

    @patch.object(FileUpload.files_manager, "put_object")
    def test_region_cannot_be_clipped_to_missing_or_smaller_source(self, put):
        fields = self.key_image_data("CR")
        state = {
            "width": 80,
            "level": 40,
            "rotation": 90,
            "invert": True,
            "marks": [{"kind": "arrow", "points": [[1, 1], [5, 12]], "text": "Marker"}],
        }
        figure_id = self.attach({**fields, "presentation": json.dumps(state)}).data[
            "id"
        ]
        report = DiagnosticReport.objects.get()
        report.conclusion = f"![Example](care-report-image:{figure_id}/50/center)"
        report.save()
        path = f"/api/care_imaging/native/service-requests/{self.request.external_id}/reports/{report.external_id}/fhir/"
        wrong_study = deepcopy(IMAGE_METADATA)
        wrong_study[0]["0020000D"]["Value"] = ["2.25.999"]
        with patch.object(
            FileUpload.files_manager,
            "get_object",
            side_effect=lambda _: {"Body": BytesIO(put.call_args.args[1].getvalue())},
        ):
            for rows in [[], wrong_study, IMAGE_METADATA]:
                with (
                    self.subTest(rows=rows),
                    patch.object(Orthanc, "metadata", return_value=rows),
                ):
                    self.assertEqual(self.client.get(path).status_code, 400)

    @patch.object(FileUpload.files_manager, "put_object")
    def test_invalid_geometry_and_foreign_units_rejected(self, put):
        fields = self.key_image_data()
        state = {
            "width": 80,
            "level": 40,
            "rotation": 0,
            "invert": False,
            "marks": [
                {
                    "kind": "length",
                    "value": 10,
                    "unit": "mm",
                    "points": [[1, 1], [2, 2]],
                }
            ],
        }
        for invalid in (
            {"unit": "HU"},
            {"value": float("inf")},
            {"points": [[1, 2]]},
            {"points": [[1, 2], [4, -100001]]},
            {"value": -1},
        ):
            mark = {**state["marks"][0], **invalid}
            response = self.attach(
                {**fields, "presentation": json.dumps({**state, "marks": [mark]})}
            )
            self.assertEqual(response.status_code, 400, response.data)
        arrow = {"kind": "arrow", "points": [[1, 1], [2, 2]]}
        for invalid in (
            {"width": 1},
            {"width": 1000001},
            {"level": -1000001},
            {"zoom": 0},
            {"zoom": 101},
            {"center": [100001, 12]},
            {"marks": [arrow]},
            {"marks": [{**arrow, "text": "  "}]},
            {"marks": [{**arrow, "text": "🔎" * 33}]},
        ):
            with self.subTest(state=invalid):
                response = self.attach(
                    {**fields, "presentation": json.dumps({**state, **invalid})}
                )
                self.assertEqual(response.status_code, 400, response.data)
        put.assert_not_called()
