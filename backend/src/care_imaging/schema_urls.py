"""Generate plugin contracts without treating unrelated host APIs as this artifact."""

from django.urls import include, path

urlpatterns = [path("api/care_imaging/", include("care_imaging.urls"))]
