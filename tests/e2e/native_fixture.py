"""Fresh synthetic clinical records for the native CARE imaging journey.

Run ``prepare(seed_path, output_path)`` through the isolated CARE management
shell. This helper never changes a pre-existing patient, order, location,
procedure or device. All records are generated; the baseline seed is read-only.
The native Procedure starts as ``unknown`` to prove image custody cannot mark
clinical performance completed. The live test must explicitly document its
completion through CARE's own Procedure API.
"""

import json
from datetime import date
from pathlib import Path
import uuid


def prepare(seed_path, output_path):
    from django.db import transaction
    from django.utils import timezone
    from model_bakery import baker

    from care.emr.models import (
        ActivityDefinition,
        Device,
        Encounter,
        Patient,
        Procedure,
        ServiceRequest,
        ValueSet,
    )
    from care.emr.models.encounter import EncounterOrganization
    from care.emr.models.location import FacilityLocation
    from care.emr.resources.common.coding import Coding
    from care.facility.models.facility import Facility
    from care.users.models import User
    from care_imaging.models import ImagingOrder, ProcedureStep
    from care_imaging.protocols import require_protocol
    from care_imaging.tenancy import setting, tenant_id

    seed_path, output_path = Path(seed_path), Path(output_path)
    seed = json.loads(seed_path.read_text())
    if (
        str(setting("CARE_IMAGING_ALLOW_SYNTHETIC_SEED", "")).lower() != "true"
        or not tenant_id().startswith("synthetic-")
        or seed.get("synthetic_only") is not True
        or seed.get("tenant_id") != tenant_id()
    ):
        raise RuntimeError(
            "An explicitly enabled matching synthetic deployment is required"
        )
    if output_path.exists():
        raise RuntimeError(
            "Choose a fresh output path; existing fixtures are preserved"
        )

    actor = User.objects.get(external_id=seed["user_id"], username="imaging.demo")
    facility = Facility.objects.get(external_id=seed["facility_id"])
    source = ServiceRequest.objects.select_related(
        "activity_definition", "healthcare_service", "encounter"
    ).get(external_id=seed["service_request_id"], facility=facility)
    require_protocol(source)
    run_id = uuid.uuid4().hex
    code = {
        "system": "http://snomed.info/sct",
        "code": "77477000",
        "display": "Computed tomography",
    }
    report_code = {
        "system": "http://loinc.org",
        "code": "24727-0",
        "display": "CT Head WO contrast",
    }
    for slug, coding in (
        ("system-procedure-code", code),
        ("system-observation", report_code),
    ):
        if not ValueSet.objects.get(slug=slug).lookup(Coding.model_validate(coding)):
            raise RuntimeError(
                "The configured clinical code is not in CARE's actual valueset"
            )

    with transaction.atomic():
        before = {
            "imaging_orders": ImagingOrder.objects.count(),
            "procedure_steps": ProcedureStep.objects.count(),
        }
        location = baker.make(
            FacilityLocation,
            facility=facility,
            name="Synthetic native CT " + run_id[:8],
            description="Generated native-flow acceptance location",
            status="active",
            operational_status="U",
            system_availability_status="available",
            mode="kind",
            form="area",
            created_by=actor,
        )
        activity = ActivityDefinition.objects.create(
            facility=facility,
            slug=ActivityDefinition.calculate_slug_from_facility(
                facility.external_id, "native-imaging-" + run_id
            ),
            title="Synthetic CT head without contrast",
            classification="imaging",
            status="active",
            description="Generated native CARE imaging acceptance catalogue",
            usage="Synthetic software verification only",
            kind=source.activity_definition.kind,
            code=source.activity_definition.code,
            body_site=source.activity_definition.body_site,
            healthcare_service=source.healthcare_service,
            specimen_requirements=[],
            observation_result_requirements=[],
            diagnostic_report_codes=[report_code],
            locations=[location.id],
            created_by=actor,
        )

        def patient(label):
            return baker.make(
                Patient,
                name=f"Native {label} Synthetic {run_id[:8]}",
                gender="female",
                year_of_birth=1990,
                date_of_birth=date(1990, 1, 1),
                phone_number="+919999990099",
                blood_group="O_positive",
                instance_identifiers=[],
                created_by=actor,
            )

        def encounter(subject):
            row = baker.make(
                Encounter,
                patient=subject,
                facility=facility,
                status="in_progress",
                # CARE's actual EncounterCreateSpec establishes this shape
                # (care/emr/resources/encounter/spec.py:98), beyond ORM defaults.
                status_history={
                    "history": [
                        {
                            "status": "in_progress",
                            "moved_at": timezone.now().isoformat(),
                        }
                    ]
                },
                period={"start": timezone.now().isoformat()},
                care_team=[],
                encounter_class="amb",
                priority="routine",
                created_by=actor,
            )
            EncounterOrganization.objects.create(
                encounter=row,
                organization=facility.default_internal_organization,
                created_by=actor,
            )
            return row

        subject = patient("Patient")
        visit = encounter(subject)
        other_visit = encounter(subject)
        other_patient = patient("Other Patient")
        other_patient_visit = encounter(other_patient)
        requests = {}
        for label, state, forbidden in (
            ("active", "active", False),
            ("draft", "draft", False),
            ("revoked", "revoked", False),
            ("do_not_perform", "active", True),
        ):
            requests[label] = ServiceRequest.objects.create(
                patient=subject,
                facility=facility,
                encounter=visit,
                title="Synthetic native CT request " + label,
                category="imaging",
                status=state,
                intent="order",
                priority="stat" if label == "active" else "routine",
                do_not_perform=forbidden,
                locations=[location.id],
                activity_definition=activity,
                code=activity.code,
                body_site=activity.body_site,
                healthcare_service=source.healthcare_service,
                requester=actor,
                created_by=actor,
                note="Generated software acceptance data, no clinical interpretation",
            )

        def procedure(subject, visit, status):
            return Procedure.objects.create(
                patient=subject,
                encounter=visit,
                status=status,
                code=code,
                occurrence={"occurrence_datetime": timezone.now().isoformat()},
                recorded_date=timezone.now(),
                is_primary_source=False,
                note="Generated historical-procedure fixture",
                created_by=actor,
            )

        native_procedure = procedure(subject, visit, "unknown")
        wrong_visit_procedure = procedure(subject, other_visit, "completed")
        wrong_patient_procedure = procedure(
            other_patient, other_patient_visit, "completed"
        )
        device = baker.make(
            Device,
            facility=facility,
            status="active",
            availability_status="available",
            created_by=actor,
        )
        after = {
            "imaging_orders": ImagingOrder.objects.count(),
            "procedure_steps": ProcedureStep.objects.count(),
        }
        if after != before:
            raise RuntimeError(
                "Native requests must not materialize a parallel imaging workflow"
            )
        result = {
            "synthetic_only": True,
            "tenant_id": tenant_id(),
            "run_id": run_id,
            "facility_id": str(facility.external_id),
            "location_id": str(location.external_id),
            "patient_id": str(subject.external_id),
            "encounter_id": str(visit.external_id),
            "service_request_id": str(requests["active"].external_id),
            "excluded_request_ids": {
                label: str(row.external_id)
                for label, row in requests.items()
                if label != "active"
            },
            "procedure_id": str(native_procedure.external_id),
            "procedure_initial_status": native_procedure.status,
            "wrong_encounter_procedure_id": str(wrong_visit_procedure.external_id),
            "wrong_patient_procedure_id": str(wrong_patient_procedure.external_id),
            "device_id": str(device.external_id),
            "activity_definition_id": str(activity.external_id),
            "activity_definition_slug": activity.slug,
            "required_protocol_mapping": {
                str(activity.external_id): {"modality": "CT"}
            },
            "diagnostic_report_code": report_code,
            "legacy_counts_before": before,
            "legacy_counts_after": after,
            "procedure_code": code,
            "source_issuer": setting("CARE_IMAGING_PATIENT_ID_ISSUER", ""),
        }
        output_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        output_path.write_text(json.dumps(result, indent=2) + "\n")
        output_path.chmod(0o600)
    return result


def audit(fixture_path):
    """Read back ORM evidence after the real network/browser journey."""
    from care.emr.models import DiagnosticReport, Procedure, ServiceRequest
    from care_imaging.models import (
        ImagingOrder,
        ProcedureStep,
        ReportStudyLink,
        SOPReceipt,
    )
    from care_imaging.tenancy import tenant_id

    path = Path(fixture_path)
    fixture = json.loads(path.read_text())
    if (
        fixture.get("synthetic_only") is not True
        or fixture.get("tenant_id") != tenant_id()
    ):
        raise RuntimeError("Fixture does not identify this synthetic deployment")
    source = ServiceRequest.objects.get(external_id=fixture["service_request_id"])
    if ImagingOrder.objects.filter(service_request=source).exists():
        raise AssertionError("The native journey created a parallel imaging order")
    counts = {
        "imaging_orders": ImagingOrder.objects.count(),
        "procedure_steps": ProcedureStep.objects.count(),
    }
    if counts != fixture["legacy_counts_before"]:
        raise AssertionError(
            "The native-only proof unexpectedly materialized legacy workflow records"
        )
    procedure = Procedure.objects.get(external_id=fixture["procedure_id"])
    if (
        procedure.patient_id != source.patient_id
        or procedure.encounter_id != source.encounter_id
    ):
        raise AssertionError("The native Procedure identity changed")
    reports = DiagnosticReport.objects.filter(service_request=source)
    finals = reports.filter(status="final")
    if finals.count() != 1:
        raise AssertionError(
            "Expected exactly one final native report for this fresh request"
        )
    final = finals.get()
    links = ReportStudyLink.objects.filter(report=final)
    if not links.exists():
        raise AssertionError(
            "Native report finalization did not preserve image provenance"
        )
    snapshots = [link.meta.get("source_snapshot") for link in links]
    if not all(snapshots):
        raise AssertionError("A final report source snapshot is missing")
    receipt_counts = []
    for snapshot in snapshots:
        if (
            snapshot["service_request_id"] != fixture["service_request_id"]
            or snapshot["procedure_id"] != fixture["procedure_id"]
        ):
            raise AssertionError(
                "Final report source has a different native clinical identity"
            )
        ids = snapshot["receipt_ids"]
        if SOPReceipt.objects.filter(
            external_id__in=ids, verified_at__isnull=False
        ).count() != len(ids):
            raise AssertionError(
                "Final source refers to missing/unverified custody receipts"
            )
        if len(ids) != snapshot["instance_count"]:
            raise AssertionError(
                "Final snapshot instance count differs from its receipt set"
            )
        receipt_counts.append(len(ids))
    return {
        "synthetic_only": True,
        "tenant_id": tenant_id(),
        "service_request_id": str(source.external_id),
        "legacy_workflow_counts_unchanged": True,
        "native_procedure_id": str(procedure.external_id),
        "native_procedure_status": procedure.status,
        "native_final_report_id": str(final.external_id),
        "native_final_report_category": final.category,
        "native_request_status": source.status,
        "final_source_receipt_counts": receipt_counts,
        "report_study_link_count": links.count(),
        "final_source_snapshots_present": True,
    }
