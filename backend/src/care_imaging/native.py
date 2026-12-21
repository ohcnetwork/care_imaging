"""Technical image associations around CARE's authoritative clinical resources."""

import secrets
from datetime import timedelta
from zoneinfo import ZoneInfo

from care.emr.models import FacilityLocation, Procedure, ServiceRequest
from care.facility.models.facility import Facility
from care.security.authorization import AuthorizationController
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema, inline_serializer
from rest_framework import serializers
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.response import Response

from .domain import audit, authorized_clinical_order
from .models import ImagingStudy, NativeRequest, OrderStudyLink, StudyClinicalLink
from .permissions import require_facility, require_service, service_allowed
from .protocols import configured_modality, require_protocol
from .serialization import study_summary
from .tenancy import (
    ConfigurationUnavailable,
    assistant_configured,
    scoped,
    setting,
    tenant_id,
)
from .views import ImagingAPIView, as_uuid, page


def imaging_request(sr):
    return sr.category == "imaging" or bool(
        sr.activity_definition_id and sr.activity_definition.classification == "imaging"
    )


def request_for(user, resource_id, *, importing=False):
    sr = get_object_or_404(
        ServiceRequest.objects.select_related(
            "patient", "encounter", "facility", "activity_definition"
        ),
        external_id=as_uuid(resource_id),
    )
    if not imaging_request(sr):
        raise NotFound("This clinical request is not an imaging request")
    require_service(user, sr)
    if importing:
        require_facility(user, sr.facility, "can_import_imaging")
        if not authorized_clinical_order(sr):
            raise ValidationError("Clinical imaging request is no longer authorized")
        require_protocol(sr)
        if not setting("CARE_IMAGING_PATIENT_ID_ISSUER"):
            raise ValidationError(
                "A trusted patient identifier issuer must be configured"
            )
    return sr


def binding_for(sr):
    with transaction.atomic():
        current = scoped(NativeRequest).filter(service_request=sr).first()
        if current:
            return current
        # Serialize identifier allocation with native clinical changes.
        ServiceRequest.objects.select_for_update().get(pk=sr.pk)
        current = scoped(NativeRequest).filter(service_request=sr).first()
        if current:
            return current
        accession = secrets.token_hex(8).upper()
        while scoped(NativeRequest).filter(accession=accession).exists():
            accession = secrets.token_hex(8).upper()
        return NativeRequest.objects.create(
            service_request=sr,
            accession=accession,
            study_uid="2.25." + str(sr.external_id.int),
        )


def procedure_readable(user, sr):
    return bool(
        sr.encounter_id
        and (
            AuthorizationController.call("can_view_clinical_data", user, sr.patient)
            or AuthorizationController.call(
                "can_view_encounter_clinical_data", user, sr.encounter
            )
        )
    )


def procedure_writable(user, sr):
    return bool(
        procedure_readable(user, sr)
        and AuthorizationController.call(
            "can_update_encounter_clinical_data", user, sr.encounter
        )
    )


def linked_studies(sr):
    identifiers = set(
        scoped(StudyClinicalLink)
        .filter(service_request=sr)
        .values_list("study_id", flat=True)
    )
    identifiers.update(
        scoped(OrderStudyLink)
        .filter(order__service_request=sr)
        .values_list("study_id", flat=True)
    )
    return scoped(ImagingStudy).filter(
        pk__in=identifiers, patient=sr.patient, facility=sr.facility
    )


def request_summary(sr):
    return {
        "id": str(sr.external_id),
        "title": sr.title,
        "status": sr.status,
        "intent": sr.intent,
        "priority": sr.priority,
        "patient": {"id": str(sr.patient.external_id), "name": sr.patient.name},
        "facility": {"id": str(sr.facility.external_id), "name": sr.facility.name},
        "encounter_id": str(sr.encounter.external_id) if sr.encounter_id else None,
    }


IMAGE_SCHEMA = inline_serializer(
    "NativeRequestImages",
    fields={
        "service_request": serializers.DictField(),
        "studies": serializers.ListField(child=serializers.DictField()),
        "procedures": serializers.ListField(child=serializers.DictField()),
        "associations": serializers.ListField(child=serializers.DictField()),
        "permissions": serializers.DictField(),
        "assistant_modalities": serializers.ListField(
            child=serializers.CharField(), required=False
        ),
    },
)


def _assistant_options(studies):
    """Discovery is a local hint. Invalid or absent AI must never block reading."""
    if not assistant_configured():
        return {}
    from .ai.policy import workflows

    try:
        configured = workflows()
    except ConfigurationUnavailable:
        return {}
    eligible = sorted({s.modality for s in studies if configured.get(s.modality)})
    return {"assistant_modalities": eligible} if eligible else {}


class NativeRequestImagesView(ImagingAPIView):
    @extend_schema(responses=IMAGE_SCHEMA)
    def get(self, request, resource_id):
        sr = request_for(request.user, resource_id)
        studies = list(linked_studies(sr))
        procedures = []
        if procedure_readable(request.user, sr):
            procedures = [
                {
                    "id": str(p.external_id),
                    "status": p.status,
                    "code": p.code,
                    "occurrence": p.occurrence,
                    "encounter": str(p.encounter.external_id),
                    "is_primary_source": p.is_primary_source,
                }
                for p in Procedure.objects.filter(
                    patient=sr.patient, encounter=sr.encounter
                )
                .exclude(status="entered_in_error")
                .select_related("encounter")[:100]
            ]
        associations = [
            {
                "study_id": str(link.study.external_id),
                "procedure_id": str(link.procedure.external_id)
                if link.procedure_id and procedure_readable(request.user, sr)
                else None,
            }
            for link in scoped(StudyClinicalLink)
            .filter(service_request=sr, study__in=studies)
            .select_related("study", "procedure")
        ]
        return Response(
            {
                **_assistant_options(studies),
                "service_request": request_summary(sr),
                "studies": [study_summary(s) for s in studies],
                "procedures": procedures,
                "associations": associations,
                "permissions": {
                    "can_associate_procedure": procedure_writable(request.user, sr)
                },
            }
        )


class NativeProcedureAssociationView(ImagingAPIView):
    @extend_schema(
        request=inline_serializer(
            "NativeProcedureAssociation",
            fields={
                "procedure_id": serializers.UUIDField(),
                "reason": serializers.CharField(required=False),
            },
        ),
        responses=inline_serializer(
            "NativeProcedureAssociationResult",
            fields={
                "study_id": serializers.UUIDField(),
                "procedure_id": serializers.UUIDField(),
            },
        ),
    )
    @transaction.atomic
    def post(self, request, resource_id, study_id):
        sr = request_for(request.user, resource_id)
        if not procedure_writable(request.user, sr):
            raise PermissionDenied(
                "CARE encounter clinical write permission is required"
            )
        study = get_object_or_404(linked_studies(sr), external_id=as_uuid(study_id))
        procedure = get_object_or_404(
            Procedure.objects.select_related("encounter"),
            external_id=as_uuid(request.data.get("procedure_id")),
        )
        if procedure.status == "entered_in_error":
            raise ValidationError("Procedure is entered in error")
        if (
            procedure.patient_id != sr.patient_id
            or procedure.encounter_id != sr.encounter_id
            or procedure.encounter.facility_id != sr.facility_id
        ):
            raise ValidationError(
                "Procedure must belong to the same patient and encounter"
            )
        from .ingestion import lock_study_transaction

        lock_study_transaction(study.study_uid)
        link, _ = StudyClinicalLink.objects.get_or_create(
            service_request=sr, study=study
        )
        link.procedure = procedure
        link.reason = str(
            request.data.get("reason", "Native CARE procedure association")
        )[:4096]
        link.updated_by = request.user
        link.save()
        audit(request.user, "native.procedure_associated", link)
        return Response(
            {
                "study_id": str(study.external_id),
                "procedure_id": str(procedure.external_id),
            }
        )


def location_requests(user, facility, location):
    if location.facility_id != facility.pk or not AuthorizationController.call(
        "can_list_location_service_request", user, location
    ):
        raise PermissionDenied("Authorized CARE location access is required")
    query = (
        ServiceRequest.objects.filter(
            facility=facility,
            locations__overlap=[location.pk],
            status="active",
            intent="order",
            do_not_perform=False,
        )
        .select_related("patient", "encounter", "facility", "activity_definition")
        .order_by("created_date", "id")
    )
    if query.count() > 500:
        raise ValidationError(
            "CARE location worklist exceeds the supported capacity; narrow its scope"
        )
    return [
        sr
        for sr in query
        if authorized_clinical_order(sr) and service_allowed(user, sr)
    ]


class NativeWorklistView(ImagingAPIView):
    @extend_schema(
        parameters=[
            OpenApiParameter("facility", str, required=True),
            OpenApiParameter("location", str, required=True),
        ],
        responses=inline_serializer(
            "NativeServiceRequestWorklist",
            fields={
                "count": serializers.IntegerField(),
                "results": serializers.ListField(child=serializers.DictField()),
            },
        ),
    )
    def get(self, request):
        facility = get_object_or_404(
            Facility, external_id=as_uuid(request.query_params.get("facility"))
        )
        location = get_object_or_404(
            FacilityLocation, external_id=as_uuid(request.query_params.get("location"))
        )
        rows = location_requests(request.user, facility, location)
        ranks = {"stat": 0, "asap": 1, "urgent": 2, "routine": 3}
        rows.sort(key=lambda sr: (ranks.get(sr.priority, 4), sr.created_date))
        return Response(page(request, [request_summary(sr) for sr in rows]))


def edge_request(credential, resource_id):
    sr = request_for(credential.created_by, resource_id, importing=True)
    ids = credential.meta.get("native_location_ids", [])
    locations = FacilityLocation.objects.filter(
        facility=credential.facility, external_id__in=ids
    )
    if sr.facility_id != credential.facility_id or not any(
        location.pk in sr.locations
        and AuthorizationController.call(
            "can_list_location_service_request", credential.created_by, location
        )
        for location in locations
    ):
        raise PermissionDenied("Request is outside the enrolled CARE location scope")
    return sr


def edge_worklist(credential):
    issuer = str(setting("CARE_IMAGING_PATIENT_ID_ISSUER", ""))
    if not issuer:
        raise ValidationError("A trusted patient identifier issuer is required")
    ids = credential.meta.get("native_location_ids", [])
    if not ids:
        raise PermissionDenied("Enrol explicit authorized CARE locations first")
    rows, seen = [], set()
    for location in FacilityLocation.objects.filter(
        facility=credential.facility, external_id__in=ids
    ):
        for sr in location_requests(
            credential.created_by, credential.facility, location
        ):
            if sr.pk in seen:
                continue
            modality = configured_modality(sr)
            if not modality:
                continue
            seen.add(sr.pk)
            binding = binding_for(sr)
            when = (sr.occurance or timezone.now()).astimezone(
                ZoneInfo(credential.timezone_name)
            )
            rows.append(
                {
                    "id": str(sr.external_id),
                    "service_request_id": str(sr.external_id),
                    "revision": sr.modified_date.isoformat(),
                    "priority": sr.priority,
                    "tags": {
                        "SpecificCharacterSet": "ISO_IR 192",
                        "PatientID": str(sr.patient.external_id),
                        "IssuerOfPatientID": issuer,
                        "PatientName": sr.patient.name[:64],
                        "AccessionNumber": binding.accession,
                        "IssuerOfAccessionNumberSequence": [
                            {"LocalNamespaceEntityID": "CARE"}
                        ],
                        "RequestedProcedurePriority": "HIGH"
                        if sr.priority in {"stat", "asap", "urgent"}
                        else "MEDIUM",
                        "TimezoneOffsetFromUTC": when.strftime("%z"),
                        "RequestedProcedureID": sr.external_id.hex[:16],
                        "RequestedProcedureDescription": sr.title[:64],
                        "StudyInstanceUID": binding.study_uid,
                        "ScheduledProcedureStepSequence": [
                            {
                                "ScheduledStationAETitle": credential.station_aet,
                                "Modality": modality,
                                "ScheduledProcedureStepID": sr.external_id.hex[:16],
                                "ScheduledProcedureStepDescription": sr.title[:64],
                                "ScheduledProcedureStepStartDate": when.strftime(
                                    "%Y%m%d"
                                ),
                                "ScheduledProcedureStepStartTime": when.strftime(
                                    "%H%M%S"
                                ),
                            }
                        ],
                    },
                }
            )
    ranks = {"stat": 0, "asap": 1, "urgent": 2, "routine": 3}
    rows.sort(key=lambda row: (ranks.get(row["priority"], 4), row["id"]))
    now = timezone.now()
    return {
        "tenant_id": tenant_id(),
        "facility_id": str(credential.facility.external_id),
        "station_aet": credential.station_aet,
        "issued_at": now,
        "expires_at": now + timedelta(minutes=5),
        "timezone": credential.timezone_name,
        "results": rows,
    }
