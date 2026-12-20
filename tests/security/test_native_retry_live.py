"""Real connection refusal -> same-key native readmission -> Orthanc hash receipt.

Use only CARE_IMAGING_TEST_DB=test_care_imaging_native_retry. The Django API
client exercises real device authentication and PostgreSQL; archive traffic uses
real HTTP, first a closed loopback port, then the task's private Seaweed archive.
There are no network/ORM mocks and no changes to a running CARE deployment.
"""

from datetime import UTC, datetime
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
import uuid
import unittest

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test import TransactionTestCase, override_settings
from model_bakery import baker
from pydicom import dcmread
from rest_framework.test import APIClient

from care.emr.models import ActivityDefinition, Device, FacilityLocation
from care.utils.tests.base import CareAPITestBase
from care_imaging.archive import Orthanc
from care_imaging.models import (
    EdgeIngestion,
    ImagingOrder,
    ImagingUploadSpool,
    IngestSession,
    ProcedureStep,
    SOPReceipt,
    StudyClinicalLink,
)
from care_imaging.native import binding_for
from care_imaging.tenancy import archive_config


ROOT = Path(__file__).resolve().parents[2]
TEST_DB = "test_care_imaging_native_retry"


@unittest.skipUnless(
    os.environ.get("CARE_IMAGING_TEST_DB") == TEST_DB,
    "Opt-in real archive test requires its dedicated test_care_imaging_native_retry database",
)
@override_settings(
    CARE_IMAGING_TENANT_ID="native-retry-generated",
    CARE_IMAGING_LEGACY_WORKFLOW_ENABLED=False,
    CARE_IMAGING_PATIENT_ID_ISSUER="NATIVE-LIVE-RETRY",
    CARE_IMAGING_ARCHIVE_ID="native-retry-fixed-archive",
)
class NativeRetainedReadmissionLiveTests(TransactionTestCase):
    def test_closed_archive_then_same_key_reuses_failed_ingestion_and_original(self):
        self.assertEqual(os.environ.get("CARE_IMAGING_TEST_DB"), TEST_DB)
        self.assertEqual(connection.settings_dict["NAME"], TEST_DB)
        target = json.loads((ROOT / "artifacts/seaweed/secrets.json").read_text())[
            "archives"
        ]["a"]
        endpoint = urlsplit(target["url"])
        self.assertEqual(
            (endpoint.scheme, endpoint.hostname, endpoint.port),
            ("http", "127.0.0.1", 8048),
        )
        actor = CareAPITestBase.create_super_user(self)
        facility = CareAPITestBase.create_facility(self, user=actor)
        patient = CareAPITestBase.create_patient(self)
        encounter = CareAPITestBase.create_encounter(
            self,
            patient=patient,
            facility=facility,
            organization=facility.default_internal_organization,
        )
        location = baker.make(FacilityLocation, facility=facility, status="active")
        activity = baker.make(
            ActivityDefinition,
            facility=facility,
            classification="imaging",
            status="active",
        )
        source = CareAPITestBase.create_service_request(
            self,
            patient=patient,
            facility=facility,
            encounter=encounter,
            activity_definition=activity,
            status="active",
            intent="order",
            category="imaging",
            priority="routine",
            locations=[location.id],
            title="Generated retry acceptance",
            created_by=actor,
        )
        device = baker.make(
            Device, facility=facility, status="active", availability_status="available"
        )
        with TemporaryDirectory(prefix="native-live-retry-") as spool:
            with override_settings(
                CARE_IMAGING_QUARANTINE_ROOT=spool,
                CARE_IMAGING_PROTOCOLS={
                    "tenant_id": "native-retry-generated",
                    "protocols": {str(activity.external_id): {"modality": "CT"}},
                },
                CARE_IMAGING_ARCHIVE_USERNAME=target["username"],
                CARE_IMAGING_ARCHIVE_PASSWORD=target["password"],
            ):
                binding = binding_for(source)
                control = APIClient()
                control.force_authenticate(actor)
                enrolled = control.post(
                    f"/api/care_imaging/devices/{device.external_id}/edge-credentials/",
                    {
                        "station_aet": "CARE_SYNTH",
                        "timezone": "UTC",
                        "allowed_cidrs": ["127.0.0.1/32"],
                        "expires_in_hours": 1,
                        "location_ids": [str(location.external_id)],
                    },
                    format="json",
                )
                self.assertEqual(enrolled.status_code, 201, enrolled.data)
                client = APIClient()
                client.credentials(
                    HTTP_AUTHORIZATION="ImagingDevice " + enrolled.data["token"]
                )
                dataset = dcmread(ROOT / "artifacts/seaweed/synthetic-a/ct-000.dcm")
                dataset.PatientName = "NATIVE^RETRY^SYNTHETIC"
                dataset.PatientID = str(patient.external_id)
                dataset.IssuerOfPatientID = "NATIVE-LIVE-RETRY"
                dataset.AccessionNumber = binding.accession
                dataset.StudyInstanceUID = "2.25." + str(uuid.uuid4().int)
                dataset.SeriesInstanceUID = "2.25." + str(uuid.uuid4().int)
                dataset.SOPInstanceUID = "2.25." + str(uuid.uuid4().int)
                dataset.file_meta.MediaStorageSOPInstanceUID = dataset.SOPInstanceUID
                output = BytesIO()
                dataset.save_as(output, enforce_file_format=True)
                original = output.getvalue()
                checksum = hashlib.sha256(original).hexdigest()
                key = hashlib.sha256(
                    ("native-live-" + uuid.uuid4().hex).encode()
                ).hexdigest()

                def submit():
                    return client.post(
                        "/api/care_imaging/edge/ingestions/",
                        {
                            "service_request_id": str(source.external_id),
                            "file": SimpleUploadedFile(
                                "generated.dcm",
                                original,
                                content_type="application/dicom",
                            ),
                        },
                        format="multipart",
                        HTTP_IDEMPOTENCY_KEY=key,
                    )

                with override_settings(
                    CARE_IMAGING_ARCHIVE_URL="http://127.0.0.1:9",
                    CARE_IMAGING_ARCHIVE_ALLOWLIST=["http://127.0.0.1:9"],
                ):
                    refused = submit()
                self.assertEqual(refused.status_code, 503, refused.data)
                failed = IngestSession.objects.get()
                failed_id = failed.external_id
                self.assertEqual(failed.state, "failed")
                retained = ImagingUploadSpool.objects.get(ingest=failed)
                retained_file = next(Path(spool).rglob(retained.filename))
                self.assertEqual(
                    hashlib.sha256(retained_file.read_bytes()).hexdigest(), checksum
                )
                self.assertEqual(SOPReceipt.objects.count(), 0)

                with override_settings(
                    CARE_IMAGING_ARCHIVE_URL=target["url"],
                    CARE_IMAGING_ARCHIVE_ALLOWLIST=[target["url"]],
                ):
                    recovered = submit()
                    self.assertEqual(recovered.status_code, 201, recovered.data)
                    self.assertEqual(recovered.data["ingestion_id"], str(failed_id))
                    self.assertEqual(recovered.data["state"], "archived")
                    receipt = recovered.data["receipt"]
                    self.assertEqual(
                        (
                            receipt["archive_id"],
                            receipt["sha256"],
                            receipt["byte_count"],
                        ),
                        ("native-retry-fixed-archive", checksum, len(original)),
                    )
                    replayed = submit()
                    self.assertEqual(replayed.status_code, 201, replayed.data)
                    self.assertEqual(replayed.data["ingestion_id"], str(failed_id))
                    self.assertEqual(replayed.data["receipt"]["id"], receipt["id"])
                    self.assertEqual(IngestSession.objects.count(), 1)
                    self.assertEqual(SOPReceipt.objects.count(), 1)
                    self.assertEqual(EdgeIngestion.objects.count(), 1)
                    self.assertEqual(StudyClinicalLink.objects.count(), 1)
                    self.assertEqual(ImagingOrder.objects.count(), 0)
                    self.assertEqual(ProcedureStep.objects.count(), 0)
                    stored = SOPReceipt.objects.get()
                    response = Orthanc(archive_config()).retrieve_instance(
                        stored.archive_instance_id
                    )
                    digest = hashlib.sha256()
                    try:
                        for chunk in response.iter_content(65536):
                            digest.update(chunk)
                    finally:
                        response.close()
                    self.assertEqual(digest.hexdigest(), checksum)
                self.assertEqual(
                    hashlib.sha256(retained_file.read_bytes()).hexdigest(), checksum
                )
                source.refresh_from_db()
                self.assertEqual(source.status, "active")
                evidence = {
                    "timestamp_utc": datetime.now(UTC).isoformat(),
                    "status": "passed",
                    "scope": "Generated real PostgreSQL/device API authentication, actual closed-port HTTP failure, real private Orthanc storage; running CARE and original clinical databases untouched",
                    "test_database": TEST_DB,
                    "first_admission_http_status": 503,
                    "first_ingestion_failed_and_original_retained": True,
                    "same_key_and_original_automatically_reused_same_ingestion": True,
                    "operator_retry_route_called": False,
                    "recovered_state": "archived",
                    "real_archive_sha256_verified": True,
                    "third_replay_same_receipt": True,
                    "ingestion_count": 1,
                    "receipt_count": 1,
                    "parallel_imaging_order_or_procedure_step_created": False,
                    "native_service_request_left_active": True,
                }
                report = ROOT / "artifacts/native/retry-live-evidence.json"
                report.write_text(json.dumps(evidence, indent=2) + "\n")
                report.chmod(0o600)
