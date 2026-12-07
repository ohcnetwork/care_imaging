"""Real concurrent API/idempotency checks with PostgreSQL and Orthanc."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from io import BytesIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
import uuid

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import close_old_connections
from django.test import TransactionTestCase, override_settings
from model_bakery import baker
from pydicom import dcmread
from rest_framework.test import APIClient

from care.emr.models.activity_definition import ActivityDefinition
from care.emr.resources.activity_definition.spec import (
    ActivityDefinitionCategoryOptions,
    ActivityDefinitionKindOptions,
)
from care.utils.tests.base import CareAPITestBase
from care_imaging.models import ImagingOrder, IngestSession, SOPReceipt


ROOT = Path(__file__).resolve().parents[2]
PROFILE_NAME = os.environ.get("CARE_IMAGING_TEST_ARCHIVE_PROFILE", "enterprise")
if PROFILE_NAME not in {"enterprise", "seaweed"}:
    raise RuntimeError("Choose the task-local enterprise or seaweed archive fixture")
PROFILE = ROOT / "artifacts" / PROFILE_NAME


class IngestionIdempotencyTests(TransactionTestCase):
    def setUp(self):
        super().setUp()
        self.spool = TemporaryDirectory(prefix="care-imaging-key-security-")
        archive = json.loads((PROFILE / "secrets.json").read_text())["archives"]["a"]
        activity_id = uuid.uuid4()
        self.profile = override_settings(
            CARE_IMAGING_LEGACY_WORKFLOW_ENABLED=True,
            CARE_IMAGING_TENANT_ID="security-idempotency",
            CARE_IMAGING_ARCHIVE_ID="security-key-archive",
            CARE_IMAGING_ARCHIVE_URL=archive["url"],
            CARE_IMAGING_ARCHIVE_USERNAME=archive["username"],
            CARE_IMAGING_ARCHIVE_PASSWORD=archive["password"],
            CARE_IMAGING_ARCHIVE_ALLOWLIST=[archive["url"]],
            CARE_IMAGING_PATIENT_ID_ISSUER="SYNTHETIC-IDEMPOTENCY",
            CARE_IMAGING_QUARANTINE_ROOT=self.spool.name,
            CARE_IMAGING_PROTOCOLS={
                "tenant_id": "security-idempotency",
                "protocols": {str(activity_id): {"modality": "CT"}},
            },
        )
        self.profile.enable()
        self.addCleanup(self.spool.cleanup)
        self.addCleanup(self.profile.disable)
        self.user = CareAPITestBase.create_super_user(self)
        self.patient = CareAPITestBase.create_patient(self)
        self.facility = CareAPITestBase.create_facility(self, user=self.user)
        self.activity = baker.make(
            ActivityDefinition,
            external_id=activity_id,
            facility=self.facility,
            status="active",
            slug=ActivityDefinition.calculate_slug_from_facility(
                self.facility.external_id, "synthetic-ct-" + uuid.uuid4().hex
            ),
            classification=ActivityDefinitionCategoryOptions.imaging.value,
            kind=ActivityDefinitionKindOptions.service_request.value,
            title="Generated CT protocol fixture",
        )
        self.encounter = CareAPITestBase.create_encounter(
            self,
            patient=self.patient,
            facility=self.facility,
            organization=self.facility.default_internal_organization,
        )
        sr = CareAPITestBase.create_service_request(
            self,
            patient=self.patient,
            facility=self.facility,
            encounter=self.encounter,
            status="active",
            intent="order",
            category="imaging",
            priority="routine",
            title="Generated idempotency security order",
            activity_definition=self.activity,
            created_by=self.user,
        )
        self.order = ImagingOrder.objects.get(service_request=sr)
        dataset = deepcopy(dcmread(PROFILE / "synthetic-a/ct-000.dcm"))
        dataset.StudyInstanceUID = "2.25." + str(uuid.uuid4().int)
        dataset.SeriesInstanceUID = "2.25." + str(uuid.uuid4().int)
        dataset.SOPInstanceUID = "2.25." + str(uuid.uuid4().int)
        dataset.file_meta.MediaStorageSOPInstanceUID = dataset.SOPInstanceUID
        dataset.PatientID, dataset.IssuerOfPatientID = (
            str(self.patient.external_id),
            "SYNTHETIC-IDEMPOTENCY",
        )
        dataset.AccessionNumber = self.order.accession
        output = BytesIO()
        dataset.save_as(output, enforce_file_format=True)
        self.payload = output.getvalue()

    def upload(self, *, facility=None, ordered=True, key="concurrent-same-key"):
        client = APIClient()
        client.force_authenticate(user=self.user)
        body = {
            "file": SimpleUploadedFile(
                "synthetic.dcm", self.payload, content_type="application/dicom"
            )
        }
        if ordered:
            body["order_id"] = str(self.order.external_id)
        else:
            body["facility_id"] = str((facility or self.facility).external_id)
        return client.post(
            "/api/care_imaging/ingestions/",
            body,
            format="multipart",
            HTTP_IDEMPOTENCY_KEY=key,
        )

    def test_five_concurrent_identical_requests_reserve_one_operation(self):
        start = Barrier(5)

        def submit():
            close_old_connections()
            try:
                start.wait(timeout=10)
                response = self.upload()
                self.assertEqual(response.status_code, 201, response.data)
                return response.data["id"]
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=5) as pool:
            results = [
                future.result(timeout=60)
                for future in [pool.submit(submit) for _ in range(5)]
            ]
        self.assertEqual(len(set(results)), 1)
        self.assertEqual(IngestSession.objects.count(), 1)
        self.assertEqual(SOPReceipt.objects.count(), 1)
        self.assertEqual(IngestSession.objects.get().state, "archived")

    def test_unordered_same_key_different_facility_returns_conflict_without_original(
        self,
    ):
        first = self.upload(ordered=False, key="facility-bound-key")
        self.assertEqual(first.status_code, 201, first.data)
        other = CareAPITestBase.create_facility(self, user=self.user)
        second = self.upload(facility=other, ordered=False, key="facility-bound-key")
        self.assertEqual(second.status_code, 409, second.data)
        self.assertNotIn(str(first.data["id"]), json.dumps(second.data))
        self.assertEqual(IngestSession.objects.count(), 1)
        self.assertEqual(IngestSession.objects.get().facility_id, self.facility.pk)

    def test_same_key_different_archive_binding_returns_conflict(self):
        first = self.upload(key="archive-bound-key")
        self.assertEqual(first.status_code, 201, first.data)
        with override_settings(CARE_IMAGING_ARCHIVE_ID="security-other-archive"):
            second = self.upload(key="archive-bound-key")
        self.assertEqual(second.status_code, 409, second.data)
        self.assertNotIn(str(first.data["id"]), json.dumps(second.data))
        self.assertEqual(IngestSession.objects.count(), 1)
        self.assertEqual(SOPReceipt.objects.count(), 1)
