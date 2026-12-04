from django.apps import AppConfig


class CareImagingConfig(AppConfig):
    name = "care_imaging"
    verbose_name = "CARE Imaging"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self):
        from . import signals  # noqa: F401
        from .permissions import ImagingPermissions
        from care.security.permissions.base import PermissionController

        PermissionController.register_permission_handler(ImagingPermissions)
        from care.emr.registries.diagnostic_report import (
            DiagnosticReportValidationRegistry,
        )
        from .reporting import validate_imaging_final

        DiagnosticReportValidationRegistry.register(
            "care_imaging.available_study", validate_imaging_final
        )
