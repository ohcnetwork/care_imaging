"""Explicitly opt-in synthetic integration data, never a production fixture loader."""

from datetime import date, timedelta
import hashlib
import json
from pathlib import Path
import secrets
import uuid

from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.core.files import File
from django.utils import timezone

from care.emr.models import (
    ActivityDefinition,
    HealthcareService,
    Device,
    DiagnosticReport,
    Encounter,
    Patient,
    ServiceRequest,
)
from care.emr.models.patient import PatientIdentifier, PatientIdentifierConfig
from care.facility.models.facility import Facility
from care.users.models import PlugConfig, User
from care_imaging.domain import ensure_order, schedule, transition
from care_imaging.ingestion import ingest_file, resolve_case
from care_imaging.models import ImagingOrder, ReconciliationCase
from care_imaging.tenancy import scoped, setting, tenant_id


def fixed_id(name):
    return uuid.UUID(
        bytes=hashlib.sha256(("care-imaging-synthetic:" + name).encode()).digest()[:16],
        version=4,
    )


class Command(BaseCommand):
    help = "Create generated patients and real image/report workflow in an explicitly enabled synthetic deployment"

    def add_arguments(self, parser):
        parser.add_argument("--fixture-dir", required=True)
        parser.add_argument("--output", required=True)
        parser.add_argument("--backend-url", default="http://127.0.0.1:9000")
        parser.add_argument("--metadata-only", action="store_true")

    def handle(self, *args, **options):
        if str(
            setting("CARE_IMAGING_ALLOW_SYNTHETIC_SEED", "")
        ).lower() != "true" or not tenant_id().startswith("synthetic-"):
            raise CommandError(
                "Synthetic seeding requires explicit enabled synthetic deployment"
            )
        if ImagingOrder.objects.exclude(tenant_id=tenant_id()).exists():
            raise CommandError(
                "Refusing synthetic seeding: database is already bound to another imaging tenant"
            )
        from model_bakery import baker

        output = Path(options["output"])
        output.parent.mkdir(parents=True, exist_ok=True)
        previous = json.loads(output.read_text()) if output.exists() else {}
        password = previous.get("password") or secrets.token_urlsafe(20)
        user, created = User.objects.get_or_create(
            username="imaging.demo",
            defaults={
                "external_id": fixed_id("demo-user"),
                "first_name": "Ananya",
                "last_name": "Shah",
                "prefix": "Dr.",
                "email": "imaging@example.invalid",
                "phone_number": "+919999999001",
                "gender": "female",
                "user_type": "doctor",
                "is_active": True,
                "is_staff": True,
                "is_superuser": False,
            },
        )
        if user.external_id != fixed_id("demo-user") or user.is_superuser:
            raise CommandError("Refusing to modify an unrelated existing user")
        if not user.check_password(password):
            user.set_password(password)
            user.save()
        call_command("sync_permissions_roles", verbosity=0)
        facility = Facility.objects.filter(external_id=fixed_id("facility")).first()
        if facility is None:
            facility = baker.make(
                Facility,
                external_id=fixed_id("facility"),
                name="CARE Medical Centre · Synthetic",
                address="Radiology training centre · Demonstration data only",
                created_by=user,
            )
        identifier_config, _ = PatientIdentifierConfig.objects.get_or_create(
            external_id=fixed_id("patient-identifier-config"),
            defaults={
                "status": "active",
                "config": {
                    "use": "official",
                    "description": "Generated synthetic integration identifiers",
                    "system": "urn:care-imaging:synthetic",
                    "required": False,
                    "unique": True,
                    "regex": "^[A-Z0-9-]{1,64}$",
                    "display": "Synthetic patient ID",
                    "retrieve_config": {},
                },
            },
        )
        service, _ = HealthcareService.objects.get_or_create(
            external_id=fixed_id("healthcare-service"),
            defaults={
                "facility": facility,
                "name": "Diagnostic Imaging · Synthetic",
                "service_type": {
                    "system": "urn:care-imaging:synthetic",
                    "code": "imaging",
                    "display": "Synthetic imaging service",
                },
                "extra_details": "Synthetic software validation only",
                "managing_organization": facility.default_internal_organization,
                "created_by": user,
            },
        )
        rows = [
            (
                "Asha Mehta · Synthetic",
                "female",
                1984,
                "CT head without contrast",
                "routine",
            ),
            (
                "Arjun Nair · Synthetic",
                "male",
                1971,
                "CT head without contrast",
                "stat",
            ),
            (
                "Mira Sen · Synthetic",
                "female",
                1993,
                "CT chest without contrast",
                "urgent",
            ),
            ("Rohan Das · Synthetic", "male", 1967, "CT abdomen and pelvis", "routine"),
            (
                "Leela Iyer · Synthetic",
                "female",
                1958,
                "CT paranasal sinuses",
                "routine",
            ),
            (
                "Dev Malhotra · Synthetic",
                "male",
                1989,
                "CT head without contrast",
                "asap",
            ),
        ]
        from care_imaging.management.commands.configure_imaging_synthetic import (
            private_write,
        )

        protocol_path = setting("CARE_IMAGING_PROTOCOLS_FILE", "")
        if not protocol_path:
            raise CommandError("Synthetic setup requires a trusted protocol file path")
        private_write(
            protocol_path,
            {
                "tenant_id": tenant_id(),
                "protocols": {
                    str(fixed_id(f"activity-{index}")): {"modality": "CT"}
                    for index in range(6)
                },
            },
        )
        orders = []
        for index, (name, gender, year, title, priority) in enumerate(rows):
            patient, _ = Patient.objects.get_or_create(
                external_id=fixed_id(f"patient-{index}"),
                defaults={
                    "name": name,
                    "gender": gender,
                    "year_of_birth": year,
                    "date_of_birth": date(year, 4, 12),
                    "phone_number": f"+9199999991{index:02d}",
                    "blood_group": "O_positive",
                    "instance_identifiers": [],
                },
            )
            PatientIdentifier.objects.get_or_create(
                patient=patient,
                config=identifier_config,
                defaults={
                    "value": "CARE-IMAGING-SYNTHETIC-001"
                    if index == 0
                    else f"SYNTHETIC-{index:03d}",
                    "created_by": user,
                },
            )
            patient.build_instance_identifiers()
            patient.save(update_fields=["instance_identifiers"])
            activity, _ = ActivityDefinition.objects.get_or_create(
                external_id=fixed_id(f"activity-{index}"),
                defaults={
                    "facility": facility,
                    "slug": ActivityDefinition.calculate_slug_from_facility(
                        facility.external_id, f"synthetic-ct-{index}"
                    ),
                    "title": title,
                    "classification": "imaging",
                    "status": "active",
                    "kind": "service_request",
                    "description": "Generated synthetic procedure; not a clinical protocol",
                    "usage": "Software integration testing only",
                    "code": {
                        "system": "urn:care-imaging:synthetic-procedures",
                        "code": f"CT-TEST-{index}",
                        "display": title + " · Synthetic",
                    },
                    "healthcare_service": service,
                    "diagnostic_report_codes": [],
                    "created_by": user,
                },
            )
            encounter, _ = Encounter.objects.get_or_create(
                external_id=fixed_id(f"encounter-{index}"),
                defaults={
                    "patient": patient,
                    "facility": facility,
                    "status": "in_progress",
                    "encounter_class": "amb",
                    "priority": "routine",
                    "status_history": {
                        "history": [
                            {
                                "status": "in_progress",
                                "moved_at": timezone.now().isoformat(),
                            }
                        ]
                    },
                    "created_by": user,
                },
            )
            if "history" not in encounter.status_history:
                encounter.status_history = {
                    "history": [
                        {
                            "status": encounter.status,
                            "moved_at": timezone.now().isoformat(),
                        }
                    ]
                }
                encounter.save(update_fields=["status_history"])
            sr, _ = ServiceRequest.objects.get_or_create(
                external_id=fixed_id(f"request-{index}"),
                defaults={
                    "patient": patient,
                    "facility": facility,
                    "encounter": encounter,
                    "title": title,
                    "category": "imaging",
                    "status": "active",
                    "intent": "order",
                    "priority": priority,
                    "requester": user,
                    "created_by": user,
                    "note": "Generated synthetic workflow record; not clinical guidance",
                },
            )
            if (
                sr.activity_definition_id != activity.id
                or sr.healthcare_service_id != service.id
            ):
                sr.activity_definition, sr.healthcare_service = activity, service
                sr.save(update_fields=["activity_definition", "healthcare_service"])
            order = ensure_order(sr, user)
            synthetic_accession = f"SYNTHETIC{index + 1:03d}"
            if order.accession != synthetic_accession:
                if order.study_links.exists():
                    raise CommandError(
                        "Refusing to change a synthetic accession after acquisition"
                    )
                order.accession = synthetic_accession
                order.save(update_fields=["accession"])
            orders.append(order)
            if index in (2, 3) and order.status == "requested":
                schedule(
                    order,
                    user,
                    timezone.now() + timedelta(hours=index),
                    station="CT Room 1",
                )
            if index == 4 and order.status == "requested":
                transition(order, user, "arrived", "Synthetic arrival recorded")
            if index == 5 and order.status == "requested":
                transition(
                    order, user, "on_hold", "Synthetic administrative review pending"
                )
        if options["metadata_only"]:
            self.stdout.write(
                "Updated synthetic catalogue and source patient identifiers; workflow and private credentials preserved"
            )
            return
        order = orders[0]
        fixture_dir = Path(options["fixture_dir"])
        for path in sorted(fixture_dir.glob("*.dcm")):
            with path.open("rb") as source:
                ingest_file(
                    user,
                    File(source, name=path.name),
                    facility,
                    order,
                    "synthetic-seed:" + path.name,
                )
        cases = scoped(ReconciliationCase).filter(
            state="open", study__isnull=False, kind="identity_review"
        )
        for case in cases:
            resolve_case(
                case,
                order,
                user,
                "Explicit synthetic fixture review: mathematical phantom linked to the generated patient, no real patient data",
            )
        study = order.study_links.select_related("study").first().study
        from care_imaging.archive import Orthanc
        from care_imaging.tenancy import archive_config

        summary = Orthanc(archive_config()).study_summary(study.study_uid)
        from care_imaging.models import SOPReceipt

        if (
            scoped(SOPReceipt).filter(study_uid=study.study_uid).count()
            != summary["instance_count"]
        ):
            raise CommandError("Synthetic receipt verification incomplete")
        # Seed an actual acquisition/QC workflow using the same domain transitions.
        study.availability, study.summary_updated_at = "available", timezone.now()
        study.save()
        order.refresh_from_db()
        for state in ["arrived", "acquiring", "acquired", "qc"]:
            if state in __import__(
                "care_imaging.domain", fromlist=["TRANSITIONS"]
            ).TRANSITIONS.get(order.status, []):
                order = transition(
                    order, user, state, "Synthetic integration workflow progression"
                )
        if order.status == "qc":
            order.qc_approved_at, order.qc_approved_by = timezone.now(), user
            order.save()
            order = transition(
                order, user, "reporting", "Synthetic acquisition and QC reviewed"
            )
        report, _ = DiagnosticReport.objects.get_or_create(
            external_id=fixed_id("report"),
            defaults={
                "facility": facility,
                "patient": order.service_request.patient,
                "encounter": order.service_request.encounter,
                "service_request": order.service_request,
                "status": "preliminary",
                "category": {
                    "system": "http://terminology.hl7.org/CodeSystem/v2-0074",
                    "code": "RAD",
                    "display": "Radiology",
                },
                "conclusion": "Synthetic CT phantom demonstrates a grayscale ramp and two geometric inserts. No patient diagnosis is represented.",
                "note": "Synthetic data for software integration testing only.",
                "created_by": user,
            },
        )
        from care_imaging.models import ReportStudyLink

        ReportStudyLink.objects.get_or_create(
            report=report,
            study=study,
            defaults={"tenant_id": tenant_id(), "created_by": user},
        )
        if not Device.objects.filter(external_id=fixed_id("ct-device")).exists():
            baker.make(
                Device,
                external_id=fixed_id("ct-device"),
                facility=facility,
                user_friendly_name="CT Room 1 · Synthetic",
                registered_name="Synthetic CT station",
                status="active",
                availability_status="available",
                metadata={"modality": "CT"},
                created_by=user,
            )
        PlugConfig.objects.update_or_create(
            slug="care_imaging_fe",
            defaults={"meta": {"url": "/imaging-plugin/assets/remoteEntry.js"}},
        )
        from django.core.cache import cache

        cache.delete("care_plug_viewset_list")
        manifest = {
            "synthetic_only": True,
            "tenant_id": tenant_id(),
            "username": user.username,
            "password": password,
            "user_id": str(user.external_id),
            "facility_id": str(facility.external_id),
            "order_id": str(order.external_id),
            "imaging_order_id": str(order.external_id),
            "accession": order.accession,
            "fresh_order_id": str(orders[1].external_id),
            "fresh_service_request_id": str(orders[1].service_request.external_id),
            "fresh_patient_id": str(orders[1].service_request.patient.external_id),
            "fresh_accession": orders[1].accession,
            "service_request_id": str(order.service_request.external_id),
            "patient_id": str(order.service_request.patient.external_id),
            "study_id": str(study.external_id),
            "study_uid": study.study_uid,
            "report_id": str(report.external_id),
            "backend_url": options["backend_url"],
            "order_ids": [str(o.external_id) for o in orders],
        }
        output.write_text(json.dumps(manifest, indent=2) + "\n")
        output.chmod(0o600)
        self.stdout.write(
            "Created synthetic CARE imaging integration records; credentials saved privately to the requested output"
        )
