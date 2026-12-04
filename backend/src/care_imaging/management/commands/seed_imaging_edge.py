"""Create only fresh synthetic source orders for the real facility-edge proof."""

import json
import uuid
from pathlib import Path

from care.emr.models import Device, Patient, ServiceRequest
from care.facility.models.facility import Facility
from care.users.models import User
from django.core.management.base import BaseCommand, CommandError

from care_imaging.domain import ensure_order
from care_imaging.tenancy import setting, tenant_id


class Command(BaseCommand):
    help = "Create a fresh generated edge-test order; never modifies an existing order or patient"

    def add_arguments(self, parser):
        parser.add_argument("--seed", required=True)
        parser.add_argument("--output", required=True)

    def handle(self, *args, **options):
        if str(
            setting("CARE_IMAGING_ALLOW_SYNTHETIC_SEED", "")
        ).lower() != "true" or not tenant_id().startswith("synthetic-"):
            raise CommandError("Explicit synthetic deployment is required")
        seed = json.loads(Path(options["seed"]).read_text())
        if seed.get("tenant_id") != tenant_id() or not seed.get("synthetic_only"):
            raise CommandError("Seed does not match this synthetic deployment")
        user = User.objects.get(external_id=seed["user_id"], username="imaging.demo")
        facility = Facility.objects.get(external_id=seed["facility_id"])
        patient = Patient.objects.get(external_id=seed["patient_id"])
        source = ServiceRequest.objects.select_related("activity_definition").get(
            external_id=seed["service_request_id"], facility=facility
        )
        from care_imaging.protocols import require_protocol

        require_protocol(source)
        device = Device.objects.filter(
            facility=facility, status="active", availability_status="available"
        ).first()
        if not device:
            raise CommandError(
                "Synthetic fixture needs an active available CARE Device"
            )
        service = ServiceRequest.objects.create(
            external_id=uuid.uuid4(),
            patient=patient,
            facility=facility,
            status="active",
            intent="order",
            priority="routine",
            category="imaging",
            activity_definition=source.activity_definition,
            healthcare_service=source.healthcare_service,
            do_not_perform=False,
            title="Synthetic edge acquisition proof",
            requester=user,
            created_by=user,
            note="Fresh generated source order for a local edge test only",
        )
        order = ensure_order(service, user)
        result = {
            "synthetic_only": True,
            "tenant_id": tenant_id(),
            "order_id": str(order.external_id),
            "service_request_id": str(service.external_id),
            "patient_id": str(patient.external_id),
            "facility_id": str(facility.external_id),
            "device_id": str(device.external_id),
            "step_id": str(order.steps.first().external_id),
        }
        output = Path(options["output"])
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(result, indent=2) + "\n")
        output.chmod(0o600)
        self.stdout.write(
            "Created a fresh synthetic edge source order; existing workflow records unchanged"
        )
