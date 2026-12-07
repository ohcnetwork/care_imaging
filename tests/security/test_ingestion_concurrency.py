"""Real PostgreSQL/core API/Orthanc cancellation interleaving, no ORM mocks."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from io import BytesIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import uuid

from django.db import close_old_connections, connection
from django.test import TransactionTestCase, override_settings
from django.urls import reverse
from model_bakery import baker
from pydicom import dcmread
from rest_framework.exceptions import ValidationError
from rest_framework.test import APIClient

from care.emr.models.activity_definition import ActivityDefinition
from care.emr.resources.activity_definition.spec import (
    ActivityDefinitionCategoryOptions,
    ActivityDefinitionKindOptions,
)
from care.utils.tests.base import CareAPITestBase
from care_imaging.archive import Orthanc
from care_imaging.ingestion import ingest_file
from care_imaging.models import ImagingOrder, ImagingStudy, SOPReceipt
from care_imaging.tenancy import archive_config


ROOT = Path(__file__).resolve().parents[2]
PROFILE_NAME = os.environ.get("CARE_IMAGING_TEST_ARCHIVE_PROFILE", "enterprise")
if PROFILE_NAME not in {"enterprise", "seaweed"}:
    raise RuntimeError("Choose the task-local enterprise or seaweed archive fixture")
PROFILE = ROOT / "artifacts" / PROFILE_NAME


class IngestionCancellationRaceTests(TransactionTestCase):
    def test_cancel_committed_during_upload_prevents_subsequent_archive_store(self):
        archive = json.loads((PROFILE / "secrets.json").read_text())["archives"]["a"]
        activity_id = uuid.uuid4()
        with TemporaryDirectory(prefix="care-imaging-cancel-race-") as spool:
            with override_settings(
                CARE_IMAGING_LEGACY_WORKFLOW_ENABLED=True,
                CARE_IMAGING_TENANT_ID="security-cancel-race",
                CARE_IMAGING_ARCHIVE_ID="security-cancel-archive",
                CARE_IMAGING_ARCHIVE_URL=archive["url"],
                CARE_IMAGING_ARCHIVE_USERNAME=archive["username"],
                CARE_IMAGING_ARCHIVE_PASSWORD=archive["password"],
                CARE_IMAGING_ARCHIVE_ALLOWLIST=[archive["url"]],
                CARE_IMAGING_PATIENT_ID_ISSUER="SYNTHETIC-RACE-UUID",
                CARE_IMAGING_QUARANTINE_ROOT=spool,
                CARE_IMAGING_PROTOCOLS={
                    "tenant_id": "security-cancel-race",
                    "protocols": {str(activity_id): {"modality": "CT"}},
                },
            ):
                # Reuse actual CARE test factories, with TransactionTestCase so
                # committed fixture rows are visible to both DB connections.
                user = CareAPITestBase.create_super_user(self)
                patient = CareAPITestBase.create_patient(self)
                facility = CareAPITestBase.create_facility(self, user=user)
                activity = baker.make(
                    ActivityDefinition,
                    external_id=activity_id,
                    facility=facility,
                    status="active",
                    slug=ActivityDefinition.calculate_slug_from_facility(
                        facility.external_id, "synthetic-ct-" + uuid.uuid4().hex
                    ),
                    classification=ActivityDefinitionCategoryOptions.imaging.value,
                    kind=ActivityDefinitionKindOptions.service_request.value,
                    title="Generated CT protocol fixture",
                )
                encounter = CareAPITestBase.create_encounter(
                    self,
                    patient=patient,
                    facility=facility,
                    organization=facility.default_internal_organization,
                )
                sr = CareAPITestBase.create_service_request(
                    self,
                    patient=patient,
                    facility=facility,
                    encounter=encounter,
                    status="active",
                    intent="order",
                    priority="routine",
                    category="imaging",
                    title="Synthetic cancellation race",
                    activity_definition=activity,
                    created_by=user,
                )
                order = ImagingOrder.objects.get(service_request=sr)
                dataset = deepcopy(dcmread(PROFILE / "synthetic-a/ct-000.dcm"))
                dataset.StudyInstanceUID = "2.25." + str(uuid.uuid4().int)
                dataset.SeriesInstanceUID = "2.25." + str(uuid.uuid4().int)
                dataset.SOPInstanceUID = "2.25." + str(uuid.uuid4().int)
                dataset.file_meta.MediaStorageSOPInstanceUID = dataset.SOPInstanceUID
                dataset.PatientID = str(patient.external_id)
                dataset.IssuerOfPatientID = "SYNTHETIC-RACE-UUID"
                dataset.AccessionNumber = order.accession
                output = BytesIO()
                dataset.save_as(output, enforce_file_format=True)
                payload = output.getvalue()
                streaming, continue_stream = Event(), Event()

                class ControlledUpload:
                    def chunks(self, chunk_size):
                        streaming.set()
                        if not continue_stream.wait(timeout=15):
                            raise AssertionError(
                                "Cancellation did not release the controlled upload"
                            )
                        for offset in range(0, len(payload), chunk_size):
                            yield payload[offset : offset + chunk_size]

                def upload():
                    close_old_connections()
                    try:
                        current = ImagingOrder.objects.select_related(
                            "service_request", "facility"
                        ).get(pk=order.pk)
                        try:
                            result = ingest_file(
                                user, ControlledUpload(), current.facility, current
                            )
                        except ValidationError:
                            return "rejected"
                        return result.state
                    finally:
                        close_old_connections()

                client = APIClient()
                client.force_authenticate(user=user)
                cancel = reverse(
                    "service_request-cancel",
                    kwargs={
                        "facility_external_id": facility.external_id,
                        "external_id": sr.external_id,
                    },
                )
                with ThreadPoolExecutor(max_workers=1) as pool:
                    pending = pool.submit(upload)
                    self.assertTrue(streaming.wait(timeout=10))
                    try:
                        with connection.cursor() as cursor:
                            cursor.execute("SET statement_timeout = 5000")
                        response = client.post(
                            cancel, {"status": "revoked"}, format="json"
                        )
                        self.assertEqual(response.status_code, 204, response.data)
                    finally:
                        continue_stream.set()
                        with connection.cursor() as cursor:
                            cursor.execute("SET statement_timeout = 0")
                    outcome = pending.result(timeout=30)
                self.assertIn(outcome, {"rejected", "cancelled", "quarantined"})
                self.assertFalse(SOPReceipt.objects.exists())
                self.assertFalse(ImagingStudy.objects.exists())
                sr.refresh_from_db()
                self.assertEqual(sr.status, "revoked")
                self.assertIsNone(
                    Orthanc(archive_config()).find_instance(
                        str(dataset.StudyInstanceUID),
                        str(dataset.SeriesInstanceUID),
                        str(dataset.SOPInstanceUID),
                    )
                )
