"""Real CARE authorization and generated images, with no external HTTP calls."""

import json
from base64 import b64decode
from hashlib import sha256
from io import BytesIO
from struct import pack
from types import SimpleNamespace
from unittest.mock import Mock, patch

import requests
from django.test import SimpleTestCase, override_settings
from django.utils import timezone
from PIL import Image
from rest_framework.exceptions import ValidationError

from care.emr.models import DiagnosticReport
from care.utils.tests.base import CareAPITestBase
from care_imaging.archive import ArchiveProtocolError, Orthanc
from care_imaging.ai.medispeak import Medispeak, REPLY_LIMIT
from care_imaging.ai.tasks import AssistantError, inference_request
from care_imaging.models import (
    ImagingStudy,
    IngestSession,
    SOPReceipt,
    StudyClinicalLink,
    ViewerSession,
)
from care_imaging.ai.previews import MAX_INSTANCE, preview
from care_imaging.tenancy import ConfigurationUnavailable
from care_imaging.tests.test_profiles import instance


ASSIGNMENT = {"provider": "Synthetic", "model": "fixture-v1"}
CAPABILITIES = {**ASSIGNMENT, "max_images": 8}
ALTERNATIVE = {"provider": "Synthetic", "model": "fixture-v2"}
ALTERNATIVE_CAPABILITIES = {**ALTERNATIVE, "max_images": 1}
MULTI_MODEL = {**CAPABILITIES, "alternatives": [ALTERNATIVE_CAPABILITIES]}
ALTERNATIVE_OPTION = {
    **ALTERNATIVE_CAPABILITIES,
    "findings": True,
    "can_draft": True,
    "can_review": True,
}
VOLUME = {"provider": "Local", "model": "CT volume"}
SEGMENTATION = {**VOLUME, "model": "CT outline"}
NODULE_REPORT = {**VOLUME, "model": "CT report"}
DETECT = {**VOLUME, "ct_task": "detection"}
SEGMENT = {**SEGMENTATION, "ct_task": "segmentation"}
DRAFT_AND_REVIEW = {**ASSIGNMENT, "tasks": ["draft", "review"]}
REMOTE = [
    {**pair, "tasks": ["draft", "review", "findings"]}
    for pair in (ASSIGNMENT, ALTERNATIVE)
]
FINDING = {"text": "A bright triangular mark.", "box": [20, 30, 480, 990]}
OUTLINE = {**FINDING, "contour": [[100, 100], [600, 120], [300, 450]]}
REPORTED = {**OUTLINE, "impression": "Synthetic summary for review."}
TARGET = {"number": 3, "spacing_mm": 2.5, "role": "target"}
CONTEXT = {"number": 1, "spacing_mm": 2.5, "role": "context"}
RATING = {"index": 1, "quality": "clear", "reason": "none"}
ORIGIN = "https://example.invalid"
NOTES = "Synthetic exercise.\nKeep 2.5 mm."


def response(body, status=200):
    result = requests.Response()
    result.status_code = status
    result.headers["Content-Type"] = "application/json; charset=UTF-8"
    result.raw = BytesIO(body if isinstance(body, bytes) else json.dumps(body).encode())
    return result


def output(pair, **fields):
    return response({**pair, "output": fields})


def encode(ds):
    source = BytesIO()
    ds.save_as(source, enforce_file_format=True)
    return source.getvalue()


def source_fields(ds, raw):
    return {
        "study_uid": ds.StudyInstanceUID,
        "series_uid": ds.SeriesInstanceUID,
        "sop_uid": ds.SOPInstanceUID,
        "archive_instance_id": "-".join(["12345678"] * 5),
        "verified_at": timezone.now(),
        "byte_count": len(raw),
        "checksum": sha256(raw).hexdigest(),
    }


def render(ds, **changes):
    raw = encode(ds)
    receipt = SimpleNamespace(**{**source_fields(ds, raw), **changes})
    archive = Mock(spec=Orthanc)
    archive.retrieve_instance.return_value = response(raw)
    return b64decode(preview(archive, receipt, ds.Modality), validate=True)


class PreviewTests(SimpleTestCase):
    def test_8bit_inverse_cr_discards_odd_padding_byte(self):
        ds = instance("CR", 8, "MONOCHROME1")
        ds.BurnedInAnnotation = "NO"
        ds.PixelData = bytes(range(15))
        with Image.open(BytesIO(render(ds))) as image:
            self.assertEqual(image.mode, "L")
            self.assertEqual(image.size, (5, 3))
            self.assertEqual(image.getpixel((0, 0)), 255)
            self.assertEqual(image.getpixel((4, 2)), 0)

    def test_signed_ct_masks_unused_bits_and_applies_first_rescaled_window(self):
        ds = instance("CT")
        ds.BurnedInAnnotation = "NO"
        ds.PixelRepresentation = 1
        ds.RescaleSlope, ds.RescaleIntercept = 2, 10
        ds.WindowCenter, ds.WindowWidth = [10, 500], [5, 50]
        ds.PixelData = pack("<5H", 0x0FFE, 0x0FFF, 0x0000, 0x1000, 0x0001) * 3
        with Image.open(BytesIO(render(ds))) as image:
            self.assertEqual(image.tobytes(), bytes([0, 32, 159, 159, 255]) * 3)

    def test_large_dx_is_bounded_and_contains_no_metadata(self):
        ds = instance("DX")
        ds.BurnedInAnnotation = "NO"
        ds.Rows, ds.Columns = 600, 900
        ds.PixelData = bytes(600 * 900 * 2)
        ds.PatientName = "SYNTHETIC^METADATA"
        png = render(ds)
        self.assertNotIn(b"SYNTHETIC", png)
        self.assertLessEqual(len(png), 300 * 1024)
        with Image.open(BytesIO(png)) as image:
            self.assertEqual(image.size, (512, 341))
            self.assertEqual(image.mode, "L")
            self.assertFalse(image.info)

    def test_reject_unknown_or_positive_annotation_and_identifiable_features(self):
        ds = instance("MR")
        for flag in (None, "YES"):
            if flag:
                ds.BurnedInAnnotation = flag
            with self.assertRaises(ValidationError):
                render(ds)
        ds.BurnedInAnnotation = "NO"
        ds.RecognizableVisualFeatures = "YES"
        with self.assertRaises(ValidationError):
            render(ds)

    def test_reject_changed_original_receipt_and_source(self):
        ds = instance("MR")
        ds.BurnedInAnnotation = "NO"
        for field in ("series_uid", "sop_uid", "study_uid"):
            with self.subTest(field=field), self.assertRaises(ValidationError):
                render(ds, **{field: "2.25.9999"})
        for change in ({"checksum": "0" * 64}, {"byte_count": 10}):
            with self.assertRaises(ArchiveProtocolError):
                render(ds, **change)
        with self.assertRaises(ValidationError):
            render(ds, byte_count=MAX_INSTANCE + 1)


@override_settings(
    CARE_IMAGING_MEDISPEAK_URL=ORIGIN,
    CARE_IMAGING_MEDISPEAK_TOKEN="synthetic-fixture",
)
class TransportTests(SimpleTestCase):
    def test_rejects_insecure_and_path_based_origins(self):
        for url in (
            "http://example.invalid",
            "https://user@example.invalid",
            "https://example.invalid/path",
            "https://example.invalid?key=bad",
            "https://example.invalid#fragment",
            "http://127.0.0.1:9000@other.invalid",
        ):
            with (
                self.subTest(url=url),
                override_settings(CARE_IMAGING_MEDISPEAK_URL=url),
                self.assertRaises(ConfigurationUnavailable),
            ):
                Medispeak()

    @patch.object(requests.Session, "request", autospec=True)
    def test_bounded_strict_response_and_no_redirects(self, request):
        for body, status in (
            (CAPABILITIES, 307),
            ({**CAPABILITIES, "max_images": 9}, 200),
            ({**CAPABILITIES, "provider": None}, 200),
            ({**CAPABILITIES, "findings": 1}, 200),
            ({**CAPABILITIES, "findings": "true"}, 200),
            ({**CAPABILITIES, "findings": None}, 200),
            ({**CAPABILITIES, "alternatives": [CAPABILITIES]}, 200),
            ({**CAPABILITIES, "extra": "field"}, 200),
            ({**CAPABILITIES, "volume": True}, 200),
            (b'{"provider":"X","provider":"Y","model":"M","max_images":8}', 200),
            (b" " * REPLY_LIMIT + json.dumps(CAPABILITIES).encode(), 200),
        ):
            request.return_value = response(body, status)
            request.return_value.close = Mock(wraps=request.return_value.close)
            with self.assertRaises(AssistantError) as caught:
                Medispeak().capabilities()
            self.assertEqual(caught.exception.status_code, 502)
            request.return_value.close.assert_called_once()
            self.assertFalse(request.call_args.kwargs["allow_redirects"])
            self.assertFalse(request.call_args.args[0].trust_env)

    @patch.object(requests.Session, "request", autospec=True)
    def test_accepts_up_to_twelve_assigned_alternatives(self, request):
        for count in (0, 12):
            alternatives = [
                {**CAPABILITIES, "provider": f"provider-{i}"} for i in range(count)
            ]
            body = {**MULTI_MODEL, "alternatives": alternatives}
            request.return_value = response(body)
            self.assertEqual(Medispeak().capabilities(), body)

    @patch.object(requests.Session, "request", autospec=True)
    def test_rejects_ambiguous_or_malformed_model_lists(self, request):
        option = ALTERNATIVE_CAPABILITIES
        for alternatives in (
            None,
            {},
            "model",
            [None],
            [option, CAPABILITIES],
            [option, {**option, "max_images": 2}],
            [{**option, "provider": str(n)} for n in range(13)],
            [{**option, "alternatives": []}],
            [{**option, "volume": True}],
            [{**option, "ct_task": "segmentation"}],
            [{**option, "extra": "field"}],
            [{**option, "model": ""}],
            [{**option, "model": " padded"}],
            [{**option, "provider": []}],
            [{**option, "provider": "x" * 129}],
            [{**option, "findings": 1}],
            [{**option, "findings": "false"}],
            *([{**option, "max_images": size}] for size in (True, -1, 9, 1.0, "1")),
            *([{k: v for k, v in option.items() if k != key}] for key in option),
        ):
            request.return_value = response(
                {**MULTI_MODEL, "alternatives": alternatives}
            )
            with (
                self.subTest(alternatives=alternatives),
                self.assertRaises(AssistantError) as caught,
            ):
                Medispeak().capabilities()
            self.assertEqual(caught.exception.status_code, 502)

    @patch.object(requests.Session, "request", autospec=True)
    def test_reject_partial_duplicate_invalid_or_injected_reviews(self, request):
        second = {**RATING, "index": 2}
        for frames in (
            [RATING],
            [RATING, RATING],
            [RATING, {**second, "sop_uid": "2.25.999"}],
            [RATING, {**second, "quality": "limited"}],
            [RATING, {**second, "reason": "noise"}],
            [RATING, {**second, "quality": "diagnosis", "reason": "other"}],
            [{**RATING, "index": True}, second],
        ):
            request.return_value = output(ASSIGNMENT, frames=frames)
            with self.assertRaises(AssistantError):
                Medispeak().submit(
                    ASSIGNMENT, task="review", images=["one", "two"], modality="MR"
                )

    @patch.object(requests.Session, "request", autospec=True)
    def test_findings_require_one_matching_frame_per_image(self, request):
        first = {"index": 1, "findings": [FINDING]}
        second = {"index": 2, "findings": []}
        for frames in (
            [first],
            [first, first],
            [second, first],
            [RATING, second],
            [{**first, "index": True}, second],
            [{**first, "series_uid": "2.25.99"}, second],
            [{**first, "key_image": {**TARGET, "number": 1}}, second],
            [first, {**second, "sop_uid": "2.25.99"}],
            [first, {"index": 2}],
            [first, {"index": 2, "findings": None}],
            [first, {"index": 2, "findings": [FINDING] * 4}],
        ):
            request.return_value = output(ASSIGNMENT, frames=frames)
            with self.subTest(frames=frames), self.assertRaises(AssistantError):
                Medispeak().submit(
                    ASSIGNMENT, task="findings", images=["one", "two"], modality="MR"
                )

    @patch.object(requests.Session, "request", autospec=True)
    def test_reject_invalid_findings_text_and_boxes(self, request):
        for item in (
            None,
            {"text": "missing box"},
            {"box": []},
            OUTLINE,
            {**FINDING, "impression": "Unexpected summary"},
            {**FINDING, "report": "unexpected"},
            *(
                {**FINDING, "text": text}
                for text in (1, "", "  ", " a", "a\nb", "a\tb", "x\u202ey", "a" * 301)
            ),
            *(
                {**FINDING, "box": box}
                for box in (
                    None,
                    {},
                    [0, 0, 1],
                    [0, 0, 1, 1, 1],
                    [False, 0, 1, 1],
                    [0, 0.0, 1, 1],
                    [0, "0", 1, 1],
                    [-1, 0, 1, 1],
                    [0, 0, 1, 1001],
                    [1, 0, 1, 1],
                    [0, 1, 1, 1],
                    [10, 0, 5, 1],
                    [0, 10, 1, 5],
                )
            ),
        ):
            frames = [{"index": 1, "findings": [FINDING, item]}]
            request.return_value = output(ASSIGNMENT, frames=frames)
            with self.subTest(item=item), self.assertRaises(AssistantError) as caught:
                Medispeak().submit(
                    ASSIGNMENT, task="findings", images=["one"], modality="MR"
                )
            self.assertEqual(caught.exception.status_code, 502)


@override_settings(
    CARE_IMAGING_TENANT_ID="synthetic-imaging-review",
    CARE_IMAGING_LEGACY_WORKFLOW_ENABLED=False,
    CARE_IMAGING_ARCHIVE_ID="synthetic-archive",
    CARE_IMAGING_ARCHIVE_URL="http://127.0.0.1:9",
    CARE_IMAGING_ARCHIVE_ALLOWLIST=["http://127.0.0.1:9"],
    CARE_IMAGING_ARCHIVE_USERNAME="synthetic-fixture",
    CARE_IMAGING_ARCHIVE_PASSWORD="synthetic-fixture",
    CARE_IMAGING_MEDISPEAK_URL=ORIGIN,
    CARE_IMAGING_MEDISPEAK_TOKEN="synthetic-fixture",
)
class ImagingAITests(CareAPITestBase):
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
        self.order = self.make_order()
        self.study = ImagingStudy.objects.create(
            patient=self.patient,
            facility=self.facility,
            archive_id="synthetic-archive",
            study_uid="2.25.123",
            modality="MR",
            availability="available",
            created_by=self.user,
        )
        StudyClinicalLink.objects.create(
            service_request=self.order, study=self.study, created_by=self.user
        )
        self.ingest = IngestSession.objects.create(
            facility=self.facility,
            study=self.study,
            state="archived",
            created_by=self.user,
        )
        self.grant(self.user)
        self.enterContext(
            self.policy(
                MR=REMOTE,
                CT=[
                    *REMOTE,
                    DETECT,
                    SEGMENT,
                    {**NODULE_REPORT, "ct_task": "nodule_report"},
                ],
            )
        )
        self.url = f"/api/care_imaging/native/service-requests/{self.order.external_id}/imaging-ai/"
        self.http = self.enterContext(
            patch.object(requests.Session, "request", autospec=True)
        )
        self.retrieve = self.enterContext(
            patch.object(Orthanc, "retrieve_instance", autospec=True)
        )

    def make_order(self):
        return self.create_service_request(
            patient=self.patient,
            facility=self.facility,
            encounter=self.encounter,
            title="Synthetic imaging exercise",
            category="imaging",
            status="active",
            intent="order",
            priority="routine",
            created_by=self.user,
        )

    def grant(self, actor):
        self.client.force_authenticate(actor)
        result = self.client.post(
            f"/api/care_imaging/studies/{self.study.external_id}/viewer-sessions/",
            {},
            format="json",
        )
        self.assertEqual(result.status_code, 201)
        self.session = result.data["id"]
        self.payload = {
            **ASSIGNMENT,
            "session_id": self.session,
            "consent": True,
            "task": "review",
            "offset": 0,
        }

    def receipt(self, number, burned="NO", series="2.25.1230"):
        ds = instance(self.study.modality)
        ds.SeriesInstanceUID = series
        # Light one distinct pixel per frame to detect reordered previews.
        pixels = bytearray(ds.PixelData)
        pixels[number * 2] = 255
        ds.PixelData = bytes(pixels)
        ds.PatientName = "SYNTHETIC^EXERCISE"
        ds.SOPInstanceUID = ds.file_meta.MediaStorageSOPInstanceUID = (
            f"2.25.{1000 - number}"
        )
        ds.BurnedInAnnotation = burned
        raw = encode(ds)
        row = SOPReceipt.objects.create(
            **source_fields(ds, raw),
            ingest=self.ingest,
            archive_id=self.study.archive_id,
            created_by=self.user,
        )
        return row, raw

    def get(self):
        return self.client.get(self.url, {"session_id": self.session})

    def post(self, **changes):
        return self.client.post(self.url, {**self.payload, **changes}, format="json")

    def draft(self, **changes):
        data = {**self.payload, "task": "draft", "notes": NOTES, **changes}
        del data["offset"]
        return self.client.post(self.url, data, format="json")

    def configure_volume(self):
        self.study.modality = "CT"
        self.study.save()
        processor = Mock(**DETECT)
        self.enterContext(override_settings(CARE_IMAGING_CT_PROCESSOR=processor))
        self.http.side_effect = lambda *a, **kw: response(MULTI_MODEL)
        return processor

    def configure_segmentation(self):
        processor = Mock(**SEGMENTATION, ct_task="segmentation")
        self.enterContext(override_settings(CARE_IMAGING_CT_PROCESSORS=[processor]))
        return processor

    def configure_nodule_report(self):
        self.configure_volume()
        processor = Mock(**NODULE_REPORT, ct_task="nodule_report")
        self.enterContext(override_settings(CARE_IMAGING_CT_PROCESSORS=[processor]))
        return processor

    def test_local_nodule_report_returns_only_matched_target_or_empty_frames(self):
        report = self.configure_nodule_report()
        originals = [self.receipt(i) for i in range(3)]
        option = self.get().data["alternatives"][-1]
        self.assertEqual(option["ct_task"], "nodule_report")
        self.assertTrue(option["volume"])
        for impression in ("A", "x" * 300, None):

            def infer(sources):
                frames = [{"sop_uid": uid, "findings": []} for uid, _ in sources]
                if impression:
                    frames[1].update(
                        findings=[{**OUTLINE, "impression": impression}],
                        key_image=TARGET,
                    )
                    frames[0]["key_image"] = CONTEXT
                return frames[::-1]

            report.side_effect = infer
            self.retrieve.side_effect = [response(raw) for _, raw in originals]
            result = self.post(
                task="findings", ct_task="nodule_report", **NODULE_REPORT
            )
            self.assertEqual(result.status_code, 200, result.data)
            frames = result.json()["frames"]
            self.assertEqual(
                [f["sop_uid"] for f in frames], [r.sop_uid for r, _ in originals]
            )
            if impression:
                self.assertEqual(
                    frames[1]["findings"], [{**OUTLINE, "impression": impression}]
                )
                self.assertEqual(frames[1]["key_image"], TARGET)
                self.assertFalse(frames[0]["findings"] or frames[2]["findings"])
            else:
                self.assertTrue(
                    all(f["findings"] == [] and "key_image" not in f for f in frames)
                )
                self.assertNotIn(b"impression", result.content)
        self.assertEqual(report.call_count, 3)
        self.assertTrue(
            all(
                c.args[1] == "GET" and c.kwargs["json"] is None
                for c in self.http.call_args_list
            )
        )

    def test_local_nodule_report_requires_one_contour_and_one_printable_impression(
        self,
    ):
        report = self.configure_nodule_report()
        originals = [self.receipt(i) for i in range(3)]
        for key, findings in (
            (None, [REPORTED]),
            (CONTEXT, [REPORTED]),
            (TARGET, [REPORTED, REPORTED]),
            (TARGET, [OUTLINE]),
            (TARGET, [{**FINDING, "impression": "Summary"}]),
            (TARGET, [{**REPORTED, "box": []}]),
            (TARGET, [{**REPORTED, "contour": []}]),
            (TARGET, [{**REPORTED, "unexpected": "extra"}]),
            *(
                (TARGET, [{**REPORTED, "impression": value}])
                for value in (
                    None,
                    True,
                    1,
                    [],
                    "",
                    " ",
                    " padded",
                    "two\nlines",
                    "a\tb",
                    "a\u202eb",
                    "x" * 301,
                )
            ),
        ):

            def infer(sources):
                frames = [{"sop_uid": uid, "findings": []} for uid, _ in sources]
                frames[0]["findings"] = findings
                if key:
                    frames[0]["key_image"] = key
                return frames

            report.side_effect = infer
            self.retrieve.side_effect = [response(raw) for _, raw in originals]
            with self.subTest(key=key, findings=findings):
                result = self.post(
                    task="findings", ct_task="nodule_report", **NODULE_REPORT
                )
                self.assertEqual(result.status_code, 502)
                self.assertNotIn(FINDING["text"].encode(), result.content)
        self.assertTrue(all(c.args[1] == "GET" for c in self.http.call_args_list))

    def test_local_nodule_report_cannot_fall_back_after_failure_or_removal(self):
        report = self.configure_nodule_report()
        self.receipt(0)
        self.receipt(1)
        report.side_effect = RuntimeError("private pipeline error")
        result = self.post(task="findings", ct_task="nodule_report", **NODULE_REPORT)
        self.assertEqual(result.status_code, 502)
        self.assertNotIn(b"private pipeline error", result.content)
        self.http.assert_not_called()
        self.http.reset_mock()
        self.http.side_effect = lambda *a, **kw: response(
            {**CAPABILITIES, **NODULE_REPORT}
        )
        with override_settings(CARE_IMAGING_CT_PROCESSORS=[]):
            result = self.post(
                task="findings", ct_task="nodule_report", **NODULE_REPORT
            )
            self.assertEqual(result.status_code, 409)
        report.assert_called_once()
        self.http.assert_not_called()
        self.retrieve.assert_not_called()

    def test_separate_local_ct_choices_route_only_the_confirmed_pair(self):
        detect = self.configure_volume()
        segment = self.configure_segmentation()
        originals = [self.receipt(i) for i in range(3)]
        choices = self.get().data["alternatives"]
        self.assertEqual(choices[0], ALTERNATIVE_OPTION)
        self.assertEqual(choices[1]["model"], VOLUME["model"])
        self.assertEqual(choices[1]["ct_task"], "detection")
        self.assertEqual(choices[2]["ct_task"], "segmentation")
        self.assertEqual(choices[2]["model"], SEGMENTATION["model"])
        self.retrieve.assert_not_called()

        def infer(sources):
            frames = [{"sop_uid": uid, "findings": []} for uid, _ in sources]
            frames[0].update(findings=[OUTLINE], key_image=TARGET)
            frames[1].update(key_image=CONTEXT)
            return frames[::-1]

        segment.side_effect = infer
        self.retrieve.side_effect = [response(raw) for _, raw in originals]
        result = self.post(task="findings", **SEGMENT)
        self.assertEqual(result.status_code, 200, result.data)
        frames = result.json()["frames"]
        self.assertEqual(frames[0]["sop_uid"], originals[0][0].sop_uid)
        self.assertEqual(frames[0]["findings"], [OUTLINE])
        self.assertEqual(frames[1]["findings"], [])
        self.assertEqual(frames[1]["key_image"], CONTEXT)
        detect.assert_not_called()
        segment.assert_called_once()
        self.assertTrue(all(c.args[1] == "GET" for c in self.http.call_args_list))

        # Declaration order can change without changing the route.
        detect.ct_task = "detection"
        with override_settings(
            CARE_IMAGING_CT_PROCESSOR=None, CARE_IMAGING_CT_PROCESSORS=(segment, detect)
        ):
            self.assertEqual(
                [choice.get("ct_task") for choice in self.get().data["alternatives"]],
                [None, "detection", "segmentation"],
            )
            for choice, task in ((SEGMENTATION, "segmentation"), (VOLUME, "detection")):
                self.retrieve.side_effect = [response(raw) for _, raw in originals]

                def empty(sources):
                    return [{"sop_uid": uid, "findings": []} for uid, _ in sources]

                segment.side_effect = detect.side_effect = empty
                result = self.post(task="findings", ct_task=task, **choice)
                self.assertEqual(result.status_code, 200, result.data)
                self.assertEqual(result.data["model"], choice["model"])
        detect.assert_called_once()
        self.assertEqual(segment.call_count, 2)

    def test_removed_local_destination_cannot_be_reused_for_remote_previews(self):
        detect = self.configure_volume()
        segment = self.configure_segmentation()
        self.receipt(0)
        self.receipt(1)
        choice = self.get().data["alternatives"][-1]
        confirmed = {key: choice[key] for key in ("provider", "model", "ct_task")}
        self.assertEqual(confirmed, {**SEGMENTATION, "ct_task": "segmentation"})
        # The exact pair now exists on Medispeak alone.
        self.http.side_effect = lambda *a, **kw: response(
            {**CAPABILITIES, **SEGMENTATION}
        )
        with override_settings(CARE_IMAGING_CT_PROCESSORS=[]):
            self.assertEqual(self.get().data["model"], VOLUME["model"])
            self.http.reset_mock()
            result = self.post(task="findings", **confirmed)
            self.assertEqual(result.status_code, 409, result.data)
        self.http.assert_not_called()
        self.retrieve.assert_not_called()
        detect.assert_not_called()
        segment.assert_not_called()

    def test_confirmed_ct_operation_must_match_current_local_processor(self):
        detect = self.configure_volume()
        segment = self.configure_segmentation()
        self.receipt(0)
        self.receipt(1)
        for choice, ct_task in (
            (ASSIGNMENT, "detection"),
            (VOLUME, "segmentation"),
            (SEGMENTATION, "detection"),
        ):
            result = self.post(task="findings", ct_task=ct_task, **choice)
            self.assertEqual(result.status_code, 409, result.data)
        segment.ct_task = "detection"
        self.assertEqual(
            self.post(
                task="findings", ct_task="segmentation", **SEGMENTATION
            ).status_code,
            409,
        )
        for invalid in (None, "other", True, [], {}):
            self.assertEqual(
                self.post(task="findings", ct_task=invalid).status_code, 400
            )
        self.assertEqual(self.post(ct_task="detection").status_code, 400)
        self.assertEqual(self.draft(ct_task="segmentation").status_code, 400)
        self.http.assert_not_called()
        self.retrieve.assert_not_called()
        detect.assert_not_called()
        segment.assert_not_called()

    def test_unlisted_processors_and_extra_gateway_choices_cannot_change_policy(self):
        detect = self.configure_volume()
        segment = self.configure_segmentation()
        self.receipt(0)
        self.receipt(1)
        crowded = {
            **MULTI_MODEL,
            "alternatives": [ALTERNATIVE_CAPABILITIES]
            + [{**CAPABILITIES, "model": f"extra-{i}"} for i in range(11)],
        }
        self.http.side_effect = lambda *a, **kw: response(crowded)
        with self.policy(CT=[DETECT, REMOTE[1]]):
            result = self.get()
            self.assertEqual(result.data["model"], VOLUME["model"])
            self.assertEqual(result.data["alternatives"], [ALTERNATIVE_OPTION])
            self.assertEqual(self.post(task="findings", **SEGMENT).status_code, 409)
            self.assertEqual(self.post(task="findings", **VOLUME).status_code, 409)
        detect.assert_not_called()
        segment.assert_not_called()
        self.retrieve.assert_not_called()
        self.http.assert_called_once()

    def test_duplicate_and_invalid_local_ct_configuration_fails_closed(self):
        detect = self.configure_volume()
        self.receipt(0)
        self.receipt(1)
        for invalid in (
            [Mock(**VOLUME, ct_task="segmentation")],
            [Mock(**SEGMENTATION, ct_task="unknown")],
            [Mock(**SEGMENTATION, ct_task="segmentation")] * 12,
            "not.an.import",
            [None],
        ):
            with (
                self.subTest(value=invalid),
                override_settings(CARE_IMAGING_CT_PROCESSORS=invalid),
            ):
                self.assertEqual(self.get().status_code, 503)
                self.assertEqual(self.post(task="findings", **DETECT).status_code, 503)
        detect.assert_not_called()
        self.retrieve.assert_not_called()
        self.assertTrue(all(c.args[1] == "GET" for c in self.http.call_args_list))

    def test_contours_must_belong_to_one_local_segmentation_target(self):
        detect = self.configure_volume()
        segment = self.configure_segmentation()
        originals = [self.receipt(i) for i in range(3)]
        for choice, key, findings in (
            (VOLUME, TARGET, [OUTLINE]),
            (VOLUME, TARGET, [{**FINDING, "impression": "Unexpected"}]),
            (SEGMENTATION, TARGET, [REPORTED]),
            (SEGMENTATION, None, [OUTLINE]),
            (SEGMENTATION, CONTEXT, [OUTLINE]),
            (SEGMENTATION, TARGET, [OUTLINE, OUTLINE]),
            (SEGMENTATION, TARGET, [FINDING]),
            (SEGMENTATION, TARGET, [{**OUTLINE, "box": []}]),
            (SEGMENTATION, TARGET, [{**OUTLINE, "box": [40, 100, 130, 600]}]),
            (SEGMENTATION, TARGET, [{**OUTLINE, "contour": []}]),
            (SEGMENTATION, TARGET, [{**OUTLINE, "text": "invalid\ntext"}]),
            (SEGMENTATION, TARGET, [{**OUTLINE, "unexpected": 1}]),
        ):

            def infer(sources):
                frames = [{"sop_uid": uid, "findings": []} for uid, _ in sources]
                frames[0]["findings"] = findings
                if key:
                    frames[0]["key_image"] = key
                return frames

            segment.side_effect = detect.side_effect = infer
            self.retrieve.side_effect = [response(raw) for _, raw in originals]
            with self.subTest(key=key, findings=findings):
                result = self.post(
                    task="findings",
                    ct_task="detection" if choice == VOLUME else "segmentation",
                    **choice,
                )
                self.assertEqual(result.status_code, 502)
                self.assertNotIn(FINDING["text"].encode(), result.content)

    def test_volume_processor_consumes_verified_sources_and_matches_by_uid(self):
        processor = self.configure_volume()
        originals = [self.receipt(i) for i in range(10)]
        choice = {
            **VOLUME,
            "ct_task": "detection",
            "can_draft": False,
            "can_review": False,
            "max_images": 10,
            "findings": True,
            "volume": True,
        }
        self.assertEqual(self.get().data["alternatives"], [ALTERNATIVE_OPTION, choice])
        self.retrieve.assert_not_called()
        self.retrieve.side_effect = [response(raw) for _, raw in originals]
        buffers = []
        seen = []

        def infer(sources):
            for uid, source in sources:
                seen.append((uid, source.read(), all(b.closed for b in buffers)))
                buffers.append(source)
            return [
                {"sop_uid": row.sop_uid, "findings": [FINDING] if i == 3 else []}
                for i, (row, _) in reversed(list(enumerate(originals)))
            ]

        processor.side_effect = infer
        result = self.post(task="findings", **DETECT)
        self.assertEqual(result.status_code, 200, result.data)
        self.assertEqual(seen, [(row.sop_uid, raw, True) for row, raw in originals])
        self.assertTrue(all(b.closed for b in buffers))
        self.assertEqual(result.data["total"], 10)
        self.assertEqual(len(result.data["frames"]), 10)
        for i, (row, _) in enumerate(originals):
            self.assertEqual(
                result.data["frames"][i],
                {
                    "index": i + 1,
                    "series_uid": row.series_uid,
                    "sop_uid": row.sop_uid,
                    "findings": [FINDING] if i == 3 else [],
                },
            )
        self.assertTrue(all(c.args[1] == "GET" for c in self.http.call_args_list))

    def test_volume_requires_eligible_study_and_explicit_assignment(self):
        processor = self.configure_volume()
        self.assertEqual(self.get().data["alternatives"], [ALTERNATIVE_OPTION])
        self.receipt(0)
        self.assertEqual(self.get().data["alternatives"], [ALTERNATIVE_OPTION])
        self.receipt(1)
        for changes in ({"task": "review"}, {"task": "findings", "offset": 1}):
            self.assertEqual(self.post(**changes, **DETECT).status_code, 400)
        with override_settings(CARE_IMAGING_CT_PROCESSOR=None):
            self.assertEqual(self.get().data["alternatives"], [ALTERNATIVE_OPTION])
            self.assertEqual(self.post(task="findings", **DETECT).status_code, 409)
        with patch("care_imaging.ai.ct_processor.MAX_SLICES", 1):
            self.assertEqual(self.get().data["alternatives"], [ALTERNATIVE_OPTION])
            self.assertEqual(self.post(task="findings", **DETECT).status_code, 409)
        self.study.modality = "MR"
        self.study.save()
        self.assertEqual(self.get().data["alternatives"], [ALTERNATIVE_OPTION])
        self.study.modality = "CT"
        self.study.save()
        self.receipt(2, series="2.25.4567")
        self.assertEqual(self.get().data["alternatives"], [ALTERNATIVE_OPTION])
        self.assertEqual(self.post(task="findings", **DETECT).status_code, 409)
        processor.assert_not_called()
        self.retrieve.assert_not_called()

    def test_volume_key_images_are_optional_and_stay_with_the_source_uid(self):
        processor = self.configure_volume()
        originals = [self.receipt(i) for i in range(5)]
        keys = [
            CONTEXT,
            {**CONTEXT, "number": 5},
            None,
            TARGET,
            {**CONTEXT, "number": 2},
        ]
        output = [
            {
                "sop_uid": row.sop_uid,
                "findings": [FINDING] if key == TARGET else [],
                **({"key_image": key} if key else {}),
            }
            for (row, _), key in zip(originals, keys, strict=True)
        ]
        self.retrieve.side_effect = [response(raw) for _, raw in originals]

        def infer(sources):
            list(sources)
            return list(reversed(output))

        processor.side_effect = infer
        result = self.post(task="findings", **DETECT)
        self.assertEqual(result.status_code, 200, result.data)
        self.assertEqual(
            result.json()["frames"],
            [
                {**item, "index": i, "series_uid": originals[i - 1][0].series_uid}
                for i, item in enumerate(output, 1)
            ],
        )
        self.assertEqual(
            self.post(task="findings", key_image=TARGET, **VOLUME).status_code, 400
        )
        processor.assert_called_once()

    def test_only_the_target_can_have_findings_when_key_images_are_selected(self):
        processor = self.configure_volume()
        originals = [self.receipt(i) for i in range(3)]
        output = [
            {"sop_uid": row.sop_uid, "findings": [FINDING] if i != 1 else []}
            for i, (row, _) in enumerate(originals)
        ]

        def infer(sources):
            list(sources)
            return output

        processor.side_effect = infer
        self.retrieve.side_effect = [response(raw) for _, raw in originals]
        ordinary = self.post(task="findings", **DETECT)
        self.assertEqual(ordinary.status_code, 200, ordinary.data)
        self.assertEqual(ordinary.data["frames"][2]["findings"], [FINDING])

        output[0]["key_image"] = TARGET
        output[1]["key_image"] = CONTEXT
        self.retrieve.side_effect = [response(raw) for _, raw in originals]
        selected = self.post(task="findings", **DETECT)
        self.assertEqual(selected.status_code, 502)
        self.assertNotIn(FINDING["text"].encode(), selected.content)

    def test_volume_rejects_invalid_or_inconsistent_key_images(self):
        processor = self.configure_volume()
        originals = [self.receipt(i) for i in range(5)]
        plain = [{"sop_uid": row.sop_uid, "findings": []} for row, _ in originals]
        target = {**plain[0], "key_image": TARGET, "findings": [FINDING]}
        context = {**plain[1], "key_image": CONTEXT}
        for selection in (
            [plain[0], context],
            [{**target, "findings": []}],
            [target, {**context, "findings": [FINDING]}],
            [
                target,
                {
                    **context,
                    "key_image": {**TARGET, "number": 2},
                    "findings": [FINDING],
                },
            ],
            [target, {**context, "key_image": {**CONTEXT, "number": 3}}],
            [target, {**context, "key_image": {**CONTEXT, "spacing_mm": 2.6}}],
            [
                target,
                *[
                    {**item, "key_image": {**CONTEXT, "number": n}}
                    for item, n in zip(plain[1:], (1, 2, 4, 5), strict=True)
                ],
            ],
            *(
                [{**target, "key_image": key}]
                for key in (
                    None,
                    [],
                    {"number": 1, "role": "target"},
                    {**TARGET, "extra": "field"},
                    {**TARGET, "role": "other"},
                    *({**TARGET, "number": n} for n in (True, 0, 6, 3.0, "3")),
                    *(
                        {**TARGET, "spacing_mm": s}
                        for s in (
                            False,
                            True,
                            "2.5",
                            0,
                            -1,
                            101,
                            float("nan"),
                            float("inf"),
                        )
                    ),
                )
            ),
        ):
            self.retrieve.side_effect = [response(raw) for _, raw in originals]

            def infer(sources):
                list(sources)
                return selection + plain[len(selection) :]

            processor.side_effect = infer
            with self.subTest(selection=selection):
                result = self.post(task="findings", **DETECT)
                self.assertEqual(result.status_code, 502)
                self.assertNotIn(FINDING["text"].encode(), result.content)

    def test_local_processor_name_cannot_be_reused_by_gateway(self):
        processor = self.configure_volume()
        self.receipt(0)
        self.receipt(1)
        self.http.side_effect = lambda *a, **kw: response({**CAPABILITIES, **VOLUME})
        with self.policy(CT=[{**VOLUME, "tasks": ["draft", "findings"]}]):
            self.assertEqual(self.get().status_code, 404)
            self.assertEqual(self.post(task="findings", **VOLUME).status_code, 409)
            self.assertEqual(self.draft(**VOLUME).status_code, 409)
        self.http.assert_called_once()
        processor.assert_not_called()
        self.retrieve.assert_not_called()

    def test_volume_never_forwards_notes_without_separate_text_selection(self):
        processor = self.configure_volume()
        self.receipt(0)
        self.receipt(1)
        self.assertEqual(self.draft(**VOLUME).status_code, 409)
        self.http.assert_not_called()
        for pair, status in ((ALTERNATIVE, 200), (ASSIGNMENT, 409)):
            self.http.side_effect = [
                response(MULTI_MODEL),
                output(pair, draft=NOTES),
            ]
            result = self.draft(**ALTERNATIVE)
            self.assertEqual(result.status_code, status, result.data)
            self.assertEqual(
                self.http.call_args.kwargs["json"],
                {**ALTERNATIVE, **inference_request(task="draft", notes=NOTES)},
            )
            if status == 200:
                self.assertEqual(result.data, {**ALTERNATIVE, "draft": NOTES})
        processor.assert_not_called()
        self.retrieve.assert_not_called()

    def test_volume_rejects_partial_duplicate_unknown_and_invalid_output(self):
        processor = self.configure_volume()
        batch = [self.receipt(i) for i in range(2)]
        first, second = [{"sop_uid": row.sop_uid, "findings": []} for row, _ in batch]
        for output in (
            [first],
            [first, first],
            [first, None],
            [first, {**second, "sop_uid": "2.25.99999"}],
            [first, {**second, "extra": "field"}],
            [first, {**second, "findings": [FINDING] * 4}],
            [first, {**second, "findings": [{"text": "test", "box": [2]}]}],
        ):
            self.retrieve.side_effect = [response(raw) for _, raw in batch]

            def infer(sources):
                list(sources)
                return output

            processor.side_effect = infer
            self.assertEqual(self.post(task="findings", **DETECT).status_code, 502)
        processor.side_effect = None
        processor.return_value = [first, second]
        self.assertEqual(self.post(task="findings", **DETECT).status_code, 502)

    def test_volume_rejects_unsafe_source_and_sanitizes_processor_errors(self):
        processor = self.configure_volume()
        _, raw = self.receipt(0)
        _, unsafe = self.receipt(1, burned="YES")
        self.retrieve.side_effect = [response(raw), response(unsafe)]
        processor.side_effect = list
        self.assertEqual(self.post(task="findings", **DETECT).status_code, 400)
        self.retrieve.side_effect = [response(raw)]
        buffers = []

        def fail(sources):
            buffers.append(next(sources)[1])
            raise RuntimeError("private model exception")

        processor.side_effect = fail
        result = self.post(task="findings", **DETECT)
        self.assertEqual(result.status_code, 502)
        self.assertNotIn(b"private model exception", result.content)
        self.assertTrue(buffers[0].closed)

    def test_volume_withheld_after_late_receipt_or_revoked_viewer(self):
        processor = self.configure_volume()
        batch = [self.receipt(0), self.receipt(1)]

        def infer(sources):
            result = [{"sop_uid": uid, "findings": [FINDING]} for uid, _ in sources]
            if len(batch) == 2:
                batch.append(self.receipt(2))
            else:
                ViewerSession.objects.filter(external_id=self.session).update(
                    revoked_at=timezone.now()
                )
            return result

        processor.side_effect = infer
        for status in (409, 403):
            self.retrieve.side_effect = [response(raw) for _, raw in batch]
            result = self.post(task="findings", **DETECT)
            self.assertEqual(result.status_code, status, result.data)
            self.assertNotIn(FINDING["text"].encode(), result.content)

    def test_no_configuration_is_disabled(self):
        with override_settings(CARE_IMAGING_MEDISPEAK_TOKEN=""):
            self.assertEqual(self.get().status_code, 404)
            self.assertEqual(self.post().status_code, 404)
        self.http.assert_not_called()

    def test_capability_lookup_sends_neither_notes_nor_pixels(self):
        self.receipt(1)
        self.http.return_value = response(CAPABILITIES)
        result = self.get()
        self.assertEqual(result.status_code, 200, result.data)
        self.assertEqual(
            result.data,
            {
                **CAPABILITIES,
                "findings": True,
                "can_draft": True,
                "can_review": True,
                "alternatives": [],
                "total": 1,
                "modality": "MR",
            },
        )
        self.assertEqual(result["Cache-Control"], "private, no-store")
        call = self.http.call_args
        self.assertEqual(
            call.args[1:], ("GET", f"{ORIGIN}/api/v2/inference/capabilities")
        )
        self.assertIsNone(call.kwargs["json"])
        self.assertEqual(
            call.kwargs["headers"]["Authorization"], "Bearer synthetic-fixture"
        )
        self.retrieve.assert_not_called()

    def test_selected_model_controls_findings_and_batch_limit(self):
        originals = [self.receipt(i) for i in range(3)]
        self.enterContext(self.policy(MR=[DRAFT_AND_REVIEW, REMOTE[1]]))
        self.http.side_effect = [
            response(MULTI_MODEL),
            response(MULTI_MODEL),
            output(ALTERNATIVE, frames=[{"index": 1, "findings": []}]),
        ]
        options = self.get().data
        self.assertFalse(options["findings"])
        self.assertEqual(options["alternatives"], [ALTERNATIVE_OPTION])
        self.assertEqual(self.post(task="findings").status_code, 409)
        self.retrieve.assert_not_called()
        row, raw = originals[1]
        self.retrieve.return_value = response(raw)
        result = self.post(task="findings", offset=1, **ALTERNATIVE)
        self.assertEqual(result.status_code, 200, result.data)
        self.assertEqual(result.data["total"], 3)
        self.assertEqual(len(result.data["frames"]), 1)
        self.assertEqual(result.data["frames"][0]["index"], 2)
        self.assertEqual(result.data["frames"][0]["sop_uid"], row.sop_uid)
        sent = self.http.call_args.kwargs["json"].copy()
        self.assertEqual(len(sent.pop("images")), 1)
        self.assertIn("MR previews", sent["input"])
        self.assertIn("radiologist", sent["instructions"])
        self.assertIn("frames", sent["schema"]["properties"])
        self.assertEqual({k: sent[k] for k in ("provider", "model")}, ALTERNATIVE)
        self.retrieve.assert_called_once()

    def test_review_uses_latest_limit_even_when_default_has_a_smaller_batch(self):
        originals = [self.receipt(i) for i in range(3)]
        current = {
            **CAPABILITIES,
            "max_images": 1,
            "alternatives": [{**ALTERNATIVE, "max_images": 2}],
        }
        self.http.side_effect = [
            response(MULTI_MODEL),
            response({**ALTERNATIVE, "max_images": 0}),
            response(current),
            output(ALTERNATIVE, frames=[RATING, {**RATING, "index": 2}]),
        ]
        self.assertEqual(self.get().status_code, 200)
        self.assertEqual(self.post(task="findings", **ALTERNATIVE).status_code, 409)
        self.retrieve.assert_not_called()
        self.retrieve.side_effect = [response(raw) for _, raw in originals[:2]]
        result = self.post(**ALTERNATIVE)
        self.assertEqual(result.status_code, 200, result.data)
        self.assertEqual(len(self.http.call_args.kwargs["json"]["images"]), 2)
        self.assertEqual(self.retrieve.call_count, 2)

    def test_draft_stays_with_the_selected_pair_even_if_default_changes(self):
        changed = {
            **ALTERNATIVE_CAPABILITIES,
            "alternatives": [CAPABILITIES],
        }
        self.http.side_effect = [
            response(MULTI_MODEL),
            output(ALTERNATIVE, draft=NOTES),
            response(changed),
            output(ASSIGNMENT, draft=NOTES),
            response(MULTI_MODEL),
            output(ASSIGNMENT, draft=NOTES),
        ]
        for pair in (ALTERNATIVE, ASSIGNMENT):
            result = self.draft(**pair)
            self.assertEqual(result.status_code, 200, result.data)
            self.assertEqual(
                self.http.call_args.kwargs["json"],
                {**pair, **inference_request(task="draft", notes=NOTES)},
            )
        switched = self.draft(**ALTERNATIVE)
        self.assertEqual(switched.status_code, 409)
        self.assertNotIn(NOTES.splitlines()[0].encode(), switched.content)
        self.retrieve.assert_not_called()

    def test_revoked_or_mismatched_pairs_never_release_images_or_notes(self):
        self.receipt(1)
        current = {
            **CAPABILITIES,
            "alternatives": [{**ALTERNATIVE_CAPABILITIES, "provider": "Other"}],
        }
        self.http.side_effect = [response(MULTI_MODEL)] + [
            response(current) for _ in range(4)
        ]
        self.assertEqual(self.get().status_code, 200)
        self.assertEqual(self.post(**ALTERNATIVE).status_code, 409)
        self.assertEqual(self.post(task="findings", **ALTERNATIVE).status_code, 409)
        self.assertEqual(self.draft(**ALTERNATIVE).status_code, 409)
        self.assertEqual(self.draft(provider="Other").status_code, 409)
        self.assertTrue(all(c.args[1] == "GET" for c in self.http.call_args_list))
        self.retrieve.assert_not_called()

    def test_ambiguous_capabilities_block_even_a_default_model_request(self):
        self.receipt(1)
        self.http.return_value = response(
            {**MULTI_MODEL, "alternatives": [CAPABILITIES]}
        )
        self.assertEqual(self.post().status_code, 502)
        self.http.assert_called_once()
        self.assertEqual(self.http.call_args.args[1], "GET")
        self.retrieve.assert_not_called()

    def test_paginated_review_rebinds_only_local_receipt_uids(self):
        originals = [self.receipt(i) for i in range(10)]
        for offset in (0, 8):
            batch = originals[offset : offset + 8]
            self.retrieve.side_effect = [response(raw) for _, raw in batch]
            frames = [{**RATING, "index": i} for i in range(1, len(batch) + 1)]
            self.http.side_effect = [
                response(CAPABILITIES),
                output(ASSIGNMENT, frames=frames),
            ]
            result = self.post(offset=offset)
            self.assertEqual(result.status_code, 200, result.data)
            self.assertEqual(result.data["total"], 10)
            for i, (row, _) in enumerate(batch, 1):
                self.assertEqual(
                    result.data["frames"][i - 1],
                    {
                        **RATING,
                        "index": offset + i,
                        "series_uid": row.series_uid,
                        "sop_uid": row.sop_uid,
                    },
                )
            call = self.http.call_args
            self.assertEqual(call.args[1:], ("POST", f"{ORIGIN}/api/v2/inference"))
            sent = call.kwargs["json"]
            self.assertEqual(
                set(sent),
                {
                    "provider",
                    "model",
                    "images",
                    "instructions",
                    "input",
                    "schema",
                    "max_tokens",
                },
            )
            self.assertIn("MR previews", sent["input"])
            self.assertEqual(len(sent["images"]), len(batch))
            for encoded in sent["images"]:
                png = b64decode(encoded, validate=True)
                self.assertNotIn(b"SYNTHETIC", png)
                with Image.open(BytesIO(png)) as image:
                    self.assertEqual((image.format, image.mode), ("PNG", "L"))
        self.assertEqual(self.retrieve.call_count, 10)

    def test_findings_bind_each_preview_to_its_verified_source(self):
        self.receipt(0)
        batch = [self.receipt(i) for i in (1, 2)]
        items = [
            FINDING,
            {"text": "A", "box": []},
            {"text": "x" * 300, "box": [0, 0, 1000, 1000]},
        ]
        frames = [{"index": 1, "findings": items}, {"index": 2, "findings": []}]
        self.retrieve.side_effect = [response(raw) for _, raw in batch]
        self.http.side_effect = [
            response(CAPABILITIES),
            response(CAPABILITIES),
            output(ASSIGNMENT, frames=frames),
        ]
        self.assertIs(self.get().data["findings"], True)
        result = self.post(task="findings", offset=1)
        self.assertEqual(result.status_code, 200, result.data)
        self.assertEqual(result.data["total"], 3)
        self.assertEqual(result["Cache-Control"], "private, no-store")
        for i, (row, _) in enumerate(batch):
            self.assertEqual(
                result.data["frames"][i],
                {
                    **frames[i],
                    "index": i + 2,
                    "series_uid": row.series_uid,
                    "sop_uid": row.sop_uid,
                },
            )
        call = self.http.call_args
        self.assertEqual(call.args[1:], ("POST", f"{ORIGIN}/api/v2/inference"))
        sent = call.kwargs["json"].copy()
        images = sent.pop("images")
        self.assertIn("MR previews", sent["input"])
        self.assertIn("radiologist", sent["instructions"])
        self.assertIn("frames", sent["schema"]["properties"])
        self.assertEqual({k: sent[k] for k in ("provider", "model")}, ASSIGNMENT)
        self.assertEqual(len(images), len(batch))
        for i, encoded in enumerate(images, 1):
            png = b64decode(encoded, validate=True)
            self.assertNotIn(b"SYNTHETIC", png)
            with Image.open(BytesIO(png)) as image:
                self.assertEqual(image.tobytes().index(255), i)
        self.assertFalse(
            DiagnosticReport.objects.filter(service_request=self.order).exists()
        )

    def test_findings_require_current_support_and_confirmed_assignment(self):
        self.receipt(1)
        for capabilities in (
            {**CAPABILITIES, "max_images": 0},
            {**CAPABILITIES, "model": "changed"},
            {**CAPABILITIES, "provider": "changed"},
        ):
            self.http.return_value = response(capabilities)
            with self.subTest(capabilities=capabilities):
                self.assertEqual(self.post(task="findings").status_code, 409)
        self.retrieve.assert_not_called()
        self.assertTrue(all(c.args[1] == "GET" for c in self.http.call_args_list))

    def test_findings_reject_assignment_change_in_response(self):
        _, raw = self.receipt(1)
        self.retrieve.return_value = response(raw)
        self.http.side_effect = [
            response(CAPABILITIES),
            response(
                {
                    **ASSIGNMENT,
                    "model": "changed",
                    "frames": [{"index": 1, "findings": [FINDING]}],
                }
            ),
        ]
        result = self.post(task="findings")
        self.assertEqual(result.status_code, 409)
        self.assertNotIn(FINDING["text"].encode(), result.content)

    def test_findings_are_withheld_if_session_expires_during_inference(self):
        _, raw = self.receipt(1)
        self.retrieve.return_value = response(raw)

        def expire_during_inference(client, method, url, **kwargs):
            if method == "GET":
                return response(CAPABILITIES)
            ViewerSession.objects.filter(external_id=self.session).update(
                expires_at=timezone.now()
            )
            frames = [{"index": 1, "findings": [FINDING]}]
            return output(ASSIGNMENT, frames=frames)

        self.http.side_effect = expire_during_inference
        result = self.post(task="findings")
        self.assertEqual(self.http.call_count, 2)
        self.assertEqual(result.status_code, 403)
        self.assertNotIn(FINDING["text"].encode(), result.content)

    def test_draft_only_formats_notes_and_never_changes_a_report(self):
        for text, status in (
            ("Synthetic exercise.\n\nKeep 2.5 mm.", 200),
            ("Synthetic exercise. Keep 25 mm.", 502),
        ):
            self.http.side_effect = [
                response(CAPABILITIES),
                output(ASSIGNMENT, draft=text),
            ]
            result = self.draft()
            self.assertEqual(result.status_code, status, result.data)
            self.assertEqual(
                self.http.call_args.kwargs["json"],
                {**ASSIGNMENT, **inference_request(task="draft", notes=NOTES)},
            )
        self.retrieve.assert_not_called()
        self.assertFalse(
            DiagnosticReport.objects.filter(service_request=self.order).exists()
        )

    def test_scoped_session_cannot_be_reused_for_other_order_or_actor(self):
        other = self.make_order()
        wrong = self.url.replace(str(self.order.external_id), str(other.external_id))
        self.assertEqual(
            self.client.post(wrong, self.payload, format="json").status_code, 403
        )
        self.client.force_authenticate(self.create_super_user())
        self.assertEqual(self.get().status_code, 403)
        self.client.force_authenticate(None)
        self.assertIn(self.post().status_code, {401, 403})
        self.http.assert_not_called()

    def test_viewer_read_access_does_not_grant_report_permission(self):
        reader = self.create_user(is_active=True)
        role = self.create_role_with_permissions(["can_read_service_request"])
        self.attach_role_facility_organization_user(
            self.facility.default_internal_organization, reader, role
        )
        self.grant(reader)
        self.assertEqual(self.get().status_code, 403)
        self.assertEqual(self.post().status_code, 403)
        self.assertEqual(self.post(task="findings").status_code, 403)
        self.http.assert_not_called()

    def test_viewer_cookie_and_live_grant_required(self):
        with override_settings(CARE_IMAGING_TENANT_ID="synthetic-other"):
            self.assertEqual(self.get().status_code, 404)
        ViewerSession.objects.filter(external_id=self.session).update(
            revoked_at=timezone.now()
        )
        self.assertEqual(self.post().status_code, 403)
        self.grant(self.user)
        ViewerSession.objects.filter(external_id=self.session).update(
            expires_at=timezone.now()
        )
        self.assertEqual(self.get().status_code, 403)
        self.grant(self.user)
        self.client.cookies.clear()
        self.assertEqual(self.draft().status_code, 403)
        self.http.assert_not_called()

    def test_recheck_access_before_and_after_submission(self):
        def revoke(*args, **kwargs):
            ViewerSession.objects.filter(external_id=self.session).update(
                revoked_at=timezone.now()
            )
            return response(
                CAPABILITIES
                if args[1] == "GET"
                else {**ASSIGNMENT, "output": {"draft": NOTES}}
            )

        self.http.side_effect = revoke
        self.assertEqual(self.draft().status_code, 403)
        self.assertEqual(self.http.call_count, 1)
        self.grant(self.user)
        self.http.side_effect = (
            lambda *args, **kwargs: response(CAPABILITIES)
            if args[1] == "GET"
            else revoke(*args, **kwargs)
        )
        self.assertEqual(self.draft().status_code, 403)
        self.assertEqual(self.http.call_count, 3)

    def test_inactive_order_or_unsupported_modality_stops_before_disclosure(self):
        self.study.modality = "US"
        self.study.save()
        self.assertEqual(self.post().status_code, 400)
        self.order.status = "completed"
        self.order.save()
        self.assertEqual(self.draft().status_code, 403)
        self.http.assert_not_called()

    def test_forbidden_fields_consent_and_task_shape_are_strict(self):
        for changes in (
            {"consent": 1},
            {"consent": "yes"},
            {"consent": False},
            {"offset": -1},
            {"offset": "0"},
            {"offset": True},
            {"images": ["untrusted"]},
            {"url": "http://outside.invalid"},
            {"task": "draft", "notes": NOTES},
            {"task": "findings", "consent": False},
            {"task": "findings", "offset": False},
            {"task": "findings", "images": ["untrusted"]},
            {"task": "findings", "notes": NOTES},
            {"task": ["findings"]},
            {"task": "other"},
            {"provider": 1},
            {"max_images": 8},
            {"findings": True},
            {"alternatives": [ALTERNATIVE_CAPABILITIES]},
        ):
            with self.subTest(fields=list(changes)):
                self.assertEqual(self.post(**changes).status_code, 400)
        for raw in (
            '{"consent":false,' + json.dumps(self.payload)[1:],
            " " * (81 * 1024) + json.dumps(self.payload),
        ):
            self.assertEqual(
                self.client.post(
                    self.url, raw, content_type="application/json"
                ).status_code,
                400,
            )
        self.http.assert_not_called()
        self.retrieve.assert_not_called()

    def test_assignment_change_or_ineligible_image_never_submits(self):
        _, raw = self.receipt(1, burned="YES")
        self.http.side_effect = [response(CAPABILITIES) for _ in range(3)]
        self.retrieve.return_value = response(raw)
        self.assertEqual(self.post(model="other").status_code, 409)
        self.assertEqual(self.post(offset=1).status_code, 400)
        self.assertEqual(self.post().status_code, 400)
        self.assertEqual(self.retrieve.call_count, 1)
        self.assertTrue(all(c.args[1] == "GET" for c in self.http.call_args_list))

    def test_sanitized_service_failures_do_not_leak_messages_or_retry(self):
        for failure, status in (
            (response({"error": "untrusted text"}, 401), 503),
            (response({"error": "untrusted text"}, 402), 402),
            (response({"error": "untrusted text"}, 429), 429),
            (response({"error": "untrusted text"}, 503), 503),
            (requests.Timeout("untrusted text"), 504),
            (requests.ConnectionError("untrusted text"), 502),
        ):
            self.http.side_effect = [failure]
            result = self.get()
            self.assertEqual(result.status_code, status, result.data)
            self.assertNotIn(b"untrusted text", result.content)
            self.assertNotIn(b"synthetic-fixture", result.content)

    def policy(self, **modalities):
        return override_settings(
            CARE_IMAGING_AI_POLICY={
                "tenant_id": "synthetic-imaging-review",
                "modalities": modalities,
            }
        )

    def configure_policy_report(self):
        # This local processor has no separate provider for note formatting.
        local = {**NODULE_REPORT, "ct_task": "nodule_report"}
        processor = Mock(spec=list(local), **local)
        processor.side_effect = lambda sources: [
            {"sop_uid": uid, "findings": []} for uid, _ in sources
        ]
        self.enterContext(override_settings(CARE_IMAGING_CT_PROCESSORS=[processor]))
        self.study.modality = "CT"
        self.study.save()
        originals = [self.receipt(i) for i in range(2)]
        self.retrieve.side_effect = [response(raw) for _, raw in originals]
        return local, [row.sop_uid for row, _ in originals]

    def test_policy_local_only_needs_no_gateway_or_text_assignment(self):
        local, uids = self.configure_policy_report()
        with (
            self.policy(CT=[local]),
            override_settings(
                CARE_IMAGING_MEDISPEAK_URL="", CARE_IMAGING_MEDISPEAK_TOKEN=""
            ),
        ):
            result = self.get()
            self.assertEqual(result.status_code, 200, result.data)
            self.assertEqual(result.data["ct_task"], "nodule_report")
            self.assertTrue(result.data["volume"] and result.data["findings"])
            self.assertIs(result.data["can_draft"], False)
            self.assertIs(result.data["can_review"], False)
            self.assertNotIn("text_model", result.data)
            self.assertNotIn("text_provider", result.data)
            self.assertFalse(result.data.get("alternatives"))
            result = self.post(task="findings", **local)
            self.assertEqual(result.status_code, 200, result.data)
            self.assertEqual([f["sop_uid"] for f in result.data["frames"]], uids)
        self.http.assert_not_called()

    def test_policy_orders_choices_and_keeps_local_submission_offline(self):
        local, _ = self.configure_policy_report()
        notes = {**ALTERNATIVE, "tasks": ["draft"]}
        self.http.return_value = response(MULTI_MODEL)
        with self.policy(CT=[local, notes]):
            result = self.get()
            self.assertEqual(result.status_code, 200, result.data)
            self.assertEqual(result.data["model"], local["model"])
            self.assertIs(result.data["can_draft"], False)
            (choice,) = result.data["alternatives"]
            self.assertEqual(choice["model"], notes["model"])
            self.assertIs(choice["can_draft"], True)
            self.assertIs(choice["can_review"], False)
            self.assertIs(choice["findings"], False)
            self.http.reset_mock()
            self.assertEqual(self.post(task="findings", **local).status_code, 200)
            self.http.assert_not_called()
            self.http.side_effect = [
                response(MULTI_MODEL),
                output(ALTERNATIVE, draft=NOTES),
            ]
            self.assertEqual(self.draft(**ALTERNATIVE).status_code, 200)
            self.assertEqual(
                self.http.call_args.kwargs["json"],
                {**ALTERNATIVE, **inference_request(task="draft", notes=NOTES)},
            )

    def test_policy_requires_the_confirmed_source_and_task(self):
        processor = self.configure_nodule_report()
        local = {**NODULE_REPORT, "ct_task": "nodule_report"}
        self.receipt(0)
        self.receipt(1)
        with self.policy(CT=[local, {**ALTERNATIVE, "tasks": ["draft"]}]):
            denied = self.post(task="findings", **NODULE_REPORT)
            self.assertEqual(denied.status_code, 409)
            self.assertEqual(self.post(task="findings", **ALTERNATIVE).status_code, 409)
            self.assertEqual(self.post(**ALTERNATIVE).status_code, 409)
            self.assertEqual(self.draft(**ASSIGNMENT).status_code, 409)
        # A remote preview model has taken over the same display pair.
        self.http.side_effect = lambda *a, **kw: response(
            {**CAPABILITIES, **NODULE_REPORT}
        )
        remote = {**NODULE_REPORT, "tasks": ["findings"]}
        with self.policy(CT=[remote]), override_settings(CARE_IMAGING_CT_PROCESSORS=[]):
            self.assertEqual(self.post(task="findings", **local).status_code, 409)
        processor.assert_not_called()
        self.retrieve.assert_not_called()
        self.assertTrue(all(c.args[1] == "GET" for c in self.http.call_args_list))

    def test_policy_rechecks_both_permissions_before_releasing_a_preview(self):
        self.receipt(1)
        model = {**ASSIGNMENT, "tasks": ["findings", "review"]}
        self.http.side_effect = [
            response(CAPABILITIES),
            response(
                {**CAPABILITIES, "max_images": 0}
            ),  # Vision disabled after discovery.
        ]
        with self.policy(MR=[model]):
            result = self.get()
            self.assertTrue(result.data["findings"])
            self.assertIs(result.data["can_draft"], False)
            self.assertIs(result.data["can_review"], True)
            self.assertEqual(self.post(task="findings").status_code, 409)
        self.http.side_effect = lambda *a, **kw: response(CAPABILITIES)
        with self.policy(MR=[{**ASSIGNMENT, "tasks": ["draft"]}]):
            self.assertEqual(self.post(task="findings").status_code, 409)
        with self.policy(MR=[{**ALTERNATIVE, "tasks": ["draft"]}]):
            self.assertEqual(self.draft(**ALTERNATIVE).status_code, 409)
        self.retrieve.assert_not_called()
        self.assertTrue(all(c.args[1] == "GET" for c in self.http.call_args_list))

    def test_policy_missing_modality_and_malformed_settings_never_use_defaults(self):
        self.receipt(1)
        with self.policy(CT=[{**ASSIGNMENT, "tasks": ["findings"]}]):
            self.assertEqual(self.get().status_code, 404)
            self.assertEqual(self.post().status_code, 409)
        with self.policy(MR=[]):
            self.assertEqual(self.get().status_code, 404)
            self.assertEqual(self.draft().status_code, 409)
        with self.policy(MR=[{**ASSIGNMENT, "tasks": ["unknown"]}]):
            self.assertEqual(self.get().status_code, 503)
            self.assertEqual(self.post().status_code, 503)
        with override_settings(
            CARE_IMAGING_AI_POLICY={
                "tenant_id": "another-tenant",
                "modalities": {"MR": [{**ASSIGNMENT, "tasks": ["draft"]}]},
            }
        ):
            self.assertEqual(self.get().status_code, 503)
            self.assertEqual(self.post().status_code, 503)
        self.http.assert_not_called()
        self.retrieve.assert_not_called()

    def test_policy_gateway_outage_preserves_only_eligible_local_choices(self):
        local, _ = self.configure_policy_report()
        notes = {**ALTERNATIVE, "tasks": ["draft"]}
        self.http.side_effect = requests.Timeout
        with self.policy(CT=[notes, local]):
            result = self.get()
            self.assertEqual(result.status_code, 200, result.data)
            self.assertEqual(result.data["ct_task"], "nodule_report")
            self.assertEqual(result.data["alternatives"], [])
            self.assertEqual(self.draft(**ALTERNATIVE).status_code, 504)
        self.retrieve.assert_not_called()

    def test_policy_change_during_preparation_blocks_submission(self):
        policy = {
            "tenant_id": "synthetic-imaging-review",
            "modalities": {"MR": [{**ASSIGNMENT, "tasks": ["findings"]}]},
        }
        _, raw = self.receipt(1)
        self.http.return_value = response(CAPABILITIES)

        def revoke(*args, **kwargs):
            policy["modalities"]["MR"] = []
            return response(raw)

        self.retrieve.side_effect = revoke
        with override_settings(CARE_IMAGING_AI_POLICY=policy):
            self.assertEqual(self.post(task="findings").status_code, 409)
        self.http.assert_called_once()
        self.assertEqual(self.http.call_args.args[1], "GET")

    def test_order_advertises_only_workflows_for_linked_modalities(self):
        url = self.url.removesuffix("imaging-ai/") + "images/"
        self.assertEqual(self.client.get(url).data["assistant_modalities"], ["MR"])
        for config in (None, "", {"tenant_id": "wrong", "modalities": {"MR": REMOTE}}):
            with override_settings(CARE_IMAGING_AI_POLICY=config):
                result = self.client.get(url)
                self.assertEqual(result.status_code, 200)
                self.assertNotIn("assistant_modalities", result.data)
                self.assertEqual(len(result.data["studies"]), 1)
        with self.policy(CT=[DETECT]):
            self.assertNotIn("assistant_modalities", self.client.get(url).data)
        self.http.assert_not_called()
        self.retrieve.assert_not_called()

    def test_text_only_assignment_never_receives_a_preview(self):
        self.receipt(0)
        text = {**CAPABILITIES, "max_images": 0}
        self.http.side_effect = [
            response(text),
            response(text),
            response(text),
            response(text),
            output(ASSIGNMENT, draft=NOTES),
        ]
        option = self.get().data
        self.assertTrue(option["can_draft"])
        self.assertFalse(option["findings"] or option["can_review"])
        self.assertEqual(self.post(task="findings").status_code, 409)
        self.assertEqual(self.post().status_code, 409)
        self.assertEqual(self.draft().status_code, 200)
        body = self.http.call_args.kwargs["json"]
        self.assertNotIn("images", body)
        self.assertEqual(json.loads(body["input"]), {"notes": NOTES})
        self.retrieve.assert_not_called()

    def test_unset_policy_disables_requests_even_with_credentials(self):
        with override_settings(CARE_IMAGING_AI_POLICY=None):
            self.assertEqual(self.get().status_code, 404)
            self.assertEqual(self.draft().status_code, 409)
            self.assertEqual(self.post(task="findings").status_code, 409)
        self.http.assert_not_called()
        self.retrieve.assert_not_called()


class PreviewOutputTests(SimpleTestCase):
    def check_suggestions(self, *texts):
        from care_imaging.ai.tasks import validated_output

        frame = {"index": 1, "findings": [{"text": t, "box": []} for t in texts]}
        result = validated_output(
            {"frames": [frame]}, task="findings", modality="DX", images=["test"]
        )
        return [item["text"] for item in result["frames"][0]["findings"]]

    def test_filters_entire_unsupported_statement_without_altering_remaining_text(self):
        for omitted in (
            "No visible change.",
            "Normal.",
            "Left field.",
            "Right-sided marker.",
            "Recommend repeat.",
            "Ｒｉｇｈｔ region.",
            "Nothing unusual.",
        ):
            self.assertEqual(
                self.check_suggestions(omitted, "Synthetic marker."),
                ["Synthetic marker."],
            )

    def test_rejects_measurements_or_markup_in_preview_descriptions(self):
        for invalid in ("Marker 4 mm.", "Area 3 cm².", "20 HU.", "20%.", "<br>", "123"):
            with self.subTest(text=invalid), self.assertRaises(AssistantError):
                self.check_suggestions("Synthetic marker.", invalid)
