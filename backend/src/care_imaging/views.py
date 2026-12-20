"""Clinical endpoints enforce CARE authorization independently of presentation."""

from datetime import timedelta
import hashlib
import secrets
import uuid

from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.shortcuts import get_object_or_404
from rest_framework.exceptions import APIException, PermissionDenied, ValidationError
from rest_framework.parsers import MultiPartParser, FormParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from care.emr.models.diagnostic_report import DiagnosticReport
from care.emr.models.service_request import ServiceRequest
from care.facility.models.facility import Facility
from care.users.models import User
from care.security.authorization.base import AuthorizationController

from .domain import audit, checked_revision, ensure_order, schedule, transition
from .ingestion import ingest_file, resolve_case
from .models import (
    AuditEvent,
    ImagingOrder,
    ImagingStudy,
    IngestSession,
    ReconciliationCase,
    ReportStudyLink,
    SOPReceipt,
    StudyHold,
    ViewerSession,
)
from .permissions import (
    facility_allowed,
    patient_clinical_allowed,
    require_facility,
    require_service,
    service_allowed,
)
from .profiles import SOP_CLASSES
from .serialization import case_detail, facility, order_detail, study_summary
from .tenancy import archive_config, scoped, setting, tenant_id


class ImagingAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get_exception_handler(self):
        from care.emr.api.viewsets.base import emr_exception_handler

        return emr_exception_handler

    def handle_exception(self, exc):
        from .archive import ArchiveError

        if isinstance(exc, ArchiveError):
            failure = APIException("Imaging archive operation is unavailable")
            failure.status_code = getattr(exc, "status_code", 503)
            exc = failure
        return super().handle_exception(exc)

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        return response

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        tenant_id()
        for header in ("X-Care-Imaging-Tenant", "X-Archive-URL", "X-Imaging-Upstream"):
            if request.headers.get(header):
                raise PermissionDenied(
                    "Client archive routing selectors are not accepted"
                )


def order_for(user, resource_id, write=False):
    order = get_object_or_404(
        scoped(ImagingOrder).select_related(
            "service_request__patient", "service_request__encounter", "facility"
        ),
        external_id=resource_id,
    )
    require_service(user, order.service_request, write)
    return order


def study_allowed(user, study, write=False):
    if study.availability == "quarantined":
        return False
    from .models import StudyClinicalLink

    native_links = (
        scoped(StudyClinicalLink)
        .filter(study=study)
        .select_related("service_request__encounter", "service_request__facility")
    )
    if any(service_allowed(user, link.service_request, write) for link in native_links):
        return True
    links = study.order_links.select_related(
        "order__service_request__encounter", "order__service_request__facility"
    )
    if links.exists():
        return any(
            service_allowed(user, link.order.service_request, write) for link in links
        )
    return bool(
        study.patient_id
        and study.provenance.get("link_method") == "patient_only_manual_review"
        and patient_clinical_allowed(user, study.patient, study.facility, write)
    )


def study_for(user, resource_id, write=False):
    study = get_object_or_404(
        scoped(ImagingStudy).select_related("patient", "facility"),
        external_id=resource_id,
    )
    if not study_allowed(user, study, write):
        raise PermissionDenied("You do not have access to this imaging study")
    return study


def page(request, items):
    try:
        limit = min(200, max(1, int(request.query_params.get("limit", 14))))
        offset = max(0, int(request.query_params.get("offset", 0)))
    except ValueError as error:
        raise ValidationError("Invalid pagination") from error
    return {"count": len(items), "results": items[offset : offset + limit]}


def bounded(queryset):
    if queryset.count() > 1000:
        raise ValidationError("Narrow the query to a facility or date range")
    return queryset


def as_uuid(value, field="identifier"):
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError) as error:
        raise ValidationError(f"Invalid {field}") from error


def reason(data):
    value = str(data.get("reason", "")).strip()
    if not value or len(value) > 1000:
        raise ValidationError("A review reason of at most 1000 characters is required")
    return value


def expected_revision(data):
    value = data.get("revision")
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValidationError("Current order revision is required")
    return value


class ConfigView(ImagingAPIView):
    def get(self, request):
        config = archive_config()
        facilities = [
            f
            for f in Facility.objects.all()
            if facility_allowed(request.user, f, "can_read_service_request")
        ]
        return Response(
            {
                "tenant": {
                    "id": tenant_id(),
                    "name": setting("CARE_IMAGING_TENANT_NAME", "CARE Imaging"),
                },
                "archive": {"id": config.archive_id},
                "facilities": [facility(f) for f in facilities],
                "workflow_mode": "legacy"
                if str(setting("CARE_IMAGING_LEGACY_WORKFLOW_ENABLED", False)).lower()
                in {"true", "1"}
                else "native",
                "capabilities": {
                    "manual_import": True,
                    "viewer": True,
                    "scheduling": str(
                        setting("CARE_IMAGING_LEGACY_WORKFLOW_ENABLED", False)
                    ).lower()
                    in {"true", "1"},
                    "reporting": True,
                    "retention": True,
                    "device_networking": False,
                    "supported_modalities": list(SOP_CLASSES),
                    "supported_transfer_syntaxes": ["1.2.840.10008.1.2.1"],
                    "clinical_validation": False,
                },
                "permissions": {
                    name: any(
                        facility_allowed(request.user, f, name) for f in facilities
                    )
                    for name in [
                        "can_manage_imaging_workflow",
                        "can_import_imaging",
                        "can_reconcile_imaging",
                        "can_administer_imaging",
                    ]
                },
            }
        )


class OrdersView(ImagingAPIView):
    def get(self, request):
        qs = scoped(ImagingOrder).select_related(
            "service_request__patient",
            "service_request__encounter",
            "service_request__facility",
            "facility",
            "assigned_to",
        )
        filters = {
            "facility": "facility__external_id",
            "status": "status",
            "modality": "modality",
            "priority": "service_request__priority",
            "patient": "service_request__patient__external_id",
            "service_request": "service_request__external_id",
        }
        for key, column in filters.items():
            if value := request.query_params.get(key):
                qs = qs.filter(**{column: value})
        if search := request.query_params.get("search_text"):
            from django.db.models import Q

            qs = qs.filter(
                Q(accession__icontains=search)
                | Q(service_request__title__icontains=search)
                | Q(service_request__patient__name__icontains=search)
            )
        rows = [
            o for o in bounded(qs) if service_allowed(request.user, o.service_request)
        ]
        priorities = {"stat": 0, "asap": 1, "urgent": 2, "routine": 3}
        rows.sort(
            key=lambda o: (
                priorities.get(o.service_request.priority, 4),
                o.created_date,
            )
        )
        return Response(page(request, [order_detail(o, request.user) for o in rows]))

    def post(self, request):
        sr = get_object_or_404(
            ServiceRequest, external_id=as_uuid(request.data.get("service_request_id"))
        )
        require_service(request.user, sr, True)
        if "modality" in request.data:
            raise ValidationError(
                "Imaging protocols are configured by the deployment administrator"
            )
        order = ensure_order(sr, request.user)
        return Response(order_detail(order, request.user), status=201)


class OrderView(ImagingAPIView):
    def get(self, request, resource_id):
        return Response(
            order_detail(order_for(request.user, resource_id), request.user)
        )


class OrderTransitionView(ImagingAPIView):
    def post(self, request, resource_id):
        order = order_for(request.user, resource_id, True)
        order = transition(
            order,
            request.user,
            request.data.get("status"),
            reason(request.data),
            expected_revision(request.data),
        )
        return Response(order_detail(order, request.user))


class OrderScheduleView(ImagingAPIView):
    def post(self, request, resource_id):
        order = order_for(request.user, resource_id, True)
        start = parse_datetime(str(request.data.get("scheduled_at", "")))
        end = (
            parse_datetime(str(request.data.get("scheduled_end", "")))
            if request.data.get("scheduled_end")
            else None
        )
        if (
            start is None
            or timezone.is_naive(start)
            or (end and timezone.is_naive(end))
        ):
            raise ValidationError("Schedule requires timestamps including timezone")
        order = schedule(
            order,
            request.user,
            start,
            end,
            str(request.data.get("station", "")),
            expected_revision(request.data),
        )
        return Response(order_detail(order, request.user))


class OrderAssignView(ImagingAPIView):
    @transaction.atomic
    def post(self, request, resource_id):
        order = order_for(request.user, resource_id, True)
        order = scoped(ImagingOrder).select_for_update().get(pk=order.pk)
        checked_revision(order, expected_revision(request.data))
        value = request.data.get("user_id")
        user = (
            get_object_or_404(User, external_id=as_uuid(value), is_active=True)
            if value
            else None
        )
        if user and not service_allowed(user, order.service_request):
            raise ValidationError("Assignee does not have access to this order")
        order.assigned_to, order.updated_by, order.revision = (
            user,
            request.user,
            order.revision + 1,
        )
        order.save()
        audit(
            request.user,
            "order.assigned",
            order,
            detail={
                "assignee": str(user.external_id) if user else None,
                "reason": reason(request.data),
            },
        )
        return Response(order_detail(order, request.user))


class OrderQCView(ImagingAPIView):
    @transaction.atomic
    def post(self, request, resource_id):
        order = order_for(request.user, resource_id, True)
        order = scoped(ImagingOrder).select_for_update().get(pk=order.pk)
        checked_revision(order, expected_revision(request.data))
        if request.data.get("approved") is not True or order.status != "qc":
            raise ValidationError(
                "Quality approval is allowed only in QC workflow state"
            )
        if not order.study_links.filter(
            study__availability="available", study__tenant_id=tenant_id()
        ).exists():
            raise ValidationError("An available study is required")
        order.qc_approved_at, order.qc_approved_by, order.revision = (
            timezone.now(),
            request.user,
            order.revision + 1,
        )
        order.save()
        audit(
            request.user,
            "order.qc_approved",
            order,
            detail={"reason": reason(request.data)},
        )
        return Response(order_detail(order, request.user))


class StudiesView(ImagingAPIView):
    def get(self, request):
        qs = (
            scoped(ImagingStudy)
            .exclude(availability__in=["quarantined", "archived-hidden"])
            .select_related("patient", "facility")
        )
        for key, column in {
            "facility": "facility__external_id",
            "patient": "patient__external_id",
            "modality": "modality",
            "availability": "availability",
        }.items():
            if value := request.query_params.get(key):
                qs = qs.filter(**{column: value})
        if search := request.query_params.get("search_text"):
            from django.db.models import Q

            qs = qs.filter(
                Q(patient__name__icontains=search)
                | Q(description__icontains=search)
                | Q(study_uid__icontains=search)
            )
        rows = [study_summary(s) for s in bounded(qs) if study_allowed(request.user, s)]
        return Response(page(request, rows))


class StudyView(ImagingAPIView):
    def get(self, request, resource_id):
        study = study_for(request.user, resource_id)
        audit(request.user, "study.summary_accessed", study)
        return Response(study_summary(study))


class StudyFinalizeView(ImagingAPIView):
    @transaction.atomic
    def post(self, request, resource_id):
        from .archive import Orthanc

        study = study_for(request.user, resource_id, True)
        reason_text = reason(request.data)
        from .ingestion import lock_study_transaction

        lock_study_transaction(study.study_uid)
        study.refresh_from_db()
        if study.availability not in {"receiving", "archived"}:
            raise ValidationError("Study is not awaiting acquisition review")
        if scoped(ReconciliationCase).filter(study=study, state="open").exists():
            raise ValidationError(
                "Resolve reconciliation cases before making images available"
            )
        summary = Orthanc(archive_config()).study_summary(study.study_uid)
        receipts = (
            scoped(SOPReceipt)
            .filter(archive_id=study.archive_id, study_uid=study.study_uid)
            .count()
        )
        if not receipts or summary["instance_count"] != receipts:
            raise ValidationError(
                "Archive instance count does not match verified receipts"
            )
        study.series_count, study.instance_count = (
            summary["series_count"],
            summary["instance_count"],
        )
        study.availability, study.summary_updated_at = "available", timezone.now()
        study.save()
        audit(
            request.user,
            "study.acquisition_reviewed",
            study,
            detail={"reason": reason_text, "verified_instances": receipts},
        )
        return Response(study_summary(study))


class StudyVisibilityView(ImagingAPIView):
    def post(self, request, resource_id, operation):
        study = study_for(request.user, resource_id, True)
        require_facility(request.user, study.facility, "can_administer_imaging")
        if operation == "archive":
            if study.availability != "available":
                raise ValidationError("Only available studies can be hidden")
            study.availability, study.hidden_at = "archived-hidden", timezone.now()
        else:
            if study.availability != "archived-hidden":
                raise ValidationError("Study is not hidden")
            study.availability, study.hidden_at = "available", None
        study.save()
        scoped(ViewerSession).filter(study=study, revoked_at__isnull=True).update(
            revoked_at=timezone.now()
        )
        audit(
            request.user,
            f"study.{operation}",
            study,
            detail={"reason": reason(request.data)},
        )
        return Response(study_summary(study))


class StudyHoldsView(ImagingAPIView):
    def get(self, request, resource_id):
        study = study_for(request.user, resource_id)
        require_facility(request.user, study.facility, "can_administer_imaging")
        return Response(
            {
                "count": study.holds.count(),
                "results": [
                    {
                        "id": str(h.external_id),
                        "reason": h.reason,
                        "active": h.active,
                        "created_at": h.created_date,
                    }
                    for h in study.holds.all()
                ],
            }
        )

    def post(self, request, resource_id):
        study = study_for(request.user, resource_id)
        require_facility(request.user, study.facility, "can_administer_imaging")
        hold = StudyHold.objects.create(
            study=study, reason=reason(request.data), created_by=request.user
        )
        audit(
            request.user,
            "study.hold_created",
            study,
            detail={"hold_id": str(hold.external_id)},
        )
        return Response(
            {"id": str(hold.external_id), "active": True, "reason": hold.reason},
            status=201,
        )


class HoldReleaseView(ImagingAPIView):
    def post(self, request, resource_id, hold_id):
        study = study_for(request.user, resource_id)
        require_facility(request.user, study.facility, "can_administer_imaging")
        hold = get_object_or_404(
            scoped(StudyHold), external_id=hold_id, study=study, active=True
        )
        text = reason(request.data)
        hold.active, hold.released_at = False, timezone.now()
        hold.save()
        audit(
            request.user,
            "study.hold_released",
            study,
            detail={"hold_id": str(hold.external_id), "reason": text},
        )
        return Response({"id": str(hold.external_id), "active": False})


class ReportStudyLinkView(ImagingAPIView):
    def get(self, request, resource_id):
        study = study_for(request.user, resource_id)
        links = (
            scoped(ReportStudyLink)
            .filter(study=study)
            .select_related("report__service_request")
        )
        rows = [
            {
                "id": str(link.external_id),
                "report_id": str(link.report.external_id),
                "study_id": str(study.external_id),
                "report_status": link.report.status,
                "report_revision": getattr(link.report, "revision", 1),
                "source_snapshot": link.meta.get("source_snapshot"),
            }
            for link in links
            if AuthorizationController.call(
                "can_read_diagnostic_report", request.user, link.report.service_request
            )
        ]
        return Response(page(request, rows))

    @transaction.atomic
    def post(self, request, resource_id):
        study = study_for(request.user, resource_id)
        report = get_object_or_404(
            DiagnosticReport.objects.select_for_update(),
            external_id=as_uuid(request.data.get("report_id")),
        )
        if (
            report.patient_id != study.patient_id
            or not study.order_links.filter(
                order__service_request=report.service_request
            ).exists()
        ):
            raise ValidationError(
                "Report must belong to a linked order for the same patient"
            )
        if not AuthorizationController.call(
            "can_write_diagnostic_report", request.user, report.service_request
        ):
            raise PermissionDenied("Report write permission is required")
        existing = scoped(ReportStudyLink).filter(report=report, study=study).first()
        if report.status == "final" and existing is None:
            raise ValidationError(
                "Final report sources are immutable; create an amendment before linking another study"
            )
        link, _ = ReportStudyLink.objects.get_or_create(
            report=report,
            study=study,
            defaults={"tenant_id": tenant_id(), "created_by": request.user},
        )
        audit(
            request.user,
            "report.study_linked",
            study,
            detail={"report_id": str(report.external_id)},
        )
        return Response(
            {
                "id": str(link.external_id),
                "report_id": str(report.external_id),
                "study_id": str(study.external_id),
            },
            status=201,
        )


class IngestionsView(ImagingAPIView):
    parser_classes = [MultiPartParser, FormParser]

    def initialize_request(self, request, *args, **kwargs):
        from .upload import BoundedDicomUploadHandler

        request.upload_handlers.insert(0, BoundedDicomUploadHandler(request))
        return super().initialize_request(request, *args, **kwargs)

    def post(self, request):
        files = request.FILES.getlist("file")
        if getattr(request._request, "_imaging_upload_limit_exceeded", False):
            error = APIException("DICOM instance upload exceeds the configured limit")
            error.status_code = 413
            raise error
        if len(files) != 1:
            raise ValidationError("Upload exactly one DICOM instance per request")
        native_request = None
        if request.data.get("service_request_id"):
            if request.data.get("order_id"):
                raise ValidationError(
                    "Use service_request_id or legacy order_id, not both"
                )
            from .native import request_for, binding_for

            native_request = binding_for(
                request_for(
                    request.user, request.data["service_request_id"], importing=True
                )
            )
        order = (
            order_for(request.user, as_uuid(request.data.get("order_id")), True)
            if request.data.get("order_id")
            else None
        )
        facility_obj = (
            native_request.service_request.facility
            if native_request
            else order.facility
            if order
            else get_object_or_404(
                Facility, external_id=as_uuid(request.data.get("facility_id"))
            )
        )
        require_facility(request.user, facility_obj, "can_import_imaging")
        key = request.headers.get("Idempotency-Key", "")
        if len(key) > 128:
            raise ValidationError("Idempotency key is too long")
        ingest = ingest_file(
            request.user,
            request.FILES["file"],
            facility_obj,
            order,
            key,
            native_request=native_request,
        )
        case = scoped(ReconciliationCase).filter(ingest=ingest).first()
        return Response(
            {
                "id": str(ingest.external_id),
                "state": ingest.state,
                "study_id": str(ingest.study.external_id) if ingest.study_id else None,
                "case_id": str(case.external_id) if case else None,
                "detail": ingest.detail,
            },
            status=201,
        )


class IngestionView(ImagingAPIView):
    def get(self, request, resource_id):
        ingest = get_object_or_404(scoped(IngestSession), external_id=resource_id)
        require_facility(request.user, ingest.facility, "can_import_imaging")
        if ingest.native_request_id:
            require_service(request.user, ingest.native_request.service_request)
        return Response(
            {
                "id": str(ingest.external_id),
                "state": ingest.state,
                "study_id": str(ingest.study.external_id) if ingest.study_id else None,
                "detail": ingest.detail,
                "byte_count": ingest.byte_count,
            }
        )


class IngestionRetryView(ImagingAPIView):
    def post(self, request, resource_id):
        from .ingestion import retry_retained_ingest

        ingest = get_object_or_404(
            scoped(IngestSession).select_related("order__service_request", "facility"),
            external_id=resource_id,
        )
        require_facility(request.user, ingest.facility, "can_import_imaging")
        if ingest.native_request_id:
            require_service(request.user, ingest.native_request.service_request)
        if ingest.order_id:
            require_service(request.user, ingest.order.service_request, True)
        result = retry_retained_ingest(ingest, request.user)
        return Response(
            {
                "id": str(result.external_id),
                "state": result.state,
                "study_id": str(result.study.external_id) if result.study_id else None,
                "detail": result.detail,
            }
        )


class ReconciliationView(ImagingAPIView):
    def get(self, request):
        qs = (
            scoped(ReconciliationCase)
            .filter(state=request.query_params.get("state", "open"))
            .select_related("facility", "study__patient", "study__facility", "ingest")
        )
        if value := request.query_params.get("facility"):
            qs = qs.filter(facility__external_id=value)
        rows = [
            case_detail(c)
            for c in bounded(qs)
            if facility_allowed(request.user, c.facility, "can_reconcile_imaging")
        ]
        return Response(page(request, rows))


class ReconciliationResolveView(ImagingAPIView):
    def post(self, request, resource_id):
        case = get_object_or_404(scoped(ReconciliationCase), external_id=resource_id)
        require_facility(request.user, case.facility, "can_reconcile_imaging")
        order_id, patient_id = (
            request.data.get("order_id"),
            request.data.get("patient_id"),
        )
        if bool(order_id) == bool(patient_id):
            raise ValidationError(
                "Select exactly one authorized order or existing patient"
            )
        if order_id:
            order = order_for(request.user, as_uuid(order_id), True)
            patient = None
        else:
            from care.emr.models.patient import Patient

            order = None
            patient = get_object_or_404(Patient, external_id=as_uuid(patient_id))
            if not patient_clinical_allowed(
                request.user, patient, case.facility, write=True
            ):
                raise PermissionDenied("Patient clinical access is required")
        return Response(
            case_detail(
                resolve_case(
                    case, order, request.user, reason(request.data), patient=patient
                )
            )
        )


class ViewerSessionView(ImagingAPIView):
    def post(self, request, resource_id):
        study = study_for(request.user, resource_id)
        if study.availability != "available":
            raise ValidationError("This study is not available for viewing")
        config = archive_config()
        if study.archive_id != config.archive_id:
            raise PermissionDenied("Study archive binding is invalid")
        token = secrets.token_urlsafe(32)
        session = ViewerSession.objects.create(
            user=request.user,
            study=study,
            archive_id=config.archive_id,
            token_hash=hashlib.sha256(token.encode()).hexdigest(),
            expires_at=timezone.now() + timedelta(minutes=5),
            purpose=str(request.data.get("purpose", ""))[:128],
            created_by=request.user,
            auth_fingerprint=hashlib.sha256(request.user.password.encode()).hexdigest(),
        )
        session_id = str(session.external_id)
        launch = f"/imaging-viewer/{session_id}/viewer"
        if not setting("CARE_IMAGING_VIEWER_BOOTSTRAP_CONFIG", False):
            launch += "?StudyInstanceUIDs=" + study.study_uid
        response = Response(
            {
                "id": session_id,
                "launch_path": launch,
                "expires_at": session.expires_at,
                "dicomweb_root": f"/api/care_imaging/viewer/{session_id}/dicomweb",
            },
            status=201,
        )
        response.set_cookie(
            "care_imaging_viewer_" + session.external_id.hex,
            token,
            max_age=300,
            httponly=True,
            secure=request.is_secure(),
            samesite="Strict",
            path="/",
        )
        response["Cache-Control"] = "private, no-store"
        audit(
            request.user,
            "viewer.session_created",
            study,
            detail={"session_id": session_id},
        )
        return response


class ViewerRevokeView(ImagingAPIView):
    def post(self, request, resource_id):
        session = get_object_or_404(
            scoped(ViewerSession), external_id=resource_id, user=request.user
        )
        session.revoked_at = timezone.now()
        session.save()
        audit(
            request.user,
            "viewer.session_revoked",
            session.study,
            detail={"session_id": str(session.external_id)},
        )
        response = Response(status=204)
        response.delete_cookie(
            "care_imaging_viewer_" + session.external_id.hex,
            path="/",
            samesite="Strict",
        )
        return response


class ArchiveHealthView(ImagingAPIView):
    def get(self, request):
        from .archive import Orthanc, ArchiveError

        if not any(
            facility_allowed(request.user, f, "can_administer_imaging")
            for f in Facility.objects.all()
        ):
            raise PermissionDenied("Imaging administration permission is required")
        try:
            health = Orthanc(archive_config()).health()
        except ArchiveError:
            return Response(
                {"status": "unavailable", "archive_id": archive_config().archive_id},
                status=503,
            )
        return Response(
            {
                "status": "healthy",
                "archive_id": archive_config().archive_id,
                "version": health.get("version", health.get("Version", "")),
                "pending_reconciliation": scoped(ReconciliationCase)
                .filter(state="open")
                .count(),
                "retained_uploads": scoped(IngestSession).count(),
                "purge_supported": False,
            }
        )


class ImagingAuditView(ImagingAPIView):
    def get(self, request):
        # Audit event IDs can span facilities; only deployment superuser may inspect
        # global operational audit until a facility-specific audit projection exists.
        if not request.user.is_superuser:
            raise PermissionDenied("Deployment audit administration is required")
        rows = [
            {
                "id": str(e.external_id),
                "action": e.action,
                "resource_id": e.resource_id,
                "outcome": e.outcome,
                "timestamp": e.created_date,
                "correlation_id": e.correlation_id,
            }
            for e in scoped(AuditEvent).order_by("-created_date")[:200]
        ]
        return Response(page(request, rows))


class DevicesView(ImagingAPIView):
    def get(self, request):
        from care.emr.models.device import Device

        qs = Device.objects.select_related("facility", "current_location")
        if value := request.query_params.get("facility"):
            qs = qs.filter(facility__external_id=value)
        rows = [
            {
                "id": str(d.external_id),
                "name": d.user_friendly_name or d.registered_name or d.model_number,
                "modality": (d.metadata or {}).get("modality", ""),
                "status": d.status,
                "availability_status": d.availability_status,
                "facility": facility(d.facility),
                "location": d.current_location.name if d.current_location_id else None,
                "networking_validated": False,
            }
            for d in bounded(qs)
            if facility_allowed(request.user, d.facility, "can_list_devices")
        ]
        return Response(page(request, rows))


from .schema import annotate_views  # noqa: E402

annotate_views(globals())
