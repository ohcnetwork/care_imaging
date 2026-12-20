from django.apps import AppConfig
from django.conf import settings


class CareImagingConfig(AppConfig):
    name = "care_imaging"
    verbose_name = "CARE Imaging"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self):
        from . import signals  # noqa: F401
        from .permissions import ImagingPermissions
        from care.security.permissions.base import PermissionController

        PermissionController.register_permission_handler(ImagingPermissions)
        # CARE loads plugins as Django apps before constructing its request handler.
        middleware = "care_imaging.middleware.viewer_logout"
        if middleware not in settings.MIDDLEWARE:
            settings.MIDDLEWARE = [*settings.MIDDLEWARE, middleware]
