from datetime import timedelta
from django.db import transaction
from django.test import override_settings
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from care.utils.tests.base import CareAPITestBase
from care_imaging.domain import ensure_order, schedule, transition
from care_imaging.models import (
    ImagingOrder,
    ImagingStudy,
    OrderStudyLink,
    OutboxEvent,
    ProcedureStep,
)
from care_imaging.outbox import process_pending
from model_bakery import baker
from care.emr.models import ActivityDefinition


@override_settings(
    CARE_IMAGING_LEGACY_WORKFLOW_ENABLED=True,
    CARE_IMAGING_TENANT_ID="workflow-a",
    CARE_IMAGING_ARCHIVE_ID="workflow-archive",
    CARE_IMAGING_ARCHIVE_URL="http://127.0.0.1:9",
    CARE_IMAGING_ARCHIVE_USERNAME="workflow-fixture",
    CARE_IMAGING_ARCHIVE_PASSWORD="synthetic-fixture-only",
    CARE_IMAGING_ARCHIVE_ALLOWLIST=["http://127.0.0.1:9"],
)
class WorkflowTests(CareAPITestBase):
    def setUp(self):
        super().setUp()
        self.user = self.create_super_user()
        self.facility = self.create_facility(user=self.user)
        self.activity = baker.make(
            ActivityDefinition, facility=self.facility, classification="imaging"
        )
        self.protocol_settings = override_settings(
            CARE_IMAGING_PROTOCOLS={
                "tenant_id": "workflow-a",
                "protocols": {str(self.activity.external_id): {"modality": "CT"}},
            }
        )
        self.protocol_settings.enable()
        self.addCleanup(self.protocol_settings.disable)
        self.patient = self.create_patient()
        self.encounter = self.create_encounter(
            patient=self.patient,
            facility=self.facility,
            organization=self.facility.default_internal_organization,
        )
        self.sr = self.make_service_request()
        self.order = ImagingOrder.objects.get(service_request=self.sr)
        self.client.force_authenticate(user=self.user)

    def make_service_request(self, **extra):
        defaults = {
            "status": "active",
            "intent": "order",
            "category": "imaging",
            "title": "Generated CT order",
            "priority": "routine",
            "activity_definition": self.activity,
            "created_by": self.user,
        }
        defaults.update(extra)
        return self.create_service_request(
            patient=self.patient,
            facility=self.facility,
            encounter=self.encounter,
            **defaults,
        )

    def available_study(self):
        study = ImagingStudy.objects.create(
            patient=self.patient,
            facility=self.facility,
            archive_id="workflow-archive",
            study_uid="2.25.1592837465",
            availability="available",
            created_by=self.user,
        )
        OrderStudyLink.objects.create(
            order=self.order,
            study=study,
            method="manual_review",
            reason="Synthetic test fixture",
            created_by=self.user,
        )
        return study

    def test_active_order_registration_is_idempotent_and_accession_dicom_length(self):
        for _ in range(3):
            result = ensure_order(self.sr, self.user)
            self.assertEqual(result.pk, self.order.pk)
        self.assertEqual(
            ImagingOrder.objects.filter(service_request=self.sr).count(), 1
        )
        self.assertEqual(ProcedureStep.objects.filter(order=self.order).count(), 1)
        self.assertLessEqual(len(self.order.accession), 16)
        self.assertTrue(self.order.accession.isascii())

    def test_draft_and_proposal_orders_do_not_create_fulfillments(self):
        draft = self.make_service_request(status="draft")
        proposal = self.make_service_request(intent="proposal")
        self.assertFalse(
            ImagingOrder.objects.filter(service_request__in=[draft, proposal]).exists()
        )
        with self.assertRaises(ValidationError):
            ensure_order(draft, self.user)

    def test_rollback_does_not_leave_order_or_outbox(self):
        before_orders, before_events = (
            ImagingOrder.objects.count(),
            OutboxEvent.objects.count(),
        )
        with self.assertRaises(RuntimeError):
            with transaction.atomic():
                self.make_service_request(title="Rolled back order")
                raise RuntimeError("Deliberate transaction rollback")
        self.assertEqual(ImagingOrder.objects.count(), before_orders)
        self.assertEqual(OutboxEvent.objects.count(), before_events)

    def test_clinical_cancellation_propagates_without_core_status_mutation(self):
        self.sr.status = "revoked"
        self.sr.save(update_fields=["status"])
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, "cancelled")
        self.assertEqual(self.order.steps.first().status, "cancelled")
        self.assertEqual(self.sr.status, "revoked")

    def test_reactivation_does_not_resume_acquisition_automatically(self):
        self.sr.status = "on_hold"
        self.sr.save()
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, "on_hold")
        self.sr.status = "active"
        self.sr.save()
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, "on_hold")

    def test_unavailable_study_cannot_advance_acquisition(self):
        self.order = transition(self.order, self.user, "arrived", "Patient arrived")
        self.order = transition(
            self.order, self.user, "acquiring", "Acquisition started"
        )
        with self.assertRaises(ValidationError):
            transition(self.order, self.user, "acquired", "No evidence")
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, "acquiring")

    def test_quality_and_availability_are_separate_gates(self):
        self.available_study()
        for status in ("arrived", "acquiring", "acquired", "qc"):
            self.order = transition(
                self.order, self.user, status, "Synthetic transition"
            )
        with self.assertRaises(ValidationError):
            transition(
                self.order, self.user, "reporting", "Images alone are insufficient"
            )
        response = self.client.post(
            f"/api/care_imaging/orders/{self.order.external_id}/qc/",
            {
                "approved": True,
                "reason": "Synthetic quality review",
                "revision": self.order.revision,
            },
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.order.refresh_from_db()
        self.order = transition(self.order, self.user, "reporting", "QC reviewed")
        self.assertEqual(self.order.status, "reporting")
        with self.assertRaises(ValidationError):
            transition(self.order, self.user, "verified", "No final report")

    def test_revision_conflict_does_not_change_state(self):
        with self.assertRaises(Exception) as raised:
            transition(self.order, self.user, "arrived", "Stale update", revision=0)
        self.assertEqual(raised.exception.status_code, 409)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, "requested")

    def test_scheduling_conflicts_use_same_facility_station(self):
        other = ImagingOrder.objects.get(
            service_request=self.make_service_request(title="Other CT")
        )
        start = timezone.now() + timedelta(hours=1)
        schedule(self.order, self.user, start, station="CT-1")
        with self.assertRaises(Exception) as raised:
            schedule(other, self.user, start + timedelta(minutes=10), station="CT-1")
        self.assertEqual(raised.exception.status_code, 409)
        # Another station is independent.
        result = schedule(other, self.user, start, station="CT-2")
        self.assertEqual(result.status, "scheduled")

    def test_outbox_retry_bound_to_worker_deployment(self):
        before = OutboxEvent.objects.filter(processed_at__isnull=True).count()
        self.assertGreater(before, 0)
        with self.assertRaises(PermissionDenied):
            process_pending("workflow-b", "workflow-archive")
        with self.assertRaises(PermissionDenied):
            process_pending("workflow-a", "foreign-archive")
        self.assertEqual(
            OutboxEvent.objects.filter(processed_at__isnull=True).count(), before
        )
        self.assertGreater(process_pending("workflow-a", "workflow-archive"), 0)
        self.assertEqual(process_pending("workflow-a", "workflow-archive"), 0)

    def test_stat_priority_precedes_routine_in_real_api(self):
        stat = ImagingOrder.objects.get(
            service_request=self.make_service_request(priority="stat")
        )
        response = self.client.get("/api/care_imaging/orders/")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["results"][0]["id"], str(stat.external_id))

    def test_live_clinical_priority_controls_sort_filter_and_stale_cache(self):
        other = ImagingOrder.objects.get(
            service_request=self.make_service_request(priority="urgent")
        )
        # Bulk clinical updates bypass signals; the API still uses core authority.
        type(self.sr).objects.filter(pk=self.sr.pk).update(priority="stat")
        response = self.client.get("/api/care_imaging/orders/")
        self.assertEqual(response.data["results"][0]["id"], str(self.order.external_id))
        self.assertEqual(response.data["results"][0]["priority"], "stat")
        filtered = self.client.get("/api/care_imaging/orders/", {"priority": "stat"})
        self.assertEqual(
            [row["id"] for row in filtered.data["results"]],
            [str(self.order.external_id)],
        )
        self.assertNotEqual(other.pk, self.order.pk)
        self.sr.refresh_from_db()
        ensure_order(self.sr, self.user)
        self.order.refresh_from_db()
        self.assertEqual(self.order.priority, "stat")

    def test_unknown_protocol_is_explicit_and_cannot_schedule_or_import(self):
        sr = self.make_service_request(
            activity_definition=None, title="CT-looking title is not a protocol"
        )
        order = ImagingOrder.objects.get(service_request=sr)
        detail = self.client.get(f"/api/care_imaging/orders/{order.external_id}/")
        self.assertEqual(detail.data["modality"], "")
        self.assertFalse(detail.data["protocol_configured"])
        self.assertFalse(detail.data["permissions"]["can_import_imaging"])
        with self.assertRaises(ValidationError):
            schedule(order, self.user, timezone.now(), station="CT-1")
        from care_imaging.ingestion import ingest_file

        with self.assertRaises(ValidationError):
            ingest_file(self.user, None, self.facility, order)

    def test_protocol_file_binding_permissions_and_malformed_values_fail_closed(self):
        import json
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from care_imaging.protocols import configured_modality
        from care_imaging.tenancy import ConfigurationUnavailable

        with TemporaryDirectory() as directory:
            path = Path(directory) / "protocols.json"
            with override_settings(
                CARE_IMAGING_PROTOCOLS=None, CARE_IMAGING_PROTOCOLS_FILE=str(path)
            ):
                self.assertEqual(configured_modality(self.sr), "")
                for value in [
                    "{",
                    json.dumps({"tenant_id": "wrong", "protocols": {}}),
                    json.dumps(
                        {
                            "tenant_id": "workflow-a",
                            "protocols": {
                                str(self.activity.external_id): {"modality": "US"}
                            },
                        }
                    ),
                ]:
                    path.write_text(value)
                    path.chmod(0o600)
                    with self.assertRaises(ConfigurationUnavailable):
                        configured_modality(self.sr)
                path.write_text(
                    json.dumps(
                        {
                            "tenant_id": "workflow-a",
                            "protocols": {
                                str(self.activity.external_id): {"modality": "CT"}
                            },
                        }
                    )
                )
                path.chmod(0o644)
                with self.assertRaises(ConfigurationUnavailable):
                    configured_modality(self.sr)
                path.chmod(0o600)
                self.assertEqual(configured_modality(self.sr), "CT")

    def test_protocol_catalogue_maps_each_supported_activity_exactly(self):
        from care_imaging.protocols import configured_modality

        for modality in ("CT", "MR", "CR", "DX"):
            catalogue = {
                "tenant_id": "workflow-a",
                "protocols": {str(self.activity.external_id): {"modality": modality}},
            }
            with (
                self.subTest(modality=modality),
                override_settings(CARE_IMAGING_PROTOCOLS=catalogue),
            ):
                self.assertEqual(configured_modality(self.sr), modality)

    def test_service_request_filter_selects_exact_order(self):
        response = self.client.get(
            "/api/care_imaging/orders/", {"service_request": str(self.sr.external_id)}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["count"], 1)
        self.assertEqual(response.data["results"][0]["id"], str(self.order.external_id))

    def test_relationship_cannot_cross_tenant_even_in_internal_orm(self):
        from django.core.exceptions import ValidationError as DjangoValidationError

        with override_settings(CARE_IMAGING_TENANT_ID="workflow-b"):
            foreign = ImagingStudy.objects.create(
                patient=self.patient,
                facility=self.facility,
                archive_id="other",
                study_uid="2.25.12345678901",
                availability="receiving",
            )
        with self.assertRaises(DjangoValidationError):
            OrderStudyLink.objects.create(
                order=self.order,
                study=foreign,
                method="manual_review",
                reason="Wrong tenant relation",
            )

    def test_study_patient_binding_cannot_change_after_reconciliation(self):
        from django.core.exceptions import ValidationError as DjangoValidationError

        study = self.available_study()
        study.patient = self.create_patient()
        with self.assertRaises(DjangoValidationError):
            study.save()

    def test_final_report_requires_explicit_source_links(self):
        from care.emr.models.diagnostic_report import DiagnosticReport
        from django.core.exceptions import ValidationError as DjangoValidationError

        self.available_study()
        self.order.status, self.order.qc_approved_at = "reporting", timezone.now()
        self.order.save()
        report = DiagnosticReport.objects.create(
            patient=self.patient,
            facility=self.facility,
            encounter=self.encounter,
            service_request=self.sr,
            status="preliminary",
            conclusion="Synthetic conclusion",
            created_by=self.user,
        )
        report.status = "final"
        with self.assertRaises(DjangoValidationError):
            report.save()

    def test_final_report_freezes_source_snapshot_for_each_version(self):
        from care.emr.models.diagnostic_report import DiagnosticReport
        from care_imaging.models import ReportStudyLink
        from django.core.exceptions import ValidationError as DjangoValidationError

        study = self.available_study()
        self.order.status, self.order.qc_approved_at = "reporting", timezone.now()
        self.order.save()
        report = DiagnosticReport.objects.create(
            patient=self.patient,
            facility=self.facility,
            encounter=self.encounter,
            service_request=self.sr,
            status="preliminary",
            conclusion="Synthetic conclusion",
            created_by=self.user,
        )
        link = ReportStudyLink.objects.create(
            report=report, study=study, created_by=self.user
        )
        report.status, report.updated_by = "final", self.user
        report.save()
        link.refresh_from_db()
        self.assertEqual(link.meta["source_snapshot"]["study_uid"], study.study_uid)
        self.assertIn("captured_at", link.meta["source_snapshot"])
        link.meta = {"source_snapshot": {"study_uid": "2.25.999"}}
        with self.assertRaises(DjangoValidationError):
            link.save()

    def technician(self):
        from django.core.management import call_command
        from care.security.models import RoleModel

        call_command("sync_permissions_roles", verbosity=0)
        staff = self.create_user()
        self.attach_role_facility_organization_user(
            facility_organization=self.facility.default_internal_organization,
            user=staff,
            role=RoleModel.objects.get(name="Staff"),
        )
        return staff

    def test_actual_staff_can_fulfill_without_clinical_order_write_authority(self):
        from care.security.authorization.base import AuthorizationController

        staff = self.technician()
        self.assertTrue(
            AuthorizationController.call("can_read_service_request", staff, self.sr)
        )
        self.assertFalse(
            AuthorizationController.call("can_write_service_request", staff, self.sr)
        )
        self.client.force_authenticate(user=staff)
        response = self.client.post(
            f"/api/care_imaging/orders/{self.order.external_id}/transition/",
            {
                "status": "arrived",
                "reason": "Technician recorded arrival",
                "revision": self.order.revision,
            },
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, "arrived")
        self.sr.refresh_from_db()
        self.assertEqual(self.sr.status, "active")
        config = self.client.get("/api/care_imaging/config/")
        self.assertEqual(config.data["workflow_mode"], "legacy")
        self.assertTrue(config.data["capabilities"]["scheduling"])
        self.assertTrue(config.data["permissions"]["can_manage_imaging_workflow"])

    def test_technician_cannot_claim_clinical_report_verification(self):
        from care.emr.models.diagnostic_report import DiagnosticReport
        from care_imaging.models import ReportStudyLink

        staff = self.technician()
        study = self.available_study()
        self.order.status, self.order.qc_approved_at = "reporting", timezone.now()
        self.order.save()
        report = DiagnosticReport.objects.create(
            patient=self.patient,
            facility=self.facility,
            encounter=self.encounter,
            service_request=self.sr,
            status="preliminary",
            conclusion="Synthetic conclusion",
            created_by=self.user,
        )
        ReportStudyLink.objects.create(report=report, study=study)
        report.status, report.updated_by = "final", self.user
        report.save()
        self.client.force_authenticate(user=staff)
        response = self.client.post(
            f"/api/care_imaging/orders/{self.order.external_id}/transition/",
            {
                "status": "verified",
                "reason": "Technician must not sign off clinical interpretation",
                "revision": self.order.revision,
            },
            format="json",
        )
        self.assertEqual(response.status_code, 403, response.data)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, "reporting")
        detail = self.client.get(f"/api/care_imaging/orders/{self.order.external_id}/")
        self.assertNotIn("verified", detail.data["allowed_transitions"])
