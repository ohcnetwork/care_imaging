import enum

from care.security.permissions.constants import Permission, PermissionContext
from care.security.roles.role import (
    ADMIN_ROLE,
    DOCTOR_ROLE,
    FACILITY_ADMIN_ROLE,
    NURSE_ROLE,
    STAFF_ROLE,
)
from care.security.authorization.base import (
    AuthorizationController,
    AuthorizationHandler,
)
from rest_framework.exceptions import PermissionDenied


class ImagingPermissions(enum.Enum):
    can_manage_imaging_workflow = Permission(
        "Manage imaging fulfillment",
        "Schedule and perform already authorized imaging work without authoring clinical orders or final reports",
        PermissionContext.FACILITY,
        [ADMIN_ROLE, FACILITY_ADMIN_ROLE, DOCTOR_ROLE, NURSE_ROLE, STAFF_ROLE],
    )
    can_import_imaging = Permission(
        "Import clinical images",
        "Upload images to authorized imaging orders",
        PermissionContext.FACILITY,
        [ADMIN_ROLE, FACILITY_ADMIN_ROLE, DOCTOR_ROLE, NURSE_ROLE, STAFF_ROLE],
    )
    can_reconcile_imaging = Permission(
        "Reconcile clinical images",
        "Review patient and order matching with a reason",
        PermissionContext.FACILITY,
        [ADMIN_ROLE, FACILITY_ADMIN_ROLE, DOCTOR_ROLE],
    )
    can_administer_imaging = Permission(
        "Administer imaging",
        "Archive health, legal holds and non-destructive visibility",
        PermissionContext.FACILITY,
        [ADMIN_ROLE, FACILITY_ADMIN_ROLE],
    )


def facility_allowed(user, facility, permission):
    return AuthorizationHandler().check_permission_in_facility_organization(
        [permission],
        user,
        facility=facility,
    )


def service_allowed(user, service_request, write=False):
    # A technician may fulfill an authorized order without receiving authority
    # to author/change the core clinical ServiceRequest or DiagnosticReport.
    if service_request.encounter_id is None:
        readable = facility_allowed(
            user, service_request.facility, "can_read_service_request"
        )
    else:
        readable = AuthorizationController.call(
            "can_read_service_request", user, service_request
        )
    if not readable:
        return False
    return not write or facility_allowed(
        user, service_request.facility, "can_manage_imaging_workflow"
    )


def require_service(user, service_request, write=False):
    if not service_allowed(user, service_request, write):
        raise PermissionDenied("You do not have access to this imaging order")


def require_facility(user, facility, permission):
    if not facility_allowed(user, facility, permission):
        raise PermissionDenied("You do not have permission for this imaging operation")


def patient_clinical_allowed(user, patient, facility, write=False):
    """Actual CARE patient policy plus the facility imaging operation scope.

    A patient is not owned by a facility. CARE grants patient access through
    active encounters, organizations and explicit patient-user roles. Both
    can_view_patient_obj and can_view_clinical_data are therefore required.
    """
    facility_permission = "can_import_imaging" if write else "can_read_service_request"
    return (
        facility_allowed(user, facility, facility_permission)
        and AuthorizationController.call("can_view_patient_obj", user, patient)
        and AuthorizationController.call("can_view_clinical_data", user, patient)
    )
