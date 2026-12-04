"""Narrow synthetic deployment configuration; never reruns clinical fixtures."""

import json
import os
from pathlib import Path
import secrets
import tempfile

from django.core.management.base import BaseCommand, CommandError

from care.emr.models import ActivityDefinition
from care.emr.models.organization import FacilityOrganizationUser
from care.facility.models.facility import Facility
from care.security.models import RoleModel
from care.users.models import User
from care_imaging.management.commands.seed_imaging_synthetic import fixed_id
from care_imaging.models import ImagingOrder
from care_imaging.protocols import synchronize_order_configuration
from care_imaging.tenancy import scoped, setting, tenant_id


def private_write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temp = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(descriptor, "w") as stream:
            json.dump(value, stream, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


class Command(BaseCommand):
    help = "Configure only the existing six synthetic catalogue protocols; optionally add an isolated Staff test user"

    def add_arguments(self, parser):
        parser.add_argument("--staff-output")

    def handle(self, *args, **options):
        if str(
            setting("CARE_IMAGING_ALLOW_SYNTHETIC_SEED", "")
        ).lower() != "true" or tenant_id() not in {"synthetic-a", "synthetic-b"}:
            raise CommandError("Explicit isolated synthetic deployment is required")
        if ImagingOrder.objects.exclude(tenant_id=tenant_id()).exists():
            raise CommandError("Clinical database deployment binding does not match")
        path = setting("CARE_IMAGING_PROTOCOLS_FILE", "")
        if not path:
            raise CommandError("A trusted protocol file path is required")
        facility = Facility.objects.get(external_id=fixed_id("facility"))
        identifiers = [fixed_id(f"activity-{index}") for index in range(6)]
        rows = ActivityDefinition.objects.filter(
            external_id__in=identifiers, facility=facility, classification="imaging"
        )
        if rows.count() != 6:
            raise CommandError("The exact existing synthetic catalogue is required")
        private_write(
            path,
            {
                "tenant_id": tenant_id(),
                "protocols": {str(row.external_id): {"modality": "CT"} for row in rows},
            },
        )
        for order in scoped(ImagingOrder).select_related(
            "service_request__activity_definition"
        ):
            synchronize_order_configuration(order)
        if options["staff_output"]:
            output = Path(options["staff_output"])
            previous = json.loads(output.read_text()) if output.exists() else {}
            if previous and (
                previous.get("tenant_id") != tenant_id()
                or not previous.get("synthetic_only")
            ):
                raise CommandError("Staff fixture belongs to another deployment")
            password = previous.get("password") or secrets.token_urlsafe(24)
            user, created = User.objects.get_or_create(
                username="imaging.technician",
                defaults={
                    "external_id": fixed_id("technician-user"),
                    "first_name": "Synthetic",
                    "last_name": "Technician",
                    "user_type": "staff",
                    "is_active": True,
                    "is_staff": False,
                    "is_superuser": False,
                },
            )
            if user.external_id != fixed_id("technician-user") or user.is_superuser:
                raise CommandError("Refusing to modify an unrelated user")
            if created:
                user.set_password(password)
                user.save()
            elif not user.check_password(password):
                raise CommandError(
                    "Staff fixture credential does not match existing user"
                )
            FacilityOrganizationUser.objects.get_or_create(
                organization=facility.default_internal_organization,
                user=user,
                defaults={"role": RoleModel.objects.get(name="Staff")},
            )
            private_write(
                output,
                {
                    "synthetic_only": True,
                    "tenant_id": tenant_id(),
                    "facility_id": str(facility.external_id),
                    "username": user.username,
                    "password": password,
                    "user_id": str(user.external_id),
                },
            )
        self.stdout.write(
            "Configured existing synthetic protocols and operational caches; clinical records unchanged"
        )
