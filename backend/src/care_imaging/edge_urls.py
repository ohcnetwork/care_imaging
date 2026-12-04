from django.db import transaction
from django.urls import path

from . import edge

edge_urlpatterns = [
    path(
        "devices/<uuid:resource_id>/edge-credentials/",
        edge.DeviceCredentialsView.as_view(),
    ),
    path(
        "edge-credentials/<uuid:resource_id>/revoke/",
        edge.RevokeCredentialView.as_view(),
    ),
    path("edge/worklist/", edge.EdgeWorklistView.as_view()),
    path(
        "edge/ingestions/",
        transaction.non_atomic_requests(edge.EdgeIngestionsView.as_view()),
    ),
    path("edge/receipts/<uuid:resource_id>/", edge.EdgeReceiptView.as_view()),
    path("edge/status/", edge.EdgeStatusView.as_view()),
    path("edge/mpps/", edge.EdgeMppsView.as_view()),
]
