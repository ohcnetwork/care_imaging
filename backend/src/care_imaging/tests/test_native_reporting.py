from copy import deepcopy
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.test import override_settings
from django.utils import timezone
from model_bakery import baker

from care.emr.models import DiagnosticReport, Procedure
from care.utils.tests.base import CareAPITestBase
from care_imaging.models import (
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

    def study(self, number=1, *, complete=True, procedure=None):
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
                checksum="a" * 64,
                byte_count=100,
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
        from care.emr.registries.diagnostic_report import (
            DiagnosticReportValidationRegistry,
        )
        from care_imaging.reporting import validate_imaging_final

        first = self.study()
        report = self.report()

        def validate_then_source_arrives(proposed, *, actor):
            validate_imaging_final(proposed, actor=actor)
            self.study(number=2)

        with patch.object(
            DiagnosticReportValidationRegistry,
            "validate",
            side_effect=validate_then_source_arrives,
        ):
            report.status = "final"
            report.save()
        links = ReportStudyLink.objects.filter(report=report)
        self.assertEqual(links.count(), 1)
        self.assertEqual(links.get().study_id, first.pk)
        self.assertIn("source_snapshot", links.get().meta)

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

    def test_native_amendment_inherits_sources_without_mutating_original(self):
        study = self.study()
        report = self.report(status="final")
        before = deepcopy(ReportStudyLink.objects.get(report=report, study=study).meta)
        response = self.client.post(
            f"/api/v1/patient/{self.patient.external_id}/diagnostic_report/{report.external_id}/amend/",
            {"reason": "Synthetic versioned correction", "kind": "corrected"},
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.data)
        successor = DiagnosticReport.objects.get(external_id=response.data["id"])
        successor_link = ReportStudyLink.objects.get(report=successor, study=study)
        self.assertNotIn("source_snapshot", successor_link.meta)
        self.assertEqual(
            ReportStudyLink.objects.get(report=report, study=study).meta, before
        )
        successor.status = "final"
        successor.save()
        successor_link.refresh_from_db()
        self.assertIn("source_snapshot", successor_link.meta)

    def test_core_report_api_cannot_finalize_imaging_without_sources(self):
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

    def test_unlinked_core_report_finalization_remains_core_behavior(self):
        self.request.category = "laboratory"
        self.request.activity_definition = None
        self.request.save()
        report = self.report(status="final")
        self.assertEqual(report.status, "final")
        self.assertFalse(ReportStudyLink.objects.filter(report=report).exists())
