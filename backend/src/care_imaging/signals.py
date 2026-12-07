"""Post-save writes participate in caller transactions; reconciliation repairs misses."""

import hashlib
from django.db import transaction
from django.contrib.auth.signals import user_logged_out
from django.utils import timezone
from care.emr.models.diagnostic_report import DiagnosticReport
from .models import ViewerSession, ImagingOrder, ReportStudyLink, SOPReceipt
from django.db.models.signals import post_save, pre_save
from django.dispatch import receiver

from care.emr.models.service_request import ServiceRequest

from .domain import authorized_clinical_order, ensure_order
from .tenancy import setting, tenant_id, scoped, archive_config


@receiver(post_save, sender=ServiceRequest, dispatch_uid="care_imaging.service_request")
def register_authorized_order(sender, instance, raw=False, **kwargs):
    if raw or not setting("CARE_IMAGING_TENANT_ID"):
        return
    from .models import ImagingOrder, OutboxEvent
    from .outbox import process_pending, synchronize_clinical_status

    actor = instance.updated_by or instance.created_by
    order = scoped(ImagingOrder).filter(service_request=instance).first()
    legacy_enabled = str(
        setting("CARE_IMAGING_LEGACY_WORKFLOW_ENABLED", False)
    ).lower() in {"true", "1"}
    if order is None and legacy_enabled and authorized_clinical_order(instance):
        order = ensure_order(instance, actor=actor)
    if order is None:
        return
    with transaction.atomic():
        synchronize_clinical_status(order, actor)
        fingerprint = hashlib.sha256(
            f"{tenant_id()}:{instance.external_id}:{instance.modified_date}:{instance.status}:{instance.intent}:{instance.do_not_perform}".encode()
        ).hexdigest()
        OutboxEvent.objects.get_or_create(
            key="clinical:" + fingerprint,
            defaults={
                "tenant_id": tenant_id(),
                "event_type": "imaging.clinical_status_changed",
                "resource_id": order.external_id,
                "created_by": actor,
                "payload": {"clinical_status": instance.status},
            },
        )
        config = archive_config()
        transaction.on_commit(
            lambda: process_pending(config.tenant_id, config.archive_id, limit=10),
            robust=True,
        )


@receiver(user_logged_out, dispatch_uid="care_imaging.logout_revoke")
def revoke_viewer_on_logout(sender, user, **kwargs):
    if user is not None and setting("CARE_IMAGING_TENANT_ID"):
        scoped(ViewerSession).filter(user=user, revoked_at__isnull=True).update(
            revoked_at=timezone.now()
        )


@receiver(
    pre_save, sender=DiagnosticReport, dispatch_uid="care_imaging.report_previous_final"
)
def remember_report_finality(sender, instance, raw=False, **kwargs):
    instance._care_imaging_was_final = bool(
        not raw
        and instance.pk
        and sender.objects.filter(pk=instance.pk, status="final").exists()
    )


@receiver(
    post_save, sender=DiagnosticReport, dispatch_uid="care_imaging.report_sources"
)
def capture_report_sources(sender, instance, raw=False, **kwargs):
    if (
        raw
        or not setting("CARE_IMAGING_TENANT_ID")
        or getattr(instance, "_care_imaging_was_final", False)
    ):
        return
    from .reporting import native_sources

    native = (
        getattr(instance, "_care_imaging_final_sources", None)
        if instance.status == "final"
        else None
    )
    if native is None:
        native = list(native_sources(instance))
    legacy = (
        scoped(ImagingOrder)
        .filter(service_request_id=instance.service_request_id)
        .exists()
    )
    if not native and not legacy:
        return
    existing = scoped(ReportStudyLink).filter(report=instance)
    if instance.status == "final" and any(
        link.meta.get("source_snapshot") for link in existing
    ):
        # A no-op save on a final report cannot silently add late-arriving data.
        return
    if getattr(instance, "supersedes_id", None):
        for previous in scoped(ReportStudyLink).filter(
            report_id=instance.supersedes_id
        ):
            ReportStudyLink.objects.get_or_create(
                report=instance,
                study=previous.study,
                defaults={
                    "tenant_id": tenant_id(),
                    "created_by": instance.created_by,
                },
            )
    for source in native:
        # Retain actual clinical identity on every draft/save. Final validation
        # additionally establishes complete custody before snapshot capture.
        if (
            source.study.patient_id != instance.patient_id
            or source.study.facility_id != instance.facility_id
            or source.service_request.encounter_id != instance.encounter_id
        ):
            continue
        ReportStudyLink.objects.get_or_create(
            report=instance,
            study=source.study,
            defaults={
                "tenant_id": tenant_id(),
                "created_by": instance.updated_by or instance.created_by,
            },
        )
    if instance.status != "final":
        return
    source_by_study = {source.study_id: source for source in native}
    for link in scoped(ReportStudyLink).filter(report=instance).select_related("study"):
        if link.meta.get("source_snapshot"):
            continue
        receipts = (
            scoped(SOPReceipt)
            .filter(archive_id=link.study.archive_id, study_uid=link.study.study_uid)
            .order_by("external_id")
        )
        source = source_by_study.get(link.study_id)
        procedure = source.procedure if source is not None else None
        link.meta = {
            **link.meta,
            "source_snapshot": {
                "study_uid": link.study.study_uid,
                "instance_count": link.study.instance_count,
                "series_count": link.study.series_count,
                "receipt_ids": [
                    str(value)
                    for value in receipts.values_list("external_id", flat=True)
                ],
                "service_request_id": str(instance.service_request.external_id),
                "procedure_id": str(procedure.external_id) if procedure else None,
                "procedure_status": procedure.status if procedure else None,
                "captured_at": timezone.now().isoformat(),
            },
        }
        link.save(update_fields=["meta", "modified_date"])
