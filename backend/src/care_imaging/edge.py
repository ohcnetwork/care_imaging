"""Narrow plugin-owned device protocol; host APIs and identity are not invented."""

import hashlib
import ipaddress
import re
import secrets
import sys
from datetime import timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from care.emr.models.device import Device
from care.emr.models.location import FacilityLocation
from care.security.authorization.base import AuthorizationController
from django.db import connection, transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from pydicom.uid import UID
from rest_framework.authentication import BaseAuthentication, get_authorization_header
from rest_framework.exceptions import (
    AuthenticationFailed,
    PermissionDenied,
    ValidationError,
)
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .domain import audit, authorized_clinical_order
from .edge_models import EdgeCredential, EdgeIngestion, EdgeMppsEvent
from .edge_schema import annotate_edge_views
from .ingestion import ingest_file
from .models import ProcedureStep, SOPReceipt
from .permissions import require_facility
from .tenancy import scoped, setting, tenant_id
from .views import ImagingAPIView, as_uuid


def legacy_workflow_enabled():
    return str(setting("CARE_IMAGING_LEGACY_WORKFLOW_ENABLED", False)).lower() == "true"


def token_hash(external_id, value):
    return hashlib.sha256(f"{external_id}:{value}".encode()).hexdigest()


class EdgeAuthentication(BaseAuthentication):
    def authenticate_header(self, request):
        return "ImagingDevice"

    def authenticate(self, request):
        tenant_id()
        try:
            scheme, value = (
                get_authorization_header(request).decode("ascii").split(" ", 1)
            )
            external, secret = value.split(".", 1)
        except (ValueError, UnicodeDecodeError):
            raise AuthenticationFailed(
                "A scoped imaging device credential is required"
            ) from None
        if scheme != "ImagingDevice" or len(secret) > 128:
            raise AuthenticationFailed("A scoped imaging device credential is required")
        credential = (
            scoped(EdgeCredential)
            .select_related("created_by", "device", "facility")
            .filter(external_id=as_uuid(external))
            .first()
        )
        if credential is None or not secrets.compare_digest(
            credential.token_hash, token_hash(credential.external_id, secret)
        ):
            raise AuthenticationFailed("Invalid imaging device credential")
        if (
            credential.revoked_at
            or credential.expires_at <= timezone.now()
            or not credential.created_by_id
            or not credential.created_by.is_active
        ):
            raise AuthenticationFailed(
                "Imaging device credential is expired or revoked"
            )
        try:
            peer = ipaddress.ip_address(request.META.get("REMOTE_ADDR", ""))
            allowed = any(
                peer in ipaddress.ip_network(cidr) for cidr in credential.allowed_cidrs
            )
        except ValueError:
            allowed = False
        if not allowed:
            raise AuthenticationFailed("Device network is not allowed")
        if (
            credential.device.deleted
            or credential.device.status != "active"
            or credential.device.availability_status != "available"
        ):
            raise AuthenticationFailed("Device is inactive or unavailable")
        if credential.device.facility_id != credential.facility_id:
            raise AuthenticationFailed(
                "Device facility binding changed; re-enrol the device"
            )
        require_facility(
            credential.created_by, credential.facility, "can_import_imaging"
        )
        for header in ("X-Care-Imaging-Tenant", "X-Archive-URL", "X-Imaging-Upstream"):
            if request.headers.get(header):
                raise PermissionDenied(
                    "Client archive routing selectors are not accepted"
                )
        scoped(EdgeCredential).filter(pk=credential.pk).update(
            last_seen_at=timezone.now()
        )
        return credential.created_by, credential


class EdgeAPIView(APIView):
    authentication_classes = (EdgeAuthentication,)
    permission_classes = (IsAuthenticated,)


class DeviceCredentialsView(ImagingAPIView):
    def post(self, request, resource_id):
        device = get_object_or_404(Device, external_id=resource_id)
        require_facility(request.user, device.facility, "can_administer_imaging")
        if device.status != "active" or device.availability_status != "available":
            raise ValidationError("Activate an available CARE device before enrollment")
        station = str(request.data.get("station_aet", "")).strip()
        if not re.fullmatch(r"[A-Z0-9_ -]{1,16}", station):
            raise ValidationError(
                "Station AE must contain 1 to 16 uppercase ASCII characters"
            )
        zone = str(request.data.get("timezone", "UTC"))
        try:
            ZoneInfo(zone)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValidationError("Use a valid IANA timezone") from None
        values = request.data.get("allowed_cidrs", [])
        if not isinstance(values, list) or not 1 <= len(values) <= 16:
            raise ValidationError("Specify 1 to 16 allowed device network CIDRs")
        try:
            cidrs = [str(ipaddress.ip_network(value)) for value in values]
            hours = int(request.data.get("expires_in_hours", 24))
        except (ValueError, TypeError):
            raise ValidationError("Invalid device network or expiry") from None
        if not 1 <= hours <= 24 * 30:
            raise ValidationError("Device credentials expire within 1 to 720 hours")
        locations = request.data.get("location_ids", [])
        if not isinstance(locations, list) or len(locations) > 16:
            raise ValidationError("Specify up to 16 authorized CARE order locations")
        if not locations and not legacy_workflow_enabled():
            raise ValidationError("Choose at least one authorized CARE order location")
        location_ids = []
        for value in locations:
            location = get_object_or_404(
                FacilityLocation,
                external_id=as_uuid(value),
                facility=device.facility,
                status="active",
                deleted=False,
            )
            if not AuthorizationController.call(
                "can_list_location_service_request", request.user, location
            ):
                raise PermissionDenied("CARE order location access is required")
            location_ids.append(str(location.external_id))
        credential = EdgeCredential(
            device=device,
            facility=device.facility,
            station_aet=station,
            timezone_name=zone,
            allowed_cidrs=cidrs,
            expires_at=timezone.now() + timedelta(hours=hours),
            created_by=request.user,
            meta={"native_location_ids": sorted(set(location_ids))},
        )
        secret = secrets.token_urlsafe(32)
        credential.token_hash = token_hash(credential.external_id, secret)
        credential.save()
        audit(
            request.user,
            "edge.credential_issued",
            credential,
            detail={"device_id": str(device.external_id), "station_aet": station},
        )
        return Response(
            {
                "id": str(credential.external_id),
                "token": f"{credential.external_id}.{secret}",
                "expires_at": credential.expires_at,
                "station_aet": station,
            },
            status=201,
        )


class RevokeCredentialView(ImagingAPIView):
    def post(self, request, resource_id):
        credential = get_object_or_404(scoped(EdgeCredential), external_id=resource_id)
        require_facility(request.user, credential.facility, "can_administer_imaging")
        credential.revoked_at = timezone.now()
        credential.save(update_fields=["revoked_at", "modified_date"])
        audit(request.user, "edge.credential_revoked", credential)
        return Response({"id": str(credential.external_id), "revoked": True})


def device_step(credential, identifier):
    if not legacy_workflow_enabled():
        raise ValidationError("Legacy procedure-step acquisition is disabled")
    step = get_object_or_404(
        scoped(ProcedureStep).select_related(
            "order__service_request", "order__facility"
        ),
        external_id=as_uuid(identifier),
        order__facility=credential.facility,
        station=credential.station_aet,
    )
    if step.device_id not in (None, credential.device_id):
        raise PermissionDenied("Procedure step belongs to another device")
    from .protocols import require_protocol

    require_protocol(step.order.service_request)
    if not authorized_clinical_order(
        step.order.service_request
    ) or step.order.status in {"cancelled", "failed", "communicated", "verified"}:
        raise ValidationError("Procedure step is no longer authorized for acquisition")
    return step


class EdgeWorklistView(EdgeAPIView):
    def get(self, request):
        credential = request.auth
        if not legacy_workflow_enabled():
            from .native import edge_worklist

            return Response(edge_worklist(credential))
        now = timezone.now()
        steps = (
            scoped(ProcedureStep)
            .select_related("order__service_request__patient", "order__facility")
            .filter(
                order__facility=credential.facility,
                station=credential.station_aet,
                scheduled_at__gte=now - timedelta(hours=1),
                scheduled_at__lte=now + timedelta(hours=24),
            )
            .exclude(
                order__status__in=["cancelled", "failed", "verified", "communicated"]
            )[:501]
        )
        if len(steps) > 500:
            raise ValidationError("Station worklist exceeds its bounded capacity")
        rows = []
        zone = ZoneInfo(credential.timezone_name)
        for step in steps:
            sr = step.order.service_request
            from .protocols import configured_modality

            modality = configured_modality(sr)
            if (
                step.device_id
                not in (
                    None,
                    credential.device_id,
                )
                or not authorized_clinical_order(sr)
                or not modality
            ):
                continue
            scheduled = step.scheduled_at.astimezone(zone)
            patient = sr.patient
            tags = {
                "SpecificCharacterSet": "ISO_IR 192",
                "PatientID": str(patient.external_id),
                "IssuerOfPatientID": str(setting("CARE_IMAGING_PATIENT_ID_ISSUER")),
                "IssuerOfAccessionNumberSequence": [
                    {"LocalNamespaceEntityID": step.order.issuer}
                ],
                "PatientName": patient.name[:64],
                "AccessionNumber": step.order.accession,
                "RequestedProcedureID": step.order.external_id.hex[:16],
                "RequestedProcedureDescription": sr.title[:64],
                "RequestedProcedurePriority": "HIGH"
                if sr.priority in {"stat", "asap", "urgent"}
                else "MEDIUM",
                "TimezoneOffsetFromUTC": scheduled.strftime("%z"),
                "StudyInstanceUID": "2.25." + str(step.external_id.int),
                "ScheduledProcedureStepSequence": [
                    {
                        "ScheduledStationAETitle": credential.station_aet,
                        "Modality": modality,
                        "ScheduledProcedureStepID": step.external_id.hex[:16],
                        "ScheduledProcedureStepStartDate": scheduled.strftime("%Y%m%d"),
                        "ScheduledProcedureStepStartTime": scheduled.strftime("%H%M%S"),
                        "ScheduledProcedureStepDescription": sr.title[:64],
                    }
                ],
            }
            rows.append(
                {
                    "id": str(step.external_id),
                    "order_id": str(step.order.external_id),
                    "priority": sr.priority or "routine",
                    "revision": step.order.revision,
                    "tags": tags,
                }
            )
        ranks = {"stat": 0, "asap": 1, "urgent": 2, "routine": 3}
        rows.sort(key=lambda row: (ranks.get(row["priority"], 4), row["id"]))
        return Response(
            {
                "tenant_id": tenant_id(),
                "facility_id": str(credential.facility.external_id),
                "station_aet": credential.station_aet,
                "issued_at": now,
                "expires_at": now + timedelta(minutes=5),
                "timezone": credential.timezone_name,
                "results": rows,
            }
        )


def receipt_data(mapping):
    ingest = mapping.ingest
    receipt = scoped(SOPReceipt).filter(ingest=ingest).first()
    if receipt is None and ingest.completed_at and ingest.study_id:
        receipt = (
            scoped(SOPReceipt)
            .filter(
                archive_id=ingest.study.archive_id,
                study_uid=ingest.study.study_uid,
                checksum=ingest.checksum,
                byte_count=ingest.byte_count,
            )
            .first()
        )
    return {
        "ingestion_id": str(ingest.external_id),
        "state": ingest.state,
        "retryable": receipt is None and ingest.state in {"receiving", "failed"},
        "study_id": str(ingest.study.external_id) if ingest.study_id else None,
        "receipt": {
            "id": str(receipt.external_id),
            "archive_id": receipt.archive_id,
            "sha256": receipt.checksum,
            "byte_count": receipt.byte_count,
            "verified_at": receipt.verified_at,
        }
        if receipt
        else None,
    }


class EdgeIngestionsView(EdgeAPIView):
    parser_classes = (MultiPartParser, FormParser)

    def post(self, request):
        credential = request.auth
        if len(request.FILES.getlist("file")) != 1:
            raise ValidationError("Upload exactly one DICOM instance")
        key = request.headers.get("Idempotency-Key", "")
        if not re.fullmatch(r"[a-f0-9]{64}", key):
            raise ValidationError("A SHA256-shaped idempotency key is required")
        if legacy_workflow_enabled():
            step = (
                device_step(credential, request.data["step_id"])
                if request.data.get("step_id")
                else None
            )
            ingest = ingest_file(
                credential.created_by,
                request.FILES["file"],
                credential.facility,
                step.order if step else None,
                f"edge:{credential.external_id}:{key}",
            )
        else:
            from .native import binding_for, edge_request

            if request.data.get("step_id"):
                raise ValidationError("Use the authorized native CARE ServiceRequest")
            source = edge_request(credential, request.data.get("service_request_id"))
            ingest = ingest_file(
                credential.created_by,
                request.FILES["file"],
                credential.facility,
                idempotency_key=f"edge:{credential.external_id}:{key}",
                native_request=binding_for(source),
            )
        mapping, _ = EdgeIngestion.objects.get_or_create(
            credential=credential,
            ingest=ingest,
            defaults={"created_by": credential.created_by},
        )
        ingest.source = "device_edge"
        ingest.save(update_fields=["source", "modified_date"])
        audit(
            None,
            "edge.ingested",
            mapping,
            detail={
                "device_id": str(credential.device.external_id),
                "ingestion_id": str(ingest.external_id),
            },
        )
        return Response(receipt_data(mapping), status=201)


class EdgeReceiptView(EdgeAPIView):
    def get(self, request, resource_id):
        mapping = get_object_or_404(
            scoped(EdgeIngestion).select_related("ingest__study"),
            ingest__external_id=resource_id,
            credential=request.auth,
        )
        return Response(receipt_data(mapping))


class EdgeStatusView(EdgeAPIView):
    def post(self, request):
        names = {
            "queue_count": 100000,
            "queue_bytes": 2**50,
            "disk_free_bytes": 2**50,
            "oldest_queue_age_seconds": 365 * 86400,
            "transfer_failures": 10**9,
        }
        data = {}
        for name, maximum in names.items():
            try:
                value = int(request.data.get(name, 0))
            except (TypeError, ValueError):
                raise ValidationError("Invalid edge status metric") from None
            if not 0 <= value <= maximum:
                raise ValidationError("Edge status metric exceeds its allowed range")
            data[name] = value
        data["software_version"] = str(request.data.get("software_version", ""))[:64]
        data["received_at"] = timezone.now().isoformat()
        request.auth.status = data
        request.auth.save(update_fields=["status", "modified_date"])
        return Response({"accepted": True})


class EdgeMppsView(EdgeAPIView):
    @transaction.atomic
    def post(self, request):
        credential = request.auth
        step = device_step(credential, request.data.get("step_id"))
        uid = str(request.data.get("mpps_uid", ""))
        status = request.data.get("status")
        if (
            len(uid) > 64
            or not UID(uid).is_valid
            or status not in {"IN PROGRESS", "COMPLETED", "DISCONTINUED"}
        ):
            raise ValidationError("Invalid MPPS event")
        step = scoped(ProcedureStep).select_for_update().get(pk=step.pk)
        lock = hashlib.sha256(f"{tenant_id()}:mpps:{uid}".encode()).digest()
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT pg_advisory_xact_lock(%s)",
                [int.from_bytes(lock[:8], "big", signed=True)],
            )
        events = scoped(EdgeMppsEvent).filter(mpps_uid=uid)
        if events.exclude(credential__device=credential.device).exists():
            raise PermissionDenied(
                "MPPS identifier belongs to another registered device"
            )
        if events.exclude(step=step).exists():
            raise ValidationError(
                "MPPS identifier already belongs to another procedure"
            )
        previous = list(events.values_list("status", flat=True))
        if status in previous:
            return Response({"accepted": True, "duplicate": True})
        if any(value in previous for value in ("COMPLETED", "DISCONTINUED")) or (
            status != "IN PROGRESS" and "IN PROGRESS" not in previous
        ):
            raise ValidationError("MPPS event is out of order")
        event = EdgeMppsEvent.objects.create(
            credential=credential,
            step=step,
            mpps_uid=uid,
            status=status,
            created_by=credential.created_by,
        )
        if status == "IN PROGRESS":
            step.started_at = step.started_at or timezone.now()
        else:
            step.ended_at = timezone.now()
        step.save()
        audit(
            None,
            "edge.mpps",
            event,
            detail={
                "device_id": str(credential.device.external_id),
                "step_id": str(step.external_id),
                "status": status,
            },
        )
        # Neither MPPS completion nor C-STORE implies image availability/QC/order completion.
        return Response({"accepted": True, "duplicate": False})


# Attach complete public contract shapes after view definitions to avoid schema/import cycles.
annotate_edge_views(sys.modules[__name__])
