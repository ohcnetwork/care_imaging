"""Real Orthanc + isolated CARE test DB adversarial ingestion checks.

Requires the local synthetic enterprise fixture. Every test uses fresh DICOM UIDs
and its own clinical records/private spool. Existing seeded studies are untouched.
Archive objects are deliberately preserved; no clinical/archive purge is invoked.
"""

from copy import deepcopy
from datetime import timedelta
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import uuid

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from model_bakery import baker
from pydicom import dcmread
from pydicom.uid import ImplicitVRLittleEndian

from care.emr.models.activity_definition import ActivityDefinition
from care.emr.resources.activity_definition.spec import (
    ActivityDefinitionCategoryOptions,
    ActivityDefinitionKindOptions,
)
from care.utils.tests.base import CareAPITestBase
from care_imaging.archive import Orthanc
from care_imaging.models import (
    ImagingOrder,
    ImagingStudy,
    IngestSession,
    ReconciliationCase,
    SOPReceipt,
    ViewerSession,
)
from care_imaging.tenancy import archive_config


ROOT = Path(__file__).resolve().parents[2]
PROFILE_NAME = os.environ.get("CARE_IMAGING_TEST_ARCHIVE_PROFILE", "enterprise")
if PROFILE_NAME not in {"enterprise", "seaweed"}:
    raise RuntimeError("Choose the task-local enterprise or seaweed archive fixture")
PROFILE = ROOT / "artifacts" / PROFILE_NAME
PREFIX = "/api/care_imaging/"
ISSUER = "SYNTHETIC-SECURITY-UUID"


class IngestionIntegrityTests(CareAPITestBase):
    @classmethod
    def setUpClass(cls):
        secrets = json.loads((PROFILE / "secrets.json").read_text())
        archive = secrets["archives"]["a"]
        cls.profile = override_settings(
            CARE_IMAGING_LEGACY_WORKFLOW_ENABLED=True,
            CARE_IMAGING_TENANT_ID="security-ingestion",
            CARE_IMAGING_ARCHIVE_ID="security-archive",
            CARE_IMAGING_ARCHIVE_URL=archive["url"],
            CARE_IMAGING_ARCHIVE_USERNAME=archive["username"],
            CARE_IMAGING_ARCHIVE_PASSWORD=archive["password"],
            CARE_IMAGING_ARCHIVE_ALLOWLIST=[archive["url"]],
            CARE_IMAGING_PATIENT_ID_ISSUER=ISSUER,
        )
        cls.profile.enable()
        try:
            super().setUpClass()
        except BaseException:
            cls.profile.disable()
            raise
        cls.template = dcmread(PROFILE / "synthetic-a/ct-000.dcm")

    @classmethod
    def tearDownClass(cls):
        try:
            super().tearDownClass()
        finally:
            cls.profile.disable()

    def setUp(self):
        super().setUp()
        self.spool = TemporaryDirectory(prefix="care-imaging-ingest-security-")
        self.spool_profile = override_settings(
            CARE_IMAGING_QUARANTINE_ROOT=self.spool.name
        )
        self.spool_profile.enable()
        self.addCleanup(self.spool.cleanup)
        self.addCleanup(self.spool_profile.disable)
        self.user = self.create_super_user()
        self.patient = self.create_patient()
        self.facility = self.create_facility(user=self.user)
        self.activity = baker.make(
            ActivityDefinition,
            facility=self.facility,
            status="active",
            slug=ActivityDefinition.calculate_slug_from_facility(
                self.facility.external_id, "synthetic-ct-" + uuid.uuid4().hex
            ),
            classification=ActivityDefinitionCategoryOptions.imaging.value,
            kind=ActivityDefinitionKindOptions.service_request.value,
            title="Generated CT protocol fixture",
        )
        self.protocol_profile = override_settings(
            CARE_IMAGING_PROTOCOLS={
                "tenant_id": "security-ingestion",
                "protocols": {str(self.activity.external_id): {"modality": "CT"}},
            }
        )
        self.protocol_profile.enable()
        self.addCleanup(self.protocol_profile.disable)
        self.encounter = self.create_encounter(
            patient=self.patient,
            facility=self.facility,
            organization=self.facility.default_internal_organization,
        )
        self.sr = self.create_service_request(
            patient=self.patient,
            facility=self.facility,
            encounter=self.encounter,
            status="active",
            intent="order",
            category="imaging",
            priority="routine",
            title="Synthetic ingestion security order",
            activity_definition=self.activity,
            created_by=self.user,
        )
        self.order = ImagingOrder.objects.get(service_request=self.sr)
        self.dataset = deepcopy(self.template)
        self.dataset.StudyInstanceUID = "2.25." + str(uuid.uuid4().int)
        self.dataset.SeriesInstanceUID = "2.25." + str(uuid.uuid4().int)
        self.dataset.SOPInstanceUID = "2.25." + str(uuid.uuid4().int)
        self.dataset.file_meta.MediaStorageSOPInstanceUID = self.dataset.SOPInstanceUID
        self.dataset.PatientID = str(self.patient.external_id)
        self.dataset.IssuerOfPatientID = ISSUER
        self.dataset.AccessionNumber = self.order.accession
        self.dataset.StudyDescription = "Generated adversarial ingestion fixture"
        self.client.force_authenticate(user=self.user)
        self.archive = Orthanc(archive_config())

    def payload(self, dataset=None):
        output = BytesIO()
        (dataset or self.dataset).save_as(output, enforce_file_format=True)
        return output.getvalue()

    def upload(self, payload=None, *, key=None):
        headers = {"HTTP_IDEMPOTENCY_KEY": key} if key else {}
        return self.client.post(
            PREFIX + "ingestions/",
            {
                "order_id": str(self.order.external_id),
                "file": SimpleUploadedFile(
                    "synthetic.dcm",
                    payload if payload is not None else self.payload(),
                    content_type="application/dicom",
                ),
            },
            format="multipart",
            **headers,
        )

    def study_from(self, response):
        self.assertEqual(response.status_code, 201, response.data)
        return ImagingStudy.objects.get(external_id=response.data["study_id"])

    def stored_hash(self, receipt):
        response = self.archive.retrieve_instance(receipt.archive_instance_id)
        digest = hashlib.sha256()
        try:
            for chunk in response.iter_content(64 * 1024):
                digest.update(chunk)
        finally:
            response.close()
        return digest.hexdigest()

    def finalize(self, study):
        response = self.client.post(
            f"{PREFIX}studies/{study.external_id}/finalize/",
            {"reason": "All generated instances received and verified"},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        study.refresh_from_db()
        self.assertEqual(study.availability, "available")

    def test_malformed_header_only_and_truncated_pixel_data_are_quarantined(self):
        header_only = deepcopy(self.dataset)
        del header_only.PixelData
        for payload in (
            b"not a DICOM file",
            self.payload(header_only),
            self.payload()[:-100],
        ):
            with self.subTest(payload_kind=len(payload)):
                response = self.upload(payload)
                self.assertEqual(response.status_code, 400, response.data)
        self.assertEqual(IngestSession.objects.count(), 3)
        self.assertEqual(IngestSession.objects.filter(state="quarantined").count(), 3)
        self.assertEqual(ReconciliationCase.objects.filter(kind="malformed").count(), 3)
        self.assertFalse(SOPReceipt.objects.exists())
        self.assertFalse(ImagingStudy.objects.exists())

    def test_unsupported_transfer_syntax_is_rejected_before_archive_receipt(self):
        implicit = deepcopy(self.dataset)
        implicit.file_meta.TransferSyntaxUID = ImplicitVRLittleEndian
        response = self.upload(self.payload(implicit))
        self.assertEqual(response.status_code, 400, response.data)
        self.assertFalse(SOPReceipt.objects.exists())
        self.assertEqual(IngestSession.objects.get().state, "quarantined")

    def test_request_size_limit_precedes_private_spool_and_receipt(self):
        with override_settings(CARE_IMAGING_MAX_INSTANCE_BYTES=1024):
            response = self.upload()
        self.assertEqual(response.status_code, 413, response.data)
        self.assertFalse(SOPReceipt.objects.exists())
        self.assertFalse(IngestSession.objects.exists())
        self.assertEqual(list(Path(self.spool.name).rglob("*.dcm")), [])

    def test_identical_idempotent_replay_returns_original_receipt(self):
        payload = self.payload()
        first, second = (
            self.upload(payload, key="same-upload"),
            self.upload(payload, key="same-upload"),
        )
        self.assertEqual(first.status_code, 201, first.data)
        self.assertEqual(second.status_code, 201, second.data)
        self.assertEqual(first.data["id"], second.data["id"])
        self.assertEqual(SOPReceipt.objects.count(), 1)
        self.assertEqual(IngestSession.objects.count(), 1)
        receipt = SOPReceipt.objects.get()
        self.assertEqual(receipt.checksum, hashlib.sha256(payload).hexdigest())
        self.assertEqual(self.stored_hash(receipt), receipt.checksum)
        study = ImagingStudy.objects.get()
        self.assertEqual(study.availability, "receiving")
        self.assertEqual(
            self.archive.study_summary(study.study_uid)["instance_count"], 1
        )

    def test_same_sop_different_bytes_is_quarantined_and_original_preserved(self):
        original = self.payload()
        self.study_from(self.upload(original))
        conflict = deepcopy(self.dataset)
        conflict.PixelData = b"\x01\x00" + conflict.PixelData[2:]
        response = self.upload(self.payload(conflict))
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["state"], "quarantined")
        self.assertEqual(SOPReceipt.objects.count(), 1)
        self.assertTrue(ReconciliationCase.objects.filter(kind="sop_conflict").exists())
        receipt = SOPReceipt.objects.get()
        self.assertEqual(
            self.stored_hash(receipt), hashlib.sha256(original).hexdigest()
        )

    def test_wrong_patient_issuer_requires_explicit_review_and_never_autolinks(self):
        wrong = deepcopy(self.dataset)
        wrong.IssuerOfPatientID = "OTHER-IDENTIFIER-SYSTEM"
        response = self.upload(self.payload(wrong))
        study = self.study_from(response)
        self.assertEqual(study.availability, "quarantined")
        self.assertIsNone(study.patient_id)
        self.assertFalse(self.order.study_links.exists())
        self.assertEqual(SOPReceipt.objects.count(), 1)
        viewer = self.client.post(
            f"{PREFIX}studies/{study.external_id}/viewer-sessions/", {}, format="json"
        )
        self.assertEqual(viewer.status_code, 403, viewer.data)
        case = ReconciliationCase.objects.get(kind="identity_review")
        resolved = self.client.post(
            f"{PREFIX}reconciliation/{case.external_id}/resolve/",
            {
                "order_id": str(self.order.external_id),
                "reason": "Synthetic issuer mismatch independently reviewed against the generated source",
            },
            format="json",
        )
        self.assertEqual(resolved.status_code, 200, resolved.data)
        study.refresh_from_db()
        self.assertEqual(study.availability, "receiving")
        self.finalize(study)

    def test_missing_optional_issuer_and_description_require_review_not_malformed(self):
        external = deepcopy(self.dataset)
        del external.IssuerOfPatientID
        del external.StudyDescription
        response = self.upload(self.payload(external))
        study = self.study_from(response)
        self.assertEqual(response.data["state"], "quarantined")
        self.assertEqual(study.availability, "quarantined")
        self.assertTrue(
            ReconciliationCase.objects.filter(kind="identity_review").exists()
        )
        self.assertFalse(ReconciliationCase.objects.filter(kind="malformed").exists())
        self.assertEqual(SOPReceipt.objects.count(), 1)

    def test_late_new_instance_revokes_viewer_and_resets_qc_before_new_review(self):
        study = self.study_from(self.upload())
        self.finalize(study)
        self.order.status = "reporting"
        self.order.qc_approved_at, self.order.qc_approved_by = timezone.now(), self.user
        self.order.save()
        issued = self.client.post(
            f"{PREFIX}studies/{study.external_id}/viewer-sessions/", {}, format="json"
        )
        self.assertEqual(issued.status_code, 201, issued.data)
        session = ViewerSession.objects.get(external_id=issued.data["id"])
        second = deepcopy(self.dataset)
        second.SOPInstanceUID = "2.25." + str(uuid.uuid4().int)
        second.file_meta.MediaStorageSOPInstanceUID = second.SOPInstanceUID
        second.InstanceNumber = 2
        second.ImagePositionPatient = [0, 0, 2]
        self.study_from(self.upload(self.payload(second)))
        study.refresh_from_db()
        self.order.refresh_from_db()
        session.refresh_from_db()
        self.assertEqual(study.availability, "receiving")
        self.assertIsNotNone(session.revoked_at)
        self.assertIsNone(self.order.qc_approved_at)
        self.assertEqual(self.order.status, "qc")
        self.assertEqual(SOPReceipt.objects.count(), 2)
        self.assertEqual(
            self.archive.study_summary(study.study_uid)["instance_count"], 2
        )
        denied = self.client.get(f"{PREFIX}viewer/{session.external_id}/config.js")
        self.assertEqual(denied.status_code, 403, denied.content[:200])

    def test_core_cancellation_prevents_import_without_creating_receipt(self):
        cancel = reverse(
            "service_request-cancel",
            kwargs={
                "facility_external_id": self.facility.external_id,
                "external_id": self.sr.external_id,
            },
        )
        response = self.client.post(cancel, {"status": "revoked"}, format="json")
        self.assertEqual(response.status_code, 204, response.data)
        response = self.upload()
        self.assertEqual(response.status_code, 400, response.data)
        self.assertFalse(SOPReceipt.objects.exists())
        self.assertFalse(IngestSession.objects.exists())
        self.assertFalse(ImagingStudy.objects.exists())

    def test_stale_receiving_record_recovers_retained_original_exactly_once(self):
        original = self.payload()
        with override_settings(
            CARE_IMAGING_ARCHIVE_URL="http://127.0.0.1:9",
            CARE_IMAGING_ARCHIVE_ALLOWLIST=["http://127.0.0.1:9"],
        ):
            failed = self.upload(original, key="retained-retry")
        self.assertEqual(failed.status_code, 503, failed.data)
        ingest = IngestSession.objects.get()
        self.assertEqual(ingest.state, "failed")
        self.assertFalse(SOPReceipt.objects.exists())
        # Explicitly represent an interrupted worker's stale receiving record;
        # this is not a claim that a SIGKILL/host reboot has been exercised.
        ingest.state = "receiving"
        ingest.created_date = timezone.now() - timedelta(minutes=10)
        ingest.save(update_fields=["state", "created_date", "modified_date"])
        retry = self.client.post(
            f"{PREFIX}ingestions/{ingest.external_id}/retry/",
            {
                "reason": "Recover the retained generated input after a stale receiving record"
            },
            format="json",
        )
        self.assertEqual(retry.status_code, 200, retry.data)
        self.assertEqual(SOPReceipt.objects.count(), 1)
        receipt = SOPReceipt.objects.get()
        self.assertEqual(
            self.stored_hash(receipt), hashlib.sha256(original).hexdigest()
        )
        self.assertEqual(receipt.checksum, hashlib.sha256(original).hexdigest())
        self.assertEqual(ImagingStudy.objects.get().availability, "receiving")
        replay = self.upload(original, key="retained-retry")
        self.assertEqual(replay.status_code, 201, replay.data)
        self.assertEqual(replay.data["id"], str(ingest.external_id))
        self.assertEqual(SOPReceipt.objects.count(), 1)

    def test_unsupported_callback_route_cannot_change_availability_or_receipts(self):
        study = self.study_from(self.upload())
        response = self.client.post(
            PREFIX + "archive-callback/",
            {
                "tenant_id": "foreign",
                "archive_id": "foreign",
                "study_uid": study.study_uid,
                "state": "available",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 404)
        study.refresh_from_db()
        self.assertEqual(study.availability, "receiving")
        self.assertEqual(SOPReceipt.objects.count(), 1)
