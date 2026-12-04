"""Core owns content; a locked imaging gate binds final interpretation to sources."""

from django.core.exceptions import ValidationError

from .ingestion import lock_study_transaction
from .models import ImagingOrder, ImagingStudy, ReportStudyLink
from .tenancy import scoped


def validate_imaging_final(report, *, actor):
    order = (
        scoped(ImagingOrder)
        .filter(service_request_id=report.service_request_id)
        .first()
    )
    if order is None:
        return
    if report.pk is None:
        raise ValidationError(
            "Save an imaging draft and link its interpreted studies before finalizing"
        )
    links = list(
        scoped(ReportStudyLink)
        .filter(report=report)
        .select_related("study")
        .order_by("study__study_uid")
    )
    if not links:
        raise ValidationError(
            "An imaging report must identify its interpreted study before finalization"
        )
    # Same advisory namespace and lock order as ingestion. Held until the core
    # report transaction commits, preventing a late image from racing finality.
    for link in links:
        lock_study_transaction(link.study.study_uid)
    order = scoped(ImagingOrder).select_for_update().get(pk=order.pk)
    if order.status != "reporting" or order.qc_approved_at is None:
        raise ValidationError(
            "Imaging report finalization requires approved QC and reporting workflow state"
        )
    for link in links:
        study = scoped(ImagingStudy).select_for_update().get(pk=link.study_id)
        if (
            study.availability != "available"
            or study.patient_id != report.patient_id
            or not study.order_links.filter(order=order).exists()
        ):
            raise ValidationError(
                "Every interpreted study must be available and matched to this patient and order"
            )
