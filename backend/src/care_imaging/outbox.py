"""Durable tenant-bound work; reconciliation repairs signals missed by bulk writes."""

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied

from .domain import audit
from .models import ImagingOrder, OutboxEvent, ProcedureStep
from .tenancy import archive_config, scoped, tenant_id


def synchronize_clinical_status(order, actor=None):
    from .protocols import synchronize_order_configuration

    synchronize_order_configuration(order)
    sr = order.service_request
    cancelled = (
        sr.status in {"revoked", "entered_in_error"}
        or sr.do_not_perform
        or sr.intent != "order"
    )
    target = "cancelled" if cancelled else "on_hold" if sr.status != "active" else None
    if (
        target is None
        or order.status in {"cancelled", "communicated"}
        or order.status == target
    ):
        return
    previous = order.status
    order.status, order.revision, order.updated_by = target, order.revision + 1, actor
    order.save(update_fields=["status", "revision", "updated_by", "modified_date"])
    scoped(ProcedureStep).filter(order=order).update(status=target)
    audit(
        actor,
        "order.clinical_status_reconciled",
        order,
        detail={"from": previous, "to": target, "clinical_status": sr.status},
    )


def process_pending(expected_tenant, expected_archive, *, limit=100):
    config = archive_config()
    if expected_tenant != tenant_id() or expected_archive != config.archive_id:
        raise PermissionDenied("Job deployment binding does not match this worker")
    processed = 0
    ids = list(
        scoped(OutboxEvent)
        .filter(processed_at__isnull=True, attempts__lt=10)
        .order_by("id")
        .values_list("pk", flat=True)[:limit]
    )
    for row_id in ids:
        with transaction.atomic():
            event = (
                scoped(OutboxEvent)
                .select_for_update(skip_locked=True)
                .filter(pk=row_id, processed_at__isnull=True)
                .first()
            )
            if event is None:
                continue
            try:
                with transaction.atomic():
                    order = (
                        scoped(ImagingOrder)
                        .select_related("service_request")
                        .get(external_id=event.resource_id)
                    )
                    if event.event_type == "imaging.order_created":
                        if not scoped(ProcedureStep).filter(order=order).exists():
                            ProcedureStep.objects.create(
                                order=order, modality=order.modality
                            )
                    elif event.event_type == "imaging.clinical_status_changed":
                        synchronize_clinical_status(order, event.created_by)
                    else:
                        raise ValueError("Unknown imaging event type")
            except Exception:
                # An explicit bounded retry remains durable. Error details are
                # not copied into logs/payloads where clinical values could leak.
                event.attempts += 1
                event.save(update_fields=["attempts", "modified_date"])
                continue
            event.attempts += 1
            event.processed_at = timezone.now()
            event.save(update_fields=["attempts", "processed_at", "modified_date"])
            processed += 1
    return processed
