"""Explicit schemas for the implemented private device protocol."""

from drf_spectacular.extensions import OpenApiAuthenticationExtension
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_view
from rest_framework import serializers as s


class ImagingDeviceAuthenticationScheme(OpenApiAuthenticationExtension):
    target_class = "care_imaging.edge.EdgeAuthentication"
    name = "imagingDevice"

    def get_security_definition(self, auto_schema):
        return {
            "type": "apiKey",
            "in": "header",
            "name": "Authorization",
            "description": "ImagingDevice <credential UUID>.<one-time secret>; deployment/facility/station/expiry bound. Raw peer CIDR is the immediate TCP peer, not a forwarded client header.",
        }


class CredentialRequest(s.Serializer):
    station_aet = s.CharField(max_length=16)
    location_ids = s.ListField(
        child=s.UUIDField(),
        min_length=1,
        max_length=32,
        help_text="Explicit authorized CARE locations for native worklist scope",
    )
    timezone = s.CharField(default="UTC", max_length=64)
    allowed_cidrs = s.ListField(child=s.CharField(), min_length=1, max_length=16)
    expires_in_hours = s.IntegerField(default=24, min_value=1, max_value=720)


class CredentialIssued(s.Serializer):
    id = s.UUIDField()
    token = s.CharField(
        help_text="Returned only at issuance. Store privately; never log or place in URLs."
    )
    expires_at = s.DateTimeField()
    station_aet = s.CharField()


class CredentialRevoked(s.Serializer):
    id = s.UUIDField()
    revoked = s.BooleanField()


class AccessionIssuer(s.Serializer):
    LocalNamespaceEntityID = s.CharField(max_length=64)


class ScheduledStep(s.Serializer):
    ScheduledStationAETitle = s.CharField(max_length=16)
    Modality = s.CharField(max_length=16)
    ScheduledProcedureStepID = s.CharField(max_length=16)
    ScheduledProcedureStepStartDate = s.CharField(max_length=8)
    ScheduledProcedureStepStartTime = s.CharField(max_length=6)
    ScheduledProcedureStepDescription = s.CharField(max_length=64)


class WorklistTags(s.Serializer):
    SpecificCharacterSet = s.CharField()
    PatientID = s.CharField()
    IssuerOfPatientID = s.CharField(allow_blank=True)
    PatientName = s.CharField(max_length=64)
    AccessionNumber = s.CharField(max_length=16)
    IssuerOfAccessionNumberSequence = AccessionIssuer(many=True)
    RequestedProcedureID = s.CharField(max_length=16)
    RequestedProcedureDescription = s.CharField(max_length=64)
    RequestedProcedurePriority = s.ChoiceField(choices=["HIGH", "MEDIUM"])
    TimezoneOffsetFromUTC = s.CharField(max_length=5)
    StudyInstanceUID = s.CharField(max_length=64)
    ScheduledProcedureStepSequence = ScheduledStep(many=True)


class WorklistRow(s.Serializer):
    id = s.UUIDField()
    service_request_id = s.UUIDField()
    order_id = s.UUIDField(required=False, help_text="Legacy profile only")
    priority = s.CharField()
    revision = s.CharField(
        help_text="Native ServiceRequest modified_date ISO timestamp; legacy profile uses integer revision"
    )
    tags = WorklistTags()


class WorklistSnapshot(s.Serializer):
    tenant_id = s.CharField()
    facility_id = s.UUIDField()
    station_aet = s.CharField()
    issued_at = s.DateTimeField()
    expires_at = s.DateTimeField()
    timezone = s.CharField()
    results = WorklistRow(many=True)


class EdgeUpload(s.Serializer):
    file = s.FileField()
    service_request_id = s.UUIDField(
        required=False, help_text="Required in the default native profile"
    )
    step_id = s.UUIDField(required=False, help_text="Legacy profile only")


class CustodyReceipt(s.Serializer):
    id = s.UUIDField()
    archive_id = s.CharField()
    sha256 = s.CharField(min_length=64, max_length=64)
    byte_count = s.IntegerField(min_value=1)
    verified_at = s.DateTimeField()


class EdgeIngestionResult(s.Serializer):
    ingestion_id = s.UUIDField()
    state = s.CharField()
    study_id = s.UUIDField(allow_null=True)
    receipt = CustodyReceipt(allow_null=True)
    retryable = s.BooleanField()


class EdgeStatusRequest(s.Serializer):
    queue_count = s.IntegerField(min_value=0, max_value=100000)
    queue_bytes = s.IntegerField(min_value=0, max_value=2**50)
    disk_free_bytes = s.IntegerField(min_value=0, max_value=2**50)
    oldest_queue_age_seconds = s.IntegerField(min_value=0, max_value=365 * 86400)
    transfer_failures = s.IntegerField(min_value=0, max_value=10**9)
    software_version = s.CharField(max_length=64)


class Accepted(s.Serializer):
    accepted = s.BooleanField()


class MppsRequest(s.Serializer):
    step_id = s.UUIDField()
    mpps_uid = s.CharField(max_length=64)
    status = s.ChoiceField(choices=["IN PROGRESS", "COMPLETED", "DISCONTINUED"])


class MppsAccepted(Accepted):
    duplicate = s.BooleanField()


def annotate_edge_views(module):
    shapes = [
        ("DeviceCredentialsView", "post", CredentialRequest, {201: CredentialIssued}),
        ("RevokeCredentialView", "post", None, {200: CredentialRevoked}),
        ("EdgeWorklistView", "get", None, {200: WorklistSnapshot}),
        ("EdgeIngestionsView", "post", EdgeUpload, {201: EdgeIngestionResult}),
        ("EdgeReceiptView", "get", None, {200: EdgeIngestionResult}),
        ("EdgeStatusView", "post", EdgeStatusRequest, {200: Accepted}),
        ("EdgeMppsView", "post", MppsRequest, {200: MppsAccepted}),
    ]
    for name, method, request, response in shapes:
        cls = getattr(module, name)
        parameters = (
            [
                OpenApiParameter(
                    "Idempotency-Key",
                    str,
                    OpenApiParameter.HEADER,
                    required=True,
                    description="64 lowercase hexadecimal characters; scoped to this credential and tenant.",
                )
            ]
            if name == "EdgeIngestionsView"
            else []
        )
        extend_schema_view(
            **{
                method: extend_schema(
                    request=request, responses=response, parameters=parameters
                )
            }
        )(cls)
