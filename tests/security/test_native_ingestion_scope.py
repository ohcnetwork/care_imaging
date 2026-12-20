"""Native identity collisions must quarantine before any archive store attempt.

The tests use real generated CT bytes, the private bounded spool, CARE models and
permission checks. An intentionally unreachable archive makes incorrect ordering
fail as a transfer error instead of being mistaken for a successful denial. Real
Orthanc custody/receipt/retry is independently exercised by the middleware proof.
"""

from copy import deepcopy
import hashlib
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import uuid

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.utils import timezone
from model_bakery import baker
from pydicom import dcmread
from rest_framework.exceptions import ValidationError

from care.emr.models import ActivityDefinition
from care.utils.tests.base import CareAPITestBase
from care_imaging.ingestion import ingest_file, resolve_case
from care_imaging.models import (
    ImagingStudy,
    ImagingUploadSpool,
    IngestSession,
    NativeRequest,
    ReconciliationCase,
    SOPReceipt,
    StudyClinicalLink,
)
from care_imaging.tenancy import tenant_id


ROOT = Path(__file__).resolve().parents[2]
ISSUER = "NATIVE-SECURITY-GENERATED"


@override_settings(
    CARE_IMAGING_TENANT_ID="native-intake-security",
    CARE_IMAGING_LEGACY_WORKFLOW_ENABLED=False,
    CARE_IMAGING_PATIENT_ID_ISSUER=ISSUER,
    CARE_IMAGING_ARCHIVE_ID="native-intake-archive",
    CARE_IMAGING_ARCHIVE_URL="http://127.0.0.1:9",
    CARE_IMAGING_ARCHIVE_ALLOWLIST=["http://127.0.0.1:9"],
    CARE_IMAGING_ARCHIVE_USERNAME="synthetic-fixture",
    CARE_IMAGING_ARCHIVE_PASSWORD="synthetic-only-unreachable-archive",
)
class NativeIngestionScopeTests(CareAPITestBase):
    def setUp(self):
        super().setUp()
        self.actor = self.create_super_user()
        self.facility = self.create_facility(user=self.actor)
        self.patient = self.create_patient()
        encounter = self.create_encounter(
            patient=self.patient,
            facility=self.facility,
            organization=self.facility.default_internal_organization,
        )
        self.activity = baker.make(
            ActivityDefinition,
            facility=self.facility,
            classification="imaging",
            status="active",
        )
        self.sr = self.create_service_request(
            patient=self.patient,
            facility=self.facility,
            encounter=encounter,
            activity_definition=self.activity,
            title="Generated native intake boundary",
            category="imaging",
            status="active",
            intent="order",
            priority="routine",
            created_by=self.actor,
        )
        self.binding = NativeRequest.objects.create(
            service_request=self.sr,
            accession=uuid.uuid4().hex[:16].upper(),
            study_uid="2.25." + str(uuid.uuid4().int),
            created_by=self.actor,
        )
        self.spool = TemporaryDirectory(prefix="native-intake-security-")
        profile = override_settings(
            CARE_IMAGING_QUARANTINE_ROOT=self.spool.name,
            CARE_IMAGING_PROTOCOLS={
                "tenant_id": tenant_id(),
                "protocols": {str(self.activity.external_id): {"modality": "CT"}},
            },
        )
        profile.enable()
        self.addCleanup(self.spool.cleanup)
        self.addCleanup(profile.disable)
        self.dataset = dcmread(ROOT / "artifacts/seaweed/synthetic-a/ct-000.dcm")
        self.dataset.StudyInstanceUID = self.binding.study_uid
        self.dataset.SeriesInstanceUID = "2.25." + str(uuid.uuid4().int)
        self.dataset.SOPInstanceUID = "2.25." + str(uuid.uuid4().int)
        self.dataset.file_meta.MediaStorageSOPInstanceUID = self.dataset.SOPInstanceUID
        self.dataset.PatientID = str(self.patient.external_id)
        self.dataset.IssuerOfPatientID = ISSUER
        self.dataset.AccessionNumber = self.binding.accession

    def upload(self, dataset=None):
        content = BytesIO()
        (dataset or self.dataset).save_as(content, enforce_file_format=True)
        payload = content.getvalue()
        ingest = ingest_file(
            self.actor,
            SimpleUploadedFile(
                "generated-ct.dcm", payload, content_type="application/dicom"
            ),
            self.facility,
            idempotency_key="native-security-" + uuid.uuid4().hex,
            native_request=self.binding,
        )
        self.assertEqual(ingest.state, "quarantined")
        self.assertFalse(SOPReceipt.objects.exists())
        spool = ImagingUploadSpool.objects.get(ingest=ingest)
        paths = list(Path(self.spool.name).rglob(spool.filename))
        self.assertEqual(len(paths), 1)
        self.assertEqual(
            hashlib.sha256(paths[0].read_bytes()).hexdigest(),
            hashlib.sha256(payload).hexdigest(),
        )
        return ingest

    def existing_study(self, *, facility=None, patient=None, study_uid=None):
        return ImagingStudy.objects.create(
            facility=facility or self.facility,
            patient=patient or self.patient,
            archive_id="native-intake-archive",
            study_uid=study_uid or self.binding.study_uid,
            availability="available",
            instance_count=1,
            series_count=1,
            created_by=self.actor,
        )

    def test_same_uid_same_patient_other_facility_is_quarantined_before_archive_store(
        self,
    ):
        other_facility = self.create_facility(user=self.actor)
        original = self.existing_study(facility=other_facility)
        ingest = self.upload()
        self.assertEqual(
            ReconciliationCase.objects.get(ingest=ingest).kind, "facility_conflict"
        )
        original.refresh_from_db()
        self.assertEqual(original.facility_id, other_facility.pk)
        self.assertEqual(original.patient_id, self.patient.pk)
        self.assertEqual(original.availability, "available")
        self.assertFalse(StudyClinicalLink.objects.exists())

    def test_same_uid_same_facility_other_patient_is_quarantined_before_archive_store(
        self,
    ):
        other_patient = self.create_patient()
        original = self.existing_study(patient=other_patient)
        ingest = self.upload()
        self.assertEqual(
            ReconciliationCase.objects.get(ingest=ingest).kind, "patient_conflict"
        )
        original.refresh_from_db()
        self.assertEqual(original.patient_id, other_patient.pk)
        self.assertEqual(original.availability, "available")
        self.assertFalse(StudyClinicalLink.objects.exists())

    def test_mismatched_protocol_retains_bytes_without_archive_or_link(self):
        # Even a matching study UID, issuer, patient and accession cannot turn
        # the generated CT into a projection image for a DX request.
        with override_settings(
            CARE_IMAGING_PROTOCOLS={
                "tenant_id": tenant_id(),
                "protocols": {str(self.activity.external_id): {"modality": "DX"}},
            }
        ):
            ingest = self.upload()
        case = ReconciliationCase.objects.get(ingest=ingest)
        self.assertEqual(case.kind, "modality_conflict")
        with self.assertRaises(ValidationError):
            resolve_case(case, None, self.actor, "Conflict", patient=self.patient)
        self.assertFalse(ImagingStudy.objects.exists())
        self.assertFalse(StudyClinicalLink.objects.exists())

    def test_mixed_modality_does_not_invalidate_existing_study(self):
        original = self.existing_study()
        original.modality = "MR"
        original.save(update_fields=["modality"])
        ingest = self.upload()
        case = ReconciliationCase.objects.get(ingest=ingest)
        self.assertEqual(case.kind, "modality_conflict")
        self.assertIsNone(case.study_id)
        original.refresh_from_db()
        self.assertEqual(original.availability, "available")
        self.assertEqual(original.modality, "MR")

    def test_wrong_issuer_or_accession_requires_identity_review_before_archive_store(
        self,
    ):
        for field, value in (
            ("IssuerOfPatientID", "ANOTHER-ISSUER"),
            ("AccessionNumber", "ANOTHER-ORDER"),
            ("PatientID", str(uuid.uuid4())),
        ):
            dataset = deepcopy(self.dataset)
            setattr(dataset, field, value)
            with self.subTest(field=field):
                ingest = self.upload(dataset)
                self.assertEqual(
                    ReconciliationCase.objects.get(ingest=ingest).kind,
                    "identity_review",
                )
        self.assertFalse(ImagingStudy.objects.exists())
        self.assertFalse(StudyClinicalLink.objects.exists())

    def test_new_good_instance_does_not_release_protected_existing_study(self):
        for state in ("quarantined", "archived-hidden", "unavailable"):
            with self.subTest(state=state):
                # A distinct study/SOP prevents a duplicate receipt from
                # masking the protected-state decision under test.
                study_uid = "2.25." + str(uuid.uuid4().int)
                self.dataset.StudyInstanceUID = study_uid
                self.dataset.SOPInstanceUID = "2.25." + str(uuid.uuid4().int)
                self.dataset.file_meta.MediaStorageSOPInstanceUID = (
                    self.dataset.SOPInstanceUID
                )
                original = self.existing_study(study_uid=study_uid)
                original.availability = state
                original.save()
                self.upload()
                original.refresh_from_db()
                self.assertEqual(original.availability, state)
                self.assertFalse(StudyClinicalLink.objects.exists())

    def test_new_good_instance_does_not_bypass_open_reconciliation(self):
        original = self.existing_study()
        ReconciliationCase.objects.create(
            facility=self.facility,
            study=original,
            ingest=IngestSession.objects.create(
                facility=self.facility,
                study=original,
                state="quarantined",
                created_by=self.actor,
            ),
            kind="sop_conflict",
            state="open",
            reason="Generated unresolved conflict must not be released by a later file",
            created_by=self.actor,
        )
        self.upload()
        original.refresh_from_db()
        self.assertEqual(original.availability, "available")
        self.assertTrue(
            ReconciliationCase.objects.filter(study=original, state="open").exists()
        )
        self.assertFalse(StudyClinicalLink.objects.exists())

    def test_hidden_timestamp_cannot_be_bypassed_by_available_metadata(self):
        original = self.existing_study()
        original.hidden_at = timezone.now()
        original.save()
        self.upload()
        original.refresh_from_db()
        self.assertIsNotNone(original.hidden_at)
        self.assertEqual(original.availability, "available")
        self.assertFalse(StudyClinicalLink.objects.exists())

    def test_protected_study_cannot_restore_through_generic_reconciliation(self):
        original = self.existing_study()
        original.availability = "archived-hidden"
        original.hidden_at = timezone.now()
        original.save()
        ingest = self.upload()
        case = ReconciliationCase.objects.get(ingest=ingest)
        self.assertEqual(case.kind, "existing_study_review")
        with self.assertRaises(ValidationError):
            resolve_case(
                case,
                None,
                self.actor,
                "This must not bypass the dedicated existing-study restore policy",
                patient=self.patient,
            )
        original.refresh_from_db()
        self.assertEqual(original.availability, "archived-hidden")
        self.assertIsNotNone(original.hidden_at)
