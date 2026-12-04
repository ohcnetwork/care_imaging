"""Transactional clinical fulfillment. Core ServiceRequest status is never inferred."""

import hashlib
import uuid
from datetime import timedelta

from django.db import connection, transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from .models import AuditEvent, ImagingOrder, OutboxEvent, ProcedureStep
from .tenancy import scoped, tenant_id

TRANSITIONS = {
    "requested": ["scheduled", "arrived", "on_hold", "cancelled"],
    "scheduled": ["arrived", "requested", "on_hold", "cancelled"],
    "arrived": ["acquiring", "on_hold", "cancelled"],
    "acquiring": ["acquired", "on_hold", "failed"],
    "acquired": ["qc", "on_hold"],
    "qc": ["reporting", "acquiring", "on_hold"],
    "reporting": ["verified", "on_hold"],
    "verified": ["communicated", "reporting"],
    "communicated": ["reporting"],
    "on_hold": [
        "requested",
        "scheduled",
        "arrived",
        "acquiring",
        "qc",
        "reporting",
        "cancelled",
    ],
    "failed": ["requested", "cancelled"],
    "cancelled": [],
}


def audit(actor, action, obj, *, detail=None, outcome="success"):
    return AuditEvent.objects.create(
        actor=actor,
        action=action,
        resource_id=obj.external_id,
        outcome=outcome,
        detail=detail or {},
        created_by=actor,
    )


def authorized_clinical_order(service_request):
    return (
        service_request.status == "active"
        and service_request.intent == "order"
        and not service_request.do_not_perform
        and (
            service_request.category == "imaging"
            or (
                service_request.activity_definition_id
                and service_request.activity_definition.classification == "imaging"
            )
        )
    )


@transaction.atomic
def ensure_order(service_request, actor=None):
    if not authorized_clinical_order(service_request):
        raise ValidationError(
            "Only active authorized imaging orders can enter fulfillment"
        )
    from .protocols import configured_modality, synchronize_order_configuration

    modality = configured_modality(service_request)
    order, created = ImagingOrder.objects.get_or_create(
        service_request=service_request,
        defaults={
            "tenant_id": tenant_id(),
            "facility": service_request.facility,
            "accession": "CI" + uuid.uuid4().hex[:14].upper(),
            "modality": modality,
            "priority": service_request.priority or "routine",
            "created_by": actor or service_request.created_by,
        },
    )
    if order.tenant_id != tenant_id():
        raise ValidationError("Clinical order belongs to another deployment")
    synchronize_order_configuration(order)
    if created:
        ProcedureStep.objects.create(order=order, modality=modality, created_by=actor)
        OutboxEvent.objects.get_or_create(
            key=f"{tenant_id()}:order-created:{order.external_id}",
            defaults={
                "tenant_id": tenant_id(),
                "event_type": "imaging.order_created",
                "resource_id": order.external_id,
                "payload": {"order_id": str(order.external_id)},
            },
        )
        audit(actor, "order.created", order)
    return order


def checked_revision(order, value):
    if value is not None and value != order.revision:
        from rest_framework.exceptions import APIException

        error = APIException("This order changed. Refresh before trying again.")
        error.status_code = 409
        raise error


@transaction.atomic
def transition(order, actor, status, reason, revision=None):
    order = scoped(ImagingOrder).select_for_update().get(pk=order.pk)
    checked_revision(order, revision)
    if status not in TRANSITIONS.get(order.status, []):
        raise ValidationError("This workflow transition is not permitted")
    if not str(reason).strip():
        raise ValidationError("A reason is required")
    if status not in {
        "cancelled",
        "on_hold",
        "failed",
    } and not authorized_clinical_order(order.service_request):
        raise ValidationError("The clinical order is no longer active")
    available = order.study_links.filter(
        study__availability="available", study__tenant_id=tenant_id()
    ).exists()
    if (
        status in {"acquired", "qc", "reporting", "verified", "communicated"}
        and not available
    ):
        raise ValidationError("An available, reconciled study is required")
    if status == "reporting" and order.qc_approved_at is None:
        raise ValidationError("Quality control must be approved before reporting")
    if status in {"verified", "communicated"}:
        from care.security.authorization.base import AuthorizationController
        from rest_framework.exceptions import PermissionDenied

        if (
            order.service_request.encounter_id is None
            or not AuthorizationController.call(
                "can_write_diagnostic_report", actor, order.service_request
            )
        ):
            raise PermissionDenied(
                "Clinical report write permission is required to verify or communicate results"
            )
        from care.emr.models.diagnostic_report import DiagnosticReport

        if not DiagnosticReport.objects.filter(
            service_request=order.service_request, status="final"
        ).exists():
            raise ValidationError("A final core DiagnosticReport is required")
    previous = order.status
    order.status, order.revision, order.updated_by = status, order.revision + 1, actor
    order.save(update_fields=["status", "revision", "updated_by", "modified_date"])
    step = order.steps.first()
    if step:
        step.status = status
        if status == "acquiring":
            step.started_at = timezone.now()
        if status == "acquired":
            step.ended_at = timezone.now()
        step.save()
    audit(
        actor,
        "order.transition",
        order,
        detail={"from": previous, "to": status, "reason": str(reason)[:1000]},
    )
    return order


@transaction.atomic
def schedule(order, actor, start, end=None, station="", revision=None):
    order = scoped(ImagingOrder).select_for_update().get(pk=order.pk)
    checked_revision(order, revision)
    from .protocols import require_protocol

    require_protocol(order.service_request)
    if not authorized_clinical_order(order.service_request):
        raise ValidationError(
            "Only an active authorized clinical order can be scheduled"
        )
    end = end or start + timedelta(minutes=30)
    if start >= end or end - start > timedelta(hours=12):
        raise ValidationError("Schedule must have a valid end within 12 hours")
    if order.status not in {"requested", "scheduled", "on_hold"}:
        raise ValidationError("This order cannot be rescheduled in its current state")
    if not station or len(station) > 64:
        raise ValidationError("A station is required")
    # Serialize slot checks per deployment/facility/station, including empty gaps.
    lock = hashlib.sha256(
        f"{tenant_id()}:{order.facility_id}:{station}".encode()
    ).digest()
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT pg_advisory_xact_lock(%s)",
            [int.from_bytes(lock[:8], "big", signed=True)],
        )
    overlap = (
        scoped(ProcedureStep)
        .filter(
            order__facility=order.facility,
            station=station,
            scheduled_at__lt=end,
            scheduled_end__gt=start,
        )
        .exclude(order=order)
        .exclude(order__status__in=["cancelled", "failed"])
    )
    if overlap.exists():
        from rest_framework.exceptions import APIException

        error = APIException("The station already has an overlapping procedure")
        error.status_code = 409
        raise error
    step = order.steps.first()
    if step is None:
        step = ProcedureStep(order=order, modality=order.modality)
    step.scheduled_at, step.scheduled_end, step.station, step.status = (
        start,
        end,
        station,
        "scheduled",
    )
    step.save()
    order.status, order.revision, order.updated_by = (
        "scheduled",
        order.revision + 1,
        actor,
    )
    order.save()
    audit(
        actor,
        "order.scheduled",
        order,
        detail={"start": start.isoformat(), "end": end.isoformat(), "station": station},
    )
    return order
