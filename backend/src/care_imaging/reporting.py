"""Native CARE reports own content; imaging supplies immutable source evidence."""

from types import SimpleNamespace

from django.core.exceptions import ValidationError

from .ingestion import lock_study_transaction
from .models import (
    ImagingOrder,
    ImagingStudy,
    OrderStudyLink,
    ReportStudyLink,
    ReconciliationCase,
    SOPReceipt,
)
from .tenancy import scoped, setting, archive_config


def native_sources(report):
    """Technical associations, never a second clinical order or report workflow."""
    from .models import StudyClinicalLink

    sources = list(
        scoped(StudyClinicalLink)
        .filter(service_request_id=report.service_request_id)
        .select_related("study", "procedure__encounter", "service_request")
        .order_by("study__study_uid")
    )
    legacy_enabled = str(
        setting("CARE_IMAGING_LEGACY_WORKFLOW_ENABLED", False)
    ).lower() in {"true", "1"}
    if not legacy_enabled:
        existing = {source.study_id for source in sources}
        # Read old associations as technical source evidence without reviving a
        # parallel order workflow or changing any retained legacy record.
        for link in (
            scoped(OrderStudyLink)
            .filter(order__service_request_id=report.service_request_id)
            .select_related("study", "order__service_request")
            .order_by("study__study_uid")
        ):
            if link.study_id not in existing:
                sources.append(
                    SimpleNamespace(
                        service_request=link.order.service_request,
                        study=link.study,
                        study_id=link.study_id,
                        procedure=None,
                        procedure_id=None,
                    )
                )
                existing.add(link.study_id)
    return sorted(sources, key=lambda source: source.study.study_uid)


def validate_native_source(report, source):
    request = source.service_request
    study = source.study
    if (
        request.patient_id != report.patient_id
        or request.encounter_id != report.encounter_id
        or request.facility_id != report.facility_id
        or study.patient_id != report.patient_id
        or study.facility_id != report.facility_id
        or study.availability != "available"
        or study.hidden_at is not None
        or study.archive_id != archive_config().archive_id
        or scoped(ReconciliationCase).filter(study=study, state="open").exists()
    ):
        raise ValidationError(
            "Report images must be available and belong to its native patient, encounter and facility"
        )
    if source.procedure_id and (
        source.procedure.patient_id != report.patient_id
        or source.procedure.encounter_id != report.encounter_id
        or source.procedure.encounter.facility_id != report.facility_id
        or source.procedure.deleted
        or source.procedure.status == "entered_in_error"
    ):
        raise ValidationError(
            "The source Procedure does not belong to this report context"
        )
    receipts = scoped(SOPReceipt).filter(
        archive_id=study.archive_id,
        study_uid=study.study_uid,
        verified_at__isnull=False,
    )
    if (
        study.instance_count < 1
        or receipts.count() != study.instance_count
        or receipts.values("series_uid").distinct().count() != study.series_count
    ):
        raise ValidationError(
            "Report images require complete verified archive receipts"
        )


def validate_imaging_final(report, *, actor):
    report._care_imaging_final_sources = []
    if not setting("CARE_IMAGING_TENANT_ID"):
        return
    sources = list(native_sources(report))
    if sources:
        # The core model holds its report transaction while these shared study
        # locks prevent an intake/finalization race. The callback remains read-only.
        for source in sources:
            lock_study_transaction(source.study.study_uid)
        from care.emr.models.procedure import Procedure

        for source in sources:
            source.study = (
                scoped(ImagingStudy)
                .select_for_update()
                .filter(pk=source.study_id)
                .first()
            )
            if source.study is None:
                raise ValidationError("Report image source is unavailable")
            if source.procedure_id:
                source.procedure = (
                    Procedure._base_manager.select_for_update()
                    .select_related("encounter")
                    .filter(pk=source.procedure_id)
                    .first()
                )
                if source.procedure is None:
                    raise ValidationError("Report Procedure source is unavailable")
            validate_native_source(report, source)
        report._care_imaging_final_sources = sources
        return

    # Existing legacy workflows retain their original gates. Native reporting
    # never creates an ImagingOrder merely to satisfy these checks.
    order = (
        scoped(ImagingOrder)
        .filter(service_request_id=report.service_request_id)
        .first()
    )
    if order is None:
        request = report.service_request
        if request.category == "imaging" or (
            request.activity_definition_id
            and request.activity_definition.classification == "imaging"
        ):
            raise ValidationError(
                "An imaging report requires a matched image source before finalization"
            )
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
