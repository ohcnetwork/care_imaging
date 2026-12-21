"""Attach a displayed, single-frame illustration to a native CARE draft."""

from hashlib import sha256
from io import BytesIO

from botocore.exceptions import BotoCoreError, ClientError
from django.conf import settings
from django.db import transaction
from django.shortcuts import get_object_or_404
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema, extend_schema_field, inline_serializer
from PIL import Image
from rest_framework import serializers
from rest_framework.exceptions import APIException, PermissionDenied, ValidationError
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response

from care.emr.models import DiagnosticReport, FileUpload
from care.security.authorization import AuthorizationController

from .archive import Orthanc
from .domain import audit, authorized_clinical_order
from .ingestion import lock_study_transaction
from .models import SOPReceipt
from .native import request_for
from .presentation import parse_presentation
from .reporting import native_sources, validate_native_source
from .tenancy import archive_config, assistant_configured, scoped
from .viewer import validated_session
from .views import ImagingAPIView

MAX_BYTES = min(5, settings.MAX_FILE_UPLOAD_SIZE) * 1024 * 1024
MAX_SIDE = 4096


@extend_schema_field(OpenApiTypes.BINARY)
class PNGUpload(serializers.FileField):
    """Multipart file contents, never a URL to fetch."""


class NativeKeyImage(serializers.Serializer):
    session_id = serializers.UUIDField()
    report_id = serializers.UUIDField()
    series_uid = serializers.CharField(max_length=64)
    sop_uid = serializers.CharField(max_length=64)
    name = serializers.CharField(max_length=160)
    image = PNGUpload(required=not assistant_configured())
    if assistant_configured():
        from .ai.contours import MAX_CONTOUR_BYTES

        suggested_regions = serializers.CharField(
            required=False,
            max_length=256,
            help_text=(
                "Instead of a captured PNG, render a CareAI figure from this source. "
                "JSON array of up to three [top, left, bottom, right] boxes in "
                "thousandths of the source image. An empty array adds no marks."
            ),
        )
        suggested_contour = serializers.CharField(
            required=False,
            max_length=MAX_CONTOUR_BYTES,
            trim_whitespace=False,
            help_text="CT only. JSON array of 3–256 normalized [x, y] points inside the single suggested region. Up to 4096 UTF-8 bytes.",
        )
    presentation = serializers.CharField(required=False, max_length=65536)
    include_measurements = serializers.BooleanField(required=False, default=False)


def clean_png(upload):
    """Only retain decoded pixels, excluding metadata, animation and trailing data."""
    if upload.content_type != "image/png" or upload.size > MAX_BYTES:
        raise ValidationError("Upload a PNG within the file size limit")
    result = BytesIO()
    try:
        with Image.open(upload, formats=["PNG"]) as image:
            if max(image.size) > MAX_SIDE or image.n_frames != 1:
                raise ValidationError("Use a single PNG up to 4096 × 4096 pixels")
            image.verify()
        upload.seek(0)
        with Image.open(upload, formats=["PNG"]) as image:
            pixels = image.convert("RGBA")
            pixels.info.clear()
            pixels.save(result, "PNG")
    except (Image.DecompressionBombError, OSError, SyntaxError, ValueError) as error:
        raise ValidationError("Invalid PNG image") from error
    if result.tell() > MAX_BYTES:
        raise ValidationError("Encoded PNG exceeds the file size limit")
    result.seek(0)
    return result


class NativeKeyImageView(ImagingAPIView):
    parser_classes = [MultiPartParser]

    @extend_schema(
        request=NativeKeyImage,
        responses={
            201: inline_serializer(
                "NativeKeyImageResult",
                fields={
                    "id": serializers.UUIDField(),
                    "report_id": serializers.UUIDField(),
                },
            )
        },
    )
    @transaction.atomic
    def post(self, request, resource_id):
        sr = request_for(request.user, resource_id)
        if not AuthorizationController.call(
            "can_write_diagnostic_report", request.user, sr
        ):
            raise PermissionDenied("CARE report write permission is required")
        if not authorized_clinical_order(sr):
            raise ValidationError("An active imaging order is required")

        if int(request.META.get("CONTENT_LENGTH") or 0) > MAX_BYTES + 65536:
            raise ValidationError("Key image upload exceeds the file size limit")
        form = NativeKeyImage(data=request.data)
        if set(request.data) - set(form.fields) or any(
            len(request.data.getlist(key)) != 1 for key in request.data
        ):
            raise ValidationError("Supply one key image and its source identifiers")
        form.is_valid(raise_exception=True)
        data = form.validated_data
        if "suggested_contour" in data and "suggested_regions" not in data:
            raise ValidationError("A suggested contour requires one suggested region")

        # Follow the same report → study lock order as CARE finalization.
        report = get_object_or_404(
            DiagnosticReport.objects.select_for_update(),
            external_id=data["report_id"],
            service_request=sr,
            patient=sr.patient,
            encounter=sr.encounter,
            facility=sr.facility,
        )
        if report.status != "preliminary":
            raise ValidationError("Only a preliminary report accepts key images")
        session = validated_session(request, data["session_id"])
        lock_study_transaction(session.study.study_uid)
        source = next(
            (s for s in native_sources(report) if s.study_id == session.study_id), None
        )
        if source is None:
            raise PermissionDenied("The viewed study does not belong to this order")
        validate_native_source(report, source)
        receipt = get_object_or_404(
            scoped(SOPReceipt),
            archive_id=session.archive_id,
            study_uid=source.study.study_uid,
            series_uid=data["series_uid"],
            sop_uid=data["sop_uid"],
            verified_at__isnull=False,
        )
        state = {}
        if "suggested_regions" in data:
            if (
                "image" in data
                or "presentation" in data
                or data["include_measurements"]
            ):
                raise ValidationError("Supply either a capture or suggested regions")
            from .ai.policy import policy_for
            from .ai.previews import suggested_figure

            rules = policy_for(source.study.modality)
            if not any(
                "ct_task" in rule or "findings" in rule["tasks"] for rule in rules
            ):
                raise PermissionDenied("Suggested images are disabled for this study")
            content, view = suggested_figure(
                Orthanc(archive_config()),
                receipt,
                source.study.modality,
                data["suggested_regions"],
                data.get("suggested_contour"),
            )
            validated_session(request, data["session_id"])
            state.update(presentation=view, include_measurements=False, suggested=True)
        elif "image" in data:
            content = clean_png(data["image"])
        else:
            raise ValidationError("Missing image")
        if "presentation" in data:
            state["presentation"] = parse_presentation(
                data["presentation"], source.study.modality
            )
            state["include_measurements"] = data["include_measurements"]
        elif data["include_measurements"]:
            raise ValidationError("Missing measurement data")
        attachment = FileUpload.objects.create(
            file_type="diagnostic_report",
            file_category="unspecified",
            associating_id=str(report.external_id),
            name=data["name"],
            internal_name="key-image.png",
            meta={
                "mime_type": "image/png",
                "care_imaging": {
                    **state,
                    "receipt_id": str(receipt.external_id),
                    "study_id": str(source.study.external_id),
                    "sha256": sha256(content.getbuffer()).hexdigest(),
                },
            },
            created_by=request.user,
            updated_by=request.user,
            upload_completed=True,
        )
        result = {
            "id": str(attachment.external_id),
            "report_id": str(report.external_id),
        }
        audit(request.user, "native.key_image_attached", attachment, detail=result)
        try:
            attachment.files_manager.put_object(
                attachment, content, ContentType="image/png"
            )
        except (BotoCoreError, ClientError, OSError) as error:
            failure = APIException("Unable to store the report image")
            failure.status_code = 503
            raise failure from error
        return Response(result, status=201)
