"""Optional CareAI image assistance and note formatting within a CARE viewer grant."""

from care.security.authorization import AuthorizationController
from drf_spectacular.utils import (
    OpenApiParameter,
    PolymorphicProxySerializer,
    extend_schema,
    extend_schema_field,
)
from rest_framework import serializers
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.parsers import JSONParser
from rest_framework.response import Response

from ..archive import Orthanc
from .contours import MAX_CONTOUR_POINTS
from ..domain import authorized_clinical_order
from ..models import SOPReceipt
from ..native import linked_studies, request_for
from .previews import preview
from ..profiles import SOP_CLASSES
from ..tenancy import archive_config, scoped
from ..viewer import validated_session
from ..views import ImagingAPIView, as_uuid
from .ct_processor import (
    CT_TASKS,
    KEY_IMAGE_ROLES,
    MAX_SLICES,
    MAX_SPACING_MM,
    CTProcessor,
)
from .medispeak import Medispeak
from .policy import available_options, confirmed_rule, policy_for
from .tasks import (
    MAX_ALTERNATIVES,
    MAX_DRAFT,
    MAX_FINDING_TEXT,
    MAX_FINDINGS,
    MAX_IMAGES,
    MAX_NOTES,
    QUALITY,
    REASONS,
    AssistantError,
    read_object,
    valid_name,
    valid_text,
)


class ImagingAssignment(serializers.Serializer):
    provider = serializers.CharField(max_length=128)
    model = serializers.CharField(max_length=128)


class ImagingModelCapabilities(ImagingAssignment):
    max_images = serializers.IntegerField(
        min_value=0,
        max_value=MAX_SLICES,
        help_text="Zero for text-only models. Up to eight previews, or the whole CT series for a volume processor.",
    )
    findings = serializers.BooleanField(
        help_text="Whether this assignment supports experimental findings for doctor review."
    )
    can_draft = serializers.BooleanField(
        help_text="Whether the deployment permits submitting notes to this assignment.",
    )
    can_review = serializers.BooleanField(
        help_text="Whether the deployment permits technical review of previews.",
    )
    volume = serializers.BooleanField(
        required=False,
        help_text="True only for a local CT volume processor. Submit findings once at offset zero.",
    )
    ct_task = serializers.ChoiceField(
        choices=CT_TASKS,
        required=False,
        help_text="Local CT operation.",
    )


class ImagingCapabilities(ImagingModelCapabilities):
    alternatives = serializers.ListField(
        child=ImagingModelCapabilities(),
        max_length=MAX_ALTERNATIVES,
        required=False,
        help_text="Additional assigned models. Each provider and model pair is unique, including the default.",
    )
    total = serializers.IntegerField(min_value=0)
    modality = serializers.ChoiceField(choices=list(SOP_CLASSES))


class ImagingAIInput(ImagingAssignment):
    session_id = serializers.UUIDField()
    consent = serializers.BooleanField(help_text="Must be explicitly true.")


class ImagingReviewInput(ImagingAIInput):
    task = serializers.ChoiceField(choices=["review"])
    offset = serializers.IntegerField(min_value=0, max_value=2147483647)


class ImagingFindingsInput(ImagingReviewInput):
    task = serializers.ChoiceField(choices=["findings"])
    ct_task = serializers.ChoiceField(
        choices=CT_TASKS,
        required=False,
        help_text="Echo the selected local CT operation to require that exact processor and prevent remote fallback.",
    )


class ImagingDraftInput(ImagingAIInput):
    task = serializers.ChoiceField(choices=["draft"])
    notes = serializers.CharField(max_length=MAX_NOTES, trim_whitespace=False)


class ImagingFrame(serializers.Serializer):
    index = serializers.IntegerField(min_value=1)
    series_uid = serializers.CharField(max_length=64)
    sop_uid = serializers.CharField(max_length=64)


class ImagingQuality(ImagingFrame):
    quality = serializers.ChoiceField(choices=QUALITY)
    reason = serializers.ChoiceField(choices=REASONS)


@extend_schema_field(
    {
        "type": "array",
        "items": {"type": "integer", "minimum": 0, "maximum": 1000},
        "maxItems": 4,
        "not": {"minItems": 1, "maxItems": 3},
    }
)
class FindingBox(serializers.ListField):
    """Empty or a nonempty rectangle, checked on the Medispeak response."""


@extend_schema_field(
    {
        "type": "array",
        "minItems": 3,
        "maxItems": MAX_CONTOUR_POINTS,
        "items": {
            "type": "array",
            "minItems": 2,
            "maxItems": 2,
            "items": {"type": "integer", "minimum": 0, "maximum": 1000},
        },
    }
)
class FindingContour(serializers.ListField):
    """Normalized [x, y] vertices of the selected CT region."""


class ImagingFinding(serializers.Serializer):
    text = serializers.CharField(
        min_length=1, max_length=MAX_FINDING_TEXT, help_text="One printable line."
    )
    box = FindingBox(
        help_text="Empty if unlocalized, otherwise [ymin, xmin, ymax, xmax] measured from the top left on a 0–1000 scale."
    )
    contour = FindingContour(
        required=False,
        help_text="Local segmentation or nodule report target only. One outline of [x, y] points inside the box, without a closing vertex.",
    )
    impression = serializers.CharField(
        min_length=1,
        max_length=MAX_FINDING_TEXT,
        required=False,
        help_text="Required on the local nodule report target only. One printable line for clinician review.",
    )


@extend_schema_field(
    {
        "type": "number",
        "minimum": 0,
        "exclusiveMinimum": True,
        "maximum": MAX_SPACING_MM,
    }
)
class SliceSpacing(serializers.FloatField):
    """Distance between consecutive CT images in millimetres."""


class ImagingVolumeKeyImage(serializers.Serializer):
    number = serializers.IntegerField(
        min_value=1,
        max_value=MAX_SLICES,
        help_text="One-based position in the CT stack, up to the total image count.",
    )
    spacing_mm = SliceSpacing()
    role = serializers.ChoiceField(choices=KEY_IMAGE_ROLES)


class ImagingFindingsFrame(ImagingFrame):
    findings = serializers.ListField(child=ImagingFinding(), max_length=MAX_FINDINGS)
    key_image = ImagingVolumeKeyImage(
        required=False,
        help_text="Local CT only. One target with findings and up to three context images without findings.",
    )


class ImagingReviewResult(ImagingAssignment):
    frames = serializers.ListField(
        child=ImagingQuality(), min_length=1, max_length=MAX_IMAGES
    )
    total = serializers.IntegerField(min_value=1)


class ImagingFindingsResult(ImagingReviewResult):
    frames = serializers.ListField(
        child=ImagingFindingsFrame(),
        min_length=1,
        max_length=MAX_SLICES,
        help_text="Up to eight frames per preview request, or up to 512 for one local CT volume.",
    )


class ImagingDraftResult(ImagingAssignment):
    draft = serializers.CharField(max_length=MAX_DRAFT)


def _input(data):
    if not isinstance(data, dict) or not isinstance(data.get("task"), str):
        raise ValidationError("Expected one imaging request")
    form_class = {
        "review": ImagingReviewInput,
        "findings": ImagingFindingsInput,
        "draft": ImagingDraftInput,
    }.get(data["task"])
    if form_class is None:
        raise ValidationError("Invalid imaging task")
    form = form_class(data=data)
    draft = data["task"] == "draft"
    # No implicit string conversion, truthy consent, extra routing fields or images.
    if (
        set(data) - set(form.fields)
        or not form.is_valid()
        or data["consent"] is not True
        or not isinstance(data["session_id"], str)
        or not valid_name(data["provider"])
        or not valid_name(data["model"])
        or (not draft and type(data["offset"]) is not int)
        or (draft and not valid_text(data["notes"], MAX_NOTES))
    ):
        raise ValidationError("Invalid imaging request or missing consent")
    return form.validated_data


def _study(request, resource_id, session_id):
    sr = request_for(request.user, resource_id)
    if not authorized_clinical_order(sr) or not AuthorizationController.call(
        "can_write_diagnostic_report", request.user, sr
    ):
        raise PermissionDenied(
            "An authorized imaging order and report write access are required"
        )
    session = validated_session(request, session_id)
    if not linked_studies(sr).filter(pk=session.study_id).exists():
        raise PermissionDenied("The viewed study does not belong to this order")
    if session.study.modality not in SOP_CLASSES:
        raise ValidationError("Unsupported study modality")
    return session.study


def _receipts(study):
    # Keep prior indices stable when later receipts arrive, even for unordered UIDs.
    return (
        scoped(SOPReceipt)
        .filter(
            archive_id=study.archive_id,
            study_uid=study.study_uid,
            ingest__study=study,
            verified_at__isnull=False,
        )
        .order_by("pk")
    )


def _process_ct(processor, receipts, total, data, check_access):
    if data["task"] != "findings" or data["offset"] != 0:
        raise ValidationError("Volume findings require a single request at offset zero")
    batch = list(receipts[: MAX_SLICES + 1])
    if len(batch) != total or len({row.series_uid for row in batch}) != 1:
        raise AssistantError(409)
    check_access()
    frames = processor.findings(Orthanc(archive_config()), batch)
    check_access()
    if list(receipts.values_list("pk", flat=True)[: MAX_SLICES + 1]) != [
        row.pk for row in batch
    ]:
        raise AssistantError(409)
    return Response({**processor.assignment, "frames": frames, "total": total})


class ImagingJSONParser(JSONParser):
    """Bound input before parsing and reject ambiguous, duplicate consent fields."""

    def parse(self, stream, media_type=None, parser_context=None):
        limit = 80 * 1024
        body = stream.read(limit + 1)
        if len(body) > limit:
            raise ValidationError("Imaging request exceeds the size limit")
        try:
            return read_object(body)
        except (ValueError, RecursionError):
            raise ValidationError("Invalid imaging request") from None


class NativeImagingAIView(ImagingAPIView):
    parser_classes = [ImagingJSONParser]

    @extend_schema(
        description="Check the deployment's default and permitted alternatives for an active viewer session. No pixels or notes are sent.",
        extensions={"x-session-cookie-required": True},
        parameters=[
            OpenApiParameter(
                "session_id", type={"type": "string", "format": "uuid"}, required=True
            )
        ],
        responses={200: ImagingCapabilities, 404: None},
    )
    def get(self, request, resource_id):
        query = request.query_params
        if set(query) != {"session_id"} or len(query.getlist("session_id")) != 1:
            raise ValidationError("Supply one viewer session")
        session_id = as_uuid(query["session_id"])
        study = _study(request, resource_id, session_id)
        policy = policy_for(study.modality)
        receipts = _receipts(study)
        total = receipts.count()
        choices = available_options(
            policy, CTProcessor.configured(), study, receipts, total
        )
        if not choices:
            raise NotFound()
        capabilities = {**choices[0], "alternatives": choices[1:]}
        return Response(
            {
                **capabilities,
                "total": total,
                "modality": study.modality,
            }
        )

    @extend_schema(
        description="Request technical quality review, experimental findings for doctor review or formatting of supplied notes. CARE checks the selected provider and model against current assignments and applies that model's limits. Requires explicit consent, the same viewer cookie and CARE report write permission. Makes no report changes.",
        extensions={"x-session-cookie-required": True},
        request=PolymorphicProxySerializer(
            component_name="ImagingAIRequest",
            serializers=[ImagingReviewInput, ImagingFindingsInput, ImagingDraftInput],
            resource_type_field_name=None,
        ),
        responses=PolymorphicProxySerializer(
            component_name="ImagingAIResult",
            serializers=[
                ImagingReviewResult,
                ImagingFindingsResult,
                ImagingDraftResult,
            ],
            resource_type_field_name=None,
        ),
    )
    def post(self, request, resource_id):
        if request.query_params:
            raise ValidationError("Invalid imaging request")
        data = _input(request.data)
        session_id = data["session_id"]
        study = _study(request, resource_id, session_id)
        assignment = {key: data[key] for key in ("provider", "model")}
        policy = policy_for(study.modality)
        selected = confirmed_rule(policy, data)

        def check_access():
            _study(request, resource_id, session_id)
            # A mounted policy may change while preparing images or running inference.
            if policy_for(study.modality) != policy:
                raise AssistantError(409)

        configured = CTProcessor.configured()
        local = next((p for p in configured if p.assignment == assignment), None)
        # A removed local operation cannot be submitted as a remote preview, or
        # vice versa, even if both destinations use the same display name.
        if "ct_task" in data and (local is None or local.ct_task != data["ct_task"]):
            raise AssistantError(409)
        if local is not None:
            receipts = _receipts(study)
            total = receipts.count()
            if "ct_task" not in selected or not CTProcessor.supported(
                study, receipts, total
            ):
                raise AssistantError(409)
            return _process_ct(
                local,
                receipts,
                total,
                data,
                check_access,
            )
        service = Medispeak()
        # confirmed_rule already checked this exact task. A model can lose
        # vision between discovery and submission and still accept text.
        capabilities = service.capabilities_for(**assignment)
        task = data["task"]
        if task != "draft" and not capabilities["max_images"]:
            raise AssistantError(409)
        if task in ("review", "findings"):
            receipts = _receipts(study)
            total = receipts.count()
            offset = data["offset"]
            if offset >= total:
                raise ValidationError("No verified images at this offset")
            batch = list(
                receipts[offset : min(offset + capabilities["max_images"], total)]
            )
            if not batch:
                raise AssistantError(409)
            archive = Orthanc(archive_config())
            payload = {
                "images": [preview(archive, row, study.modality) for row in batch],
                "modality": study.modality,
            }
        else:
            payload = {"notes": data["notes"]}

        # Re-resolve access before disclosure and after potentially slow inference.
        check_access()
        result = service.submit(assignment, task=task, **payload)
        check_access()
        if task in ("review", "findings"):
            result["total"] = total
            for frame, row in zip(result["frames"], batch, strict=True):
                frame["index"] += offset
                frame.update(series_uid=row.series_uid, sop_uid=row.sop_uid)
        return Response(result)
