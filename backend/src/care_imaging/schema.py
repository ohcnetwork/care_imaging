"""Executable OpenAPI shapes for implemented clinical imaging endpoints."""

from rest_framework import serializers as s
from drf_spectacular.utils import extend_schema, extend_schema_view, OpenApiParameter


class PatientSummary(s.Serializer):
    id = s.UUIDField()
    name = s.CharField()
    gender = s.CharField()
    date_of_birth = s.DateField(allow_null=True)


class FacilitySummary(s.Serializer):
    id = s.UUIDField()
    name = s.CharField()


class Assignee(s.Serializer):
    id = s.UUIDField()
    name = s.CharField()


class StudySummary(s.Serializer):
    acquisition_completeness = s.CharField()
    orderless = s.BooleanField()
    reporting_supported = s.BooleanField()
    id = s.UUIDField()
    study_uid = s.CharField(max_length=64)
    availability = s.CharField()
    modality = s.CharField()
    description = s.CharField()
    series_count = s.IntegerField()
    instance_count = s.IntegerField()
    acquisition_date = s.CharField()
    patient = PatientSummary(allow_null=True)
    facility = FacilitySummary()
    created_at = s.DateTimeField(allow_null=True)
    updated_at = s.DateTimeField(allow_null=True)
    held = s.BooleanField()
    order_ids = s.ListField(child=s.UUIDField())


class ReportSummary(s.Serializer):
    id = s.UUIDField()
    status = s.CharField()
    conclusion = s.CharField(allow_null=True)
    revision = s.IntegerField()
    category = s.JSONField(allow_null=True)
    note = s.CharField(allow_null=True)
    supersedes = s.UUIDField(allow_null=True)


class OrderDetail(s.Serializer):
    protocol_configured = s.BooleanField()
    permissions = s.DictField(child=s.BooleanField())
    id = s.UUIDField()
    service_request_id = s.UUIDField()
    patient = PatientSummary()
    facility = FacilitySummary()
    encounter_id = s.UUIDField(allow_null=True)
    accession = s.CharField(max_length=16)
    procedure = s.CharField()
    modality = s.CharField(allow_blank=True)
    status = s.CharField()
    priority = s.CharField()
    scheduled_at = s.DateTimeField(allow_null=True)
    scheduled_end = s.DateTimeField(allow_null=True)
    station = s.CharField()
    assigned_to = Assignee(allow_null=True)
    studies = StudySummary(many=True)
    report = ReportSummary(allow_null=True)
    allowed_transitions = s.ListField(child=s.CharField())
    revision = s.IntegerField(min_value=1)
    notes = s.CharField()
    qc_approved_at = s.DateTimeField(allow_null=True)
    created_at = s.DateTimeField(allow_null=True)
    updated_at = s.DateTimeField(allow_null=True)


class TransitionInput(s.Serializer):
    status = s.CharField()
    reason = s.CharField(max_length=1000)
    revision = s.IntegerField(min_value=1)


class ScheduleInput(s.Serializer):
    scheduled_at = s.DateTimeField()
    scheduled_end = s.DateTimeField(required=False)
    station = s.CharField(max_length=64)
    revision = s.IntegerField(min_value=1)


class AssignInput(s.Serializer):
    user_id = s.UUIDField(allow_null=True)
    reason = s.CharField(max_length=1000)
    revision = s.IntegerField(min_value=1)


class QCInput(s.Serializer):
    approved = s.BooleanField()
    reason = s.CharField(max_length=1000)
    revision = s.IntegerField(min_value=1)


class ReasonInput(s.Serializer):
    reason = s.CharField(max_length=1000)


class CreateOrderInput(s.Serializer):
    service_request_id = s.UUIDField()


class IngestionInput(s.Serializer):
    service_request_id = s.UUIDField(
        required=False, help_text="Native CARE request; exclusive with legacy order_id"
    )
    file = s.FileField()
    order_id = s.UUIDField(required=False)
    facility_id = s.UUIDField(required=False)


class IngestionResult(s.Serializer):
    id = s.UUIDField()
    state = s.CharField()
    study_id = s.UUIDField(allow_null=True)
    case_id = s.UUIDField(allow_null=True, required=False)
    detail = s.CharField()
    byte_count = s.IntegerField(required=False)


class ReconciliationCase(s.Serializer):
    id = s.UUIDField()
    state = s.CharField()
    kind = s.CharField()
    reason = s.CharField()
    identifiers = s.JSONField()
    facility = FacilitySummary()
    study = StudySummary(allow_null=True)
    ingestion_id = s.UUIDField()
    created_at = s.DateTimeField(allow_null=True)
    resolution_reason = s.CharField()
    resolved_at = s.DateTimeField(allow_null=True)


class ResolveInput(ReasonInput):
    order_id = s.UUIDField(required=False)
    patient_id = s.UUIDField(required=False)


class ViewerSessionResult(s.Serializer):
    id = s.UUIDField()
    launch_path = s.CharField()
    expires_at = s.DateTimeField()
    dicomweb_root = s.CharField()


class ViewerSessionInput(s.Serializer):
    purpose = s.CharField(max_length=128, required=False)


class ReportLinkInput(s.Serializer):
    report_id = s.UUIDField()


class ReportLinkResult(s.Serializer):
    source_snapshot = s.JSONField(required=False, allow_null=True)
    report_status = s.CharField(required=False)
    report_revision = s.IntegerField(required=False)
    id = s.UUIDField()
    report_id = s.UUIDField()
    study_id = s.UUIDField()


class Hold(s.Serializer):
    id = s.UUIDField()
    reason = s.CharField(required=False)
    active = s.BooleanField()
    created_at = s.DateTimeField(required=False, allow_null=True)


class TenantSummary(s.Serializer):
    id = s.CharField()
    name = s.CharField()


class ArchiveSummary(s.Serializer):
    id = s.CharField()


class Capabilities(s.Serializer):
    manual_import = s.BooleanField()
    viewer = s.BooleanField()
    scheduling = s.BooleanField()
    reporting = s.BooleanField()
    retention = s.BooleanField()
    device_networking = s.BooleanField()
    supported_modalities = s.ListField(child=s.CharField())
    supported_transfer_syntaxes = s.ListField(child=s.CharField())
    clinical_validation = s.BooleanField()


class ConfigResult(s.Serializer):
    workflow_mode = s.ChoiceField(choices=["native", "legacy"])
    tenant = TenantSummary()
    archive = ArchiveSummary()
    facilities = FacilitySummary(many=True)
    capabilities = Capabilities()
    permissions = s.DictField(child=s.BooleanField())


class ArchiveHealth(s.Serializer):
    status = s.CharField()
    archive_id = s.CharField()
    version = s.CharField(required=False)
    pending_reconciliation = s.IntegerField(required=False)
    retained_uploads = s.IntegerField(required=False)
    purge_supported = s.BooleanField(required=False)


class DeviceSummary(s.Serializer):
    id = s.UUIDField()
    name = s.CharField(allow_null=True)
    modality = s.CharField()
    status = s.CharField()
    availability_status = s.CharField()
    facility = FacilitySummary()
    location = s.CharField(allow_null=True)
    networking_validated = s.BooleanField()


class AuditSummary(s.Serializer):
    id = s.UUIDField()
    action = s.CharField()
    resource_id = s.UUIDField(allow_null=True)
    outcome = s.CharField()
    timestamp = s.DateTimeField(allow_null=True)
    correlation_id = s.UUIDField()


def page_schema(name, item):
    return type(
        name, (s.Serializer,), {"count": s.IntegerField(), "results": item(many=True)}
    )


def annotate_views(namespace):
    limit = OpenApiParameter("limit", int, OpenApiParameter.QUERY)
    offset = OpenApiParameter("offset", int, OpenApiParameter.QUERY)
    filters = [
        OpenApiParameter(name, str, OpenApiParameter.QUERY)
        for name in (
            "facility",
            "status",
            "modality",
            "priority",
            "patient",
            "service_request",
            "search_text",
        )
    ]
    definitions = {
        "ConfigView": {"get": {"responses": ConfigResult}},
        "OrdersView": {
            "get": {
                "parameters": [limit, offset, *filters],
                "responses": page_schema("ImagingOrderPage", OrderDetail),
            },
            "post": {"request": CreateOrderInput, "responses": {201: OrderDetail}},
        },
        "OrderView": {"get": {"responses": OrderDetail}},
        "OrderTransitionView": {
            "post": {"request": TransitionInput, "responses": OrderDetail}
        },
        "OrderScheduleView": {
            "post": {"request": ScheduleInput, "responses": OrderDetail}
        },
        "OrderAssignView": {"post": {"request": AssignInput, "responses": OrderDetail}},
        "OrderQCView": {"post": {"request": QCInput, "responses": OrderDetail}},
        "StudiesView": {
            "get": {
                "parameters": [limit, offset, *filters],
                "responses": page_schema("ImagingStudyPage", StudySummary),
            }
        },
        "StudyView": {"get": {"responses": StudySummary}},
        "StudyFinalizeView": {
            "post": {"request": ReasonInput, "responses": StudySummary}
        },
        "StudyVisibilityView": {
            "post": {"request": ReasonInput, "responses": StudySummary}
        },
        "StudyHoldsView": {
            "get": {"responses": page_schema("ImagingHoldPage", Hold)},
            "post": {"request": ReasonInput, "responses": {201: Hold}},
        },
        "HoldReleaseView": {"post": {"request": ReasonInput, "responses": Hold}},
        "ReportStudyLinkView": {
            "get": {
                "responses": page_schema("ImagingReportStudyLinkPage", ReportLinkResult)
            },
            "post": {"request": ReportLinkInput, "responses": {201: ReportLinkResult}},
        },
        "IngestionsView": {
            "post": {
                "request": {"multipart/form-data": IngestionInput},
                "responses": {201: IngestionResult},
                "parameters": [
                    OpenApiParameter("Idempotency-Key", str, OpenApiParameter.HEADER)
                ],
            }
        },
        "IngestionView": {"get": {"responses": IngestionResult}},
        "IngestionRetryView": {"post": {"request": None, "responses": IngestionResult}},
        "ReconciliationView": {
            "get": {
                "parameters": [limit, offset, *filters],
                "responses": page_schema(
                    "ImagingReconciliationPage", ReconciliationCase
                ),
            }
        },
        "ReconciliationResolveView": {
            "post": {"request": ResolveInput, "responses": ReconciliationCase}
        },
        "ViewerSessionView": {
            "post": {
                "request": ViewerSessionInput,
                "responses": {201: ViewerSessionResult},
            }
        },
        "ViewerRevokeView": {"post": {"request": None, "responses": {204: None}}},
        "ArchiveHealthView": {
            "get": {"responses": {200: ArchiveHealth, 503: ArchiveHealth}}
        },
        "DevicesView": {
            "get": {
                "parameters": [limit, offset, *filters],
                "responses": page_schema("ImagingDevicePage", DeviceSummary),
            }
        },
        "ImagingAuditView": {
            "get": {
                "parameters": [limit, offset],
                "responses": page_schema("ImagingAuditPage", AuditSummary),
            }
        },
    }
    for name, operations in definitions.items():
        target = namespace.get(name)
        if target:
            extend_schema_view(
                **{
                    method: extend_schema(tags=["CARE Imaging"], **kwargs)
                    for method, kwargs in operations.items()
                }
            )(target)
