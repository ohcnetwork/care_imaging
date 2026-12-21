from django.db import transaction
from django.urls import path

from . import views
from .edge_urls import edge_urlpatterns
from .imaging_bundle import ReportBundle, ReportViews
from .key_images import NativeKeyImageView
from .native import (
    NativeProcedureAssociationView,
    NativeRequestImagesView,
    NativeWorklistView,
)
from .tenancy import assistant_configured
from .viewer import DICOMwebView, ViewerConfigView

urlpatterns = [
    path("config/", views.ConfigView.as_view()),
    path("devices/", views.DevicesView.as_view()),
    path("orders/", views.OrdersView.as_view()),
    path("orders/<uuid:resource_id>/", views.OrderView.as_view()),
    path("orders/<uuid:resource_id>/transition/", views.OrderTransitionView.as_view()),
    path("orders/<uuid:resource_id>/schedule/", views.OrderScheduleView.as_view()),
    path("orders/<uuid:resource_id>/assign/", views.OrderAssignView.as_view()),
    path("orders/<uuid:resource_id>/qc/", views.OrderQCView.as_view()),
    path("studies/", views.StudiesView.as_view()),
    path("studies/<uuid:resource_id>/", views.StudyView.as_view()),
    path("studies/<uuid:resource_id>/finalize/", views.StudyFinalizeView.as_view()),
    path(
        "studies/<uuid:resource_id>/archive/",
        views.StudyVisibilityView.as_view(),
        {"operation": "archive"},
    ),
    path(
        "studies/<uuid:resource_id>/restore/",
        views.StudyVisibilityView.as_view(),
        {"operation": "restore"},
    ),
    path("studies/<uuid:resource_id>/holds/", views.StudyHoldsView.as_view()),
    path(
        "studies/<uuid:resource_id>/holds/<uuid:hold_id>/release/",
        views.HoldReleaseView.as_view(),
    ),
    path(
        "studies/<uuid:resource_id>/report-links/", views.ReportStudyLinkView.as_view()
    ),
    path(
        "studies/<uuid:resource_id>/viewer-sessions/", views.ViewerSessionView.as_view()
    ),
    path(
        "viewer-sessions/<uuid:resource_id>/revoke/", views.ViewerRevokeView.as_view()
    ),
    path("viewer/<uuid:session_id>/config.js", ViewerConfigView.as_view()),
    path(
        "viewer/<uuid:session_id>/dicomweb/<path:path>",
        transaction.non_atomic_requests(DICOMwebView.as_view()),
    ),
    path(
        "ingestions/", transaction.non_atomic_requests(views.IngestionsView.as_view())
    ),
    path("ingestions/<uuid:resource_id>/", views.IngestionView.as_view()),
    path(
        "ingestions/<uuid:resource_id>/retry/",
        transaction.non_atomic_requests(views.IngestionRetryView.as_view()),
    ),
    path("reconciliation/", views.ReconciliationView.as_view()),
    path(
        "reconciliation/<uuid:resource_id>/resolve/",
        views.ReconciliationResolveView.as_view(),
    ),
    path("admin/archive-health/", views.ArchiveHealthView.as_view()),
    path("admin/audit/", views.ImagingAuditView.as_view()),
    *edge_urlpatterns,
    path("native/service-requests/", NativeWorklistView.as_view()),
    path(
        "native/service-requests/<uuid:resource_id>/images/",
        NativeRequestImagesView.as_view(),
    ),
    path(
        "native/service-requests/<uuid:resource_id>/key-images/",
        NativeKeyImageView.as_view(),
    ),
    path(
        "native/service-requests/<uuid:resource_id>/studies/<uuid:study_id>/procedure/",
        NativeProcedureAssociationView.as_view(),
    ),
    path(
        "native/service-requests/<uuid:resource_id>/reports/<uuid:report_id>/views/",
        ReportViews.as_view(),
    ),
    path(
        "native/service-requests/<uuid:resource_id>/reports/<uuid:report_id>/fhir/",
        ReportBundle.as_view(),
    ),
]

# Standard deployments have no inference endpoint or model dependencies.
if assistant_configured():
    from .ai.views import NativeImagingAIView

    urlpatterns.append(
        path(
            "native/service-requests/<uuid:resource_id>/imaging-ai/",
            transaction.non_atomic_requests(NativeImagingAIView.as_view()),
        )
    )
