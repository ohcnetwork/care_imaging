from care.emr.models.diagnostic_report import DiagnosticReport

from .domain import TRANSITIONS


def person(patient):
    if patient is None:
        return None
    return {
        "id": str(patient.external_id),
        "name": patient.name,
        "gender": patient.gender,
        "date_of_birth": patient.date_of_birth,
    }


def facility(obj):
    return {"id": str(obj.external_id), "name": obj.name}


def study_summary(study):
    return {
        "id": str(study.external_id),
        "study_uid": study.study_uid,
        "availability": study.availability,
        "modality": study.modality,
        "description": study.description,
        "series_count": study.series_count,
        "instance_count": study.instance_count,
        "acquisition_date": study.acquisition_date,
        "patient": person(study.patient),
        "facility": facility(study.facility),
        "acquisition_completeness": study.provenance.get(
            "acquisition_completeness", "unconfirmed"
        ),
        "orderless": not (study.order_links.exists() or study.clinical_links.exists()),
        "reporting_supported": study.order_links.exists()
        or study.clinical_links.exists(),
        "created_at": study.created_date,
        "updated_at": study.summary_updated_at,
        "held": study.holds.filter(active=True).exists(),
        "order_ids": [
            str(link.order.external_id)
            for link in study.order_links.select_related("order")
        ],
    }


def order_detail(order, actor=None):
    sr = order.service_request
    from .protocols import configured_modality

    modality = configured_modality(sr)
    step = order.steps.order_by("id").first()
    report = (
        DiagnosticReport.objects.filter(service_request=sr)
        .order_by("-created_date")
        .first()
    )
    report_data = None
    from care.security.authorization.base import AuthorizationController

    may_read_report = (
        bool(
            actor
            and AuthorizationController.call("can_read_diagnostic_report", actor, sr)
        )
        if sr.encounter_id
        else False
    )
    if report and may_read_report:
        report_data = {
            "id": str(report.external_id),
            "status": report.status,
            "conclusion": report.conclusion,
            "revision": getattr(report, "revision", 1),
            "category": report.category,
            "note": report.note,
            "supersedes": str(report.supersedes.external_id)
            if getattr(report, "supersedes_id", None)
            else None,
        }
    from .permissions import facility_allowed, service_allowed

    may_manage = bool(actor and service_allowed(actor, sr, True))
    allowed = TRANSITIONS.get(order.status, []) if may_manage else []
    may_write_report = bool(
        actor
        and sr.encounter_id
        and AuthorizationController.call("can_write_diagnostic_report", actor, sr)
    )
    if not may_write_report:
        allowed = [
            value for value in allowed if value not in {"verified", "communicated"}
        ]
    return {
        "id": str(order.external_id),
        "service_request_id": str(sr.external_id),
        "patient": person(sr.patient),
        "facility": facility(order.facility),
        "encounter_id": str(sr.encounter.external_id) if sr.encounter_id else None,
        "accession": order.accession,
        "procedure": sr.title,
        "modality": modality,
        "protocol_configured": bool(modality),
        "status": order.status,
        "priority": sr.priority or "routine",
        "scheduled_at": step.scheduled_at if step else None,
        "scheduled_end": step.scheduled_end if step else None,
        "station": step.station if step else "",
        "assigned_to": {
            "id": str(order.assigned_to.external_id),
            "name": order.assigned_to.get_full_name() or order.assigned_to.username,
        }
        if order.assigned_to_id
        else None,
        "studies": [
            study_summary(link.study)
            for link in order.study_links.select_related(
                "study", "study__patient", "study__facility"
            )
        ],
        "report": report_data,
        "allowed_transitions": allowed,
        "revision": order.revision,
        "permissions": {
            "can_manage_imaging_workflow": may_manage,
            "can_write_diagnostic_report": may_write_report,
            "can_import_imaging": bool(
                modality
                and may_manage
                and facility_allowed(actor, order.facility, "can_import_imaging")
            ),
        },
        "notes": order.notes,
        "qc_approved_at": order.qc_approved_at,
        "created_at": order.created_date,
        "updated_at": order.modified_date,
    }


def case_detail(case):
    return {
        "id": str(case.external_id),
        "state": case.state,
        "kind": case.kind,
        "reason": case.reason,
        "identifiers": case.identifiers,
        "facility": facility(case.facility),
        "study": study_summary(case.study) if case.study_id else None,
        "ingestion_id": str(case.ingest.external_id),
        "created_at": case.created_date,
        "resolution_reason": case.resolution_reason,
        "resolved_at": case.resolved_at,
    }
