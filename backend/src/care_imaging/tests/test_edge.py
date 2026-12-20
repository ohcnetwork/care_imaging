from datetime import timedelta

from care.emr.models.device import Device
from care.utils.tests.base import CareAPITestBase
from django.test import override_settings
from django.utils import timezone
from model_bakery import baker

from care_imaging.domain import ensure_order
from care_imaging.edge_models import EdgeCredential, EdgeMppsEvent
from care_imaging.models import ProcedureStep

BASE = "/api/care_imaging/"


@override_settings(
    CARE_IMAGING_LEGACY_WORKFLOW_ENABLED=True,
    CARE_IMAGING_TENANT_ID="edge-test-a",
    CARE_IMAGING_ARCHIVE_ID="test-archive",
    CARE_IMAGING_ARCHIVE_URL="https://archive.invalid",
    CARE_IMAGING_ARCHIVE_ALLOWLIST="https://archive.invalid",
    CARE_IMAGING_ARCHIVE_USERNAME="test-only",
    CARE_IMAGING_ARCHIVE_PASSWORD="test-only",
    CARE_IMAGING_PATIENT_ID_ISSUER="CARE-TEST-PATIENT",
)
class EdgeAuthorizationTests(CareAPITestBase):
    def setUp(self):
        from care.emr.models import ActivityDefinition

        self.admin = self.create_user(is_active=True)
        self.facility = self.create_facility(user=self.admin)
        self.activity = baker.make(
            ActivityDefinition, facility=self.facility, classification="imaging"
        )
        protocol_settings = override_settings(
            CARE_IMAGING_PROTOCOLS={
                "tenant_id": "edge-test-a",
                "protocols": {str(self.activity.external_id): {"modality": "CT"}},
            }
        )
        protocol_settings.enable()
        self.addCleanup(protocol_settings.disable)
        role = self.create_role_with_permissions(
            ["can_import_imaging", "can_administer_imaging"]
        )
        self.attach_role_facility_organization_user(
            self.facility.default_internal_organization, self.admin, role
        )
        self.device = baker.make(
            Device,
            facility=self.facility,
            status="active",
            availability_status="available",
        )
        self.client.force_authenticate(self.admin)
        result = self.client.post(
            BASE + f"devices/{self.device.external_id}/edge-credentials/",
            {
                "station_aet": "EDGE_CT",
                "timezone": "UTC",
                "allowed_cidrs": ["127.0.0.1/32"],
            },
            format="json",
        )
        self.assertEqual(result.status_code, 201, result.data)
        self.token = result.data["token"]
        self.credential = EdgeCredential.objects.get(external_id=result.data["id"])
        self.client.force_authenticate(None)
        self.client.credentials(HTTP_AUTHORIZATION="ImagingDevice " + self.token)

    def order_step(self, *, status="active", station="EDGE_CT", facility=None):
        facility = facility or self.facility
        patient = self.create_patient()
        sr = self.create_service_request(
            patient=patient,
            facility=facility,
            encounter=None,
            status="active",
            intent="order",
            category="imaging",
            do_not_perform=False,
            title="Synthetic edge procedure",
            priority="routine",
            activity_definition=self.activity,
        )
        order = ensure_order(sr, self.admin)
        step = ProcedureStep.objects.get(order=order)
        step.station = station
        step.scheduled_at = timezone.now() + timedelta(minutes=10)
        step.save()
        if status != "active":
            sr.status = status
            sr.save()
        return order, step

    def test_secret_is_hashed_and_wrong_tenant_token_is_denied(self):
        self.assertNotIn(self.token, self.credential.token_hash)
        self.assertEqual(len(self.credential.token_hash), 64)
        self.assertEqual(self.client.get(BASE + "edge/worklist/").status_code, 200)
        with override_settings(CARE_IMAGING_TENANT_ID="edge-test-b"):
            self.assertEqual(self.client.get(BASE + "edge/worklist/").status_code, 401)

    def test_worklist_omits_unconfigured_protocol_and_uses_live_core_priority(self):
        order, step = self.order_step()
        type(order.service_request).objects.filter(pk=order.service_request_id).update(
            priority="stat"
        )
        response = self.client.get(BASE + "edge/worklist/")
        self.assertEqual(response.data["results"][0]["priority"], "stat")
        self.assertEqual(
            response.data["results"][0]["tags"]["RequestedProcedurePriority"], "HIGH"
        )
        with override_settings(
            CARE_IMAGING_PROTOCOLS={"tenant_id": "edge-test-a", "protocols": {}}
        ):
            self.assertEqual(
                self.client.get(BASE + "edge/worklist/").data["results"], []
            )

    def test_expiry_revocation_and_network_checks_fail_closed(self):
        self.assertEqual(
            self.client.get(
                BASE + "edge/worklist/", REMOTE_ADDR="192.0.2.2"
            ).status_code,
            401,
        )
        self.credential.expires_at = timezone.now() - timedelta(seconds=1)
        self.credential.save()
        self.assertEqual(self.client.get(BASE + "edge/worklist/").status_code, 401)
        self.credential.expires_at = timezone.now() + timedelta(hours=1)
        self.credential.revoked_at = timezone.now()
        self.credential.save()
        self.assertEqual(self.client.get(BASE + "edge/worklist/").status_code, 401)

    def test_worklist_excludes_draft_other_station_and_other_facility(self):
        order, step = self.order_step()
        self.order_step(status="draft")
        self.order_step(station="OTHER_CT")
        other = self.create_facility(user=self.admin)
        self.order_step(facility=other)
        result = self.client.get(BASE + "edge/worklist/")
        self.assertEqual(result.status_code, 200, result.data)
        self.assertEqual(
            [row["id"] for row in result.data["results"]], [str(step.external_id)]
        )
        row = result.data["results"][0]
        self.assertEqual(row["tags"]["AccessionNumber"], order.accession)
        self.assertEqual(row["tags"]["IssuerOfPatientID"], "CARE-TEST-PATIENT")
        self.assertEqual(
            row["tags"]["IssuerOfAccessionNumberSequence"][0]["LocalNamespaceEntityID"],
            order.issuer,
        )
        self.assertEqual(
            row["tags"]["ScheduledProcedureStepSequence"][0]["ScheduledStationAETitle"],
            "EDGE_CT",
        )
        self.assertEqual(row["tags"]["TimezoneOffsetFromUTC"], "+0000")

    def test_inactive_unavailable_and_deleted_device_is_denied(self):
        for name, value in [
            ("status", "inactive"),
            ("status", "entered_in_error"),
            ("availability_status", "lost"),
            ("availability_status", "damaged"),
            ("availability_status", "destroyed"),
            ("deleted", True),
        ]:
            setattr(self.device, name, value)
            self.device.save()
            self.assertEqual(self.client.get(BASE + "edge/worklist/").status_code, 401)
            setattr(
                self.device,
                name,
                "active"
                if name == "status"
                else (False if name == "deleted" else "available"),
            )
            self.device.save()

    def test_client_routing_selector_is_denied(self):
        self.assertEqual(
            self.client.get(
                BASE + "edge/worklist/", HTTP_X_ARCHIVE_URL="http://untrusted"
            ).status_code,
            403,
        )

    def test_unprivileged_user_cannot_enrol_device(self):
        self.client.credentials()
        self.client.force_authenticate(self.create_user(is_active=True))
        result = self.client.post(
            BASE + f"devices/{self.device.external_id}/edge-credentials/",
            {"station_aet": "EDGE_CT", "allowed_cidrs": ["127.0.0.1/32"]},
            format="json",
        )
        self.assertEqual(result.status_code, 403)

    def test_mpps_is_ordered_idempotent_and_never_makes_study_available(self):
        order, step = self.order_step()
        payload = {
            "step_id": str(step.external_id),
            "mpps_uid": "2.25.123456789",
            "status": "COMPLETED",
        }
        self.assertEqual(
            self.client.post(BASE + "edge/mpps/", payload, format="json").status_code,
            400,
        )
        payload["status"] = "IN PROGRESS"
        self.assertEqual(
            self.client.post(BASE + "edge/mpps/", payload, format="json").status_code,
            200,
        )
        self.assertTrue(
            self.client.post(BASE + "edge/mpps/", payload, format="json").data[
                "duplicate"
            ]
        )
        payload["status"] = "COMPLETED"
        self.assertEqual(
            self.client.post(BASE + "edge/mpps/", payload, format="json").status_code,
            200,
        )
        payload["status"] = "IN PROGRESS"
        # An already-recorded earlier event is an idempotent replay, not a rollback.
        self.assertTrue(
            self.client.post(BASE + "edge/mpps/", payload, format="json").data[
                "duplicate"
            ]
        )
        self.assertEqual(EdgeMppsEvent.objects.count(), 2)
        order.refresh_from_db()
        self.assertEqual(order.status, "requested")
        self.assertEqual(order.study_links.count(), 0)

    def test_mpps_cannot_reference_another_station(self):
        _, step = self.order_step(station="OTHER_CT")
        result = self.client.post(
            BASE + "edge/mpps/",
            {
                "step_id": str(step.external_id),
                "mpps_uid": "2.25.123456789",
                "status": "IN PROGRESS",
            },
            format="json",
        )
        self.assertEqual(result.status_code, 404)
