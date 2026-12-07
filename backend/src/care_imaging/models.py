"""Clinical summaries and durable evidence. Orthanc remains the instance index."""

import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

from care.emr.models.base import EMRBaseModel
from .tenancy import tenant_id


class TenantModel(EMRBaseModel):
    tenant_id = models.CharField(max_length=80, editable=False, db_index=True)

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        trusted = tenant_id()
        if not self.tenant_id:
            self.tenant_id = trusted
        if self.tenant_id != trusted:
            raise ValidationError("Resource does not belong to this deployment")
        immutable = getattr(self, "IMMUTABLE_FIELDS", ())
        if self.pk:
            original = (
                type(self)
                ._base_manager.filter(pk=self.pk)
                .values("tenant_id", *immutable)
                .first()
            )
            if original is not None:
                if original["tenant_id"] != self.tenant_id:
                    raise ValidationError("Tenant is immutable")
                for name in immutable:
                    if name == "patient_id" and original[name] is None:
                        continue  # Explicit reconciliation may establish the first binding.
                    if original[name] != getattr(self, name):
                        raise ValidationError(
                            "Clinical identity and archive bindings are immutable"
                        )
        for field in self._meta.fields:
            if (
                isinstance(field, models.ForeignKey)
                and isinstance(field.related_model, type)
                and issubclass(field.related_model, TenantModel)
            ):
                related_id = getattr(self, field.attname)
                if related_id is not None:
                    related_tenant = (
                        field.related_model._base_manager.filter(pk=related_id)
                        .values_list("tenant_id", flat=True)
                        .first()
                    )
                    if related_tenant is not None and related_tenant != self.tenant_id:
                        raise ValidationError(
                            "Resource relationships cannot cross tenants"
                        )
        return super().save(*args, **kwargs)


class ImagingOrder(TenantModel):
    IMMUTABLE_FIELDS = ("facility_id", "service_request_id")
    service_request = models.OneToOneField(
        "emr.ServiceRequest",
        on_delete=models.PROTECT,
        related_name="imaging_fulfillment",
    )
    facility = models.ForeignKey("facility.Facility", on_delete=models.PROTECT)
    accession = models.CharField(max_length=16)
    issuer = models.CharField(max_length=64, default="CARE")
    modality = models.CharField(max_length=16, default="", blank=True)
    status = models.CharField(max_length=24, default="requested", db_index=True)
    priority = models.CharField(max_length=16, default="routine", db_index=True)
    assigned_to = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True
    )
    notes = models.TextField(blank=True)
    revision = models.PositiveIntegerField(default=1)
    qc_approved_at = models.DateTimeField(null=True, blank=True)
    qc_approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="imaging_qc_approved",
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["tenant_id", "facility", "issuer", "accession"],
                name="ci_order_accession_unique",
            )
        ]
        ordering = ["created_date"]


class ProcedureStep(TenantModel):
    order = models.ForeignKey(
        ImagingOrder, on_delete=models.PROTECT, related_name="steps"
    )
    station = models.CharField(max_length=64, blank=True)
    modality = models.CharField(max_length=16)
    scheduled_at = models.DateTimeField(null=True, blank=True)
    scheduled_end = models.DateTimeField(null=True, blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    ended_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=24, default="requested")
    device = models.ForeignKey(
        "emr.Device", on_delete=models.PROTECT, null=True, blank=True
    )


class ImagingStudy(TenantModel):
    IMMUTABLE_FIELDS = ("facility_id", "archive_id", "study_uid", "patient_id")
    patient = models.ForeignKey(
        "emr.Patient", on_delete=models.PROTECT, null=True, blank=True
    )
    facility = models.ForeignKey("facility.Facility", on_delete=models.PROTECT)
    archive_id = models.CharField(max_length=80, editable=False)
    study_uid = models.CharField(max_length=64)
    modality = models.CharField(max_length=16, blank=True)
    description = models.CharField(max_length=128, blank=True)
    availability = models.CharField(max_length=24, default="quarantined", db_index=True)
    series_count = models.PositiveIntegerField(default=0)
    instance_count = models.PositiveIntegerField(default=0)
    summary_updated_at = models.DateTimeField(null=True, blank=True)
    acquisition_date = models.CharField(max_length=8, blank=True)
    provenance = models.JSONField(default=dict)
    hidden_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["tenant_id", "archive_id", "study_uid"],
                name="ci_study_archive_uid_unique",
            )
        ]
        ordering = ["-created_date"]


class OrderStudyLink(TenantModel):
    IMMUTABLE_FIELDS = ("order_id", "study_id")
    order = models.ForeignKey(
        ImagingOrder, on_delete=models.PROTECT, related_name="study_links"
    )
    study = models.ForeignKey(
        ImagingStudy, on_delete=models.PROTECT, related_name="order_links"
    )
    method = models.CharField(max_length=32)
    reason = models.TextField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["order", "study"], name="ci_order_study_unique"
            )
        ]


class ReportStudyLink(TenantModel):
    IMMUTABLE_FIELDS = ("report_id", "study_id")
    report = models.ForeignKey("emr.DiagnosticReport", on_delete=models.PROTECT)
    study = models.ForeignKey(ImagingStudy, on_delete=models.PROTECT)

    def save(self, *args, **kwargs):
        if self.pk:
            original = (
                type(self)
                .objects.filter(pk=self.pk)
                .values_list("meta", flat=True)
                .first()
                or {}
            )
            frozen = original.get("source_snapshot")
            if frozen and self.meta.get("source_snapshot") != frozen:
                raise ValidationError("Final report source snapshot is immutable")
        return super().save(*args, **kwargs)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["report", "study"], name="ci_report_study_unique"
            )
        ]


class IngestSession(TenantModel):
    native_request = models.ForeignKey(
        "care_imaging.NativeRequest", on_delete=models.PROTECT, null=True, blank=True
    )
    order = models.ForeignKey(
        ImagingOrder, on_delete=models.PROTECT, null=True, blank=True
    )
    facility = models.ForeignKey("facility.Facility", on_delete=models.PROTECT)
    state = models.CharField(max_length=24, default="receiving")
    source = models.CharField(max_length=24, default="manual_upload")
    idempotency_key = models.CharField(max_length=128, blank=True)
    checksum = models.CharField(max_length=64, blank=True)
    byte_count = models.PositiveBigIntegerField(default=0)
    detail = models.CharField(max_length=128, blank=True)
    study = models.ForeignKey(
        ImagingStudy, on_delete=models.PROTECT, null=True, blank=True
    )
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["tenant_id", "created_by", "idempotency_key"],
                condition=~models.Q(idempotency_key=""),
                name="ci_ingest_idempotency_unique",
            )
        ]


class SOPReceipt(TenantModel):
    IMMUTABLE_FIELDS = (
        "archive_id",
        "study_uid",
        "series_uid",
        "sop_uid",
        "checksum",
        "archive_instance_id",
        "byte_count",
    )
    ingest = models.ForeignKey(
        IngestSession, on_delete=models.PROTECT, related_name="receipts"
    )
    archive_id = models.CharField(max_length=80)
    study_uid = models.CharField(max_length=64)
    series_uid = models.CharField(max_length=64)
    sop_uid = models.CharField(max_length=64)
    checksum = models.CharField(max_length=64)
    byte_count = models.PositiveBigIntegerField()
    archive_instance_id = models.CharField(max_length=80)
    verified_at = models.DateTimeField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["tenant_id", "archive_id", "sop_uid"],
                name="ci_sop_receipt_unique",
            )
        ]


class ReconciliationCase(TenantModel):
    facility = models.ForeignKey("facility.Facility", on_delete=models.PROTECT)
    ingest = models.ForeignKey(IngestSession, on_delete=models.PROTECT)
    study = models.ForeignKey(
        ImagingStudy, on_delete=models.PROTECT, null=True, blank=True
    )
    kind = models.CharField(max_length=32)
    state = models.CharField(max_length=16, default="open")
    reason = models.TextField()
    identifiers = models.JSONField(default=dict)
    resolved_at = models.DateTimeField(null=True, blank=True)
    resolved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True
    )
    resolution_reason = models.TextField(blank=True)


class ViewerSession(TenantModel):
    IMMUTABLE_FIELDS = ("user_id", "study_id", "archive_id")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    study = models.ForeignKey(ImagingStudy, on_delete=models.PROTECT)
    archive_id = models.CharField(max_length=80)
    token_hash = models.CharField(max_length=64)
    auth_fingerprint = models.CharField(max_length=64, default="")
    expires_at = models.DateTimeField()
    revoked_at = models.DateTimeField(null=True, blank=True)
    purpose = models.CharField(max_length=128, blank=True)


class AuditEvent(TenantModel):
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True
    )
    action = models.CharField(max_length=64)
    resource_id = models.UUIDField(null=True, blank=True)
    outcome = models.CharField(max_length=24, default="success")
    correlation_id = models.UUIDField(default=uuid.uuid4)
    detail = models.JSONField(default=dict)

    class Meta:
        ordering = ["-created_date"]


class OutboxEvent(TenantModel):
    key = models.CharField(max_length=160, unique=True)
    event_type = models.CharField(max_length=64)
    resource_id = models.UUIDField()
    processed_at = models.DateTimeField(null=True, blank=True)
    attempts = models.PositiveIntegerField(default=0)
    payload = models.JSONField(default=dict)


class StudyHold(TenantModel):
    study = models.ForeignKey(
        ImagingStudy, on_delete=models.PROTECT, related_name="holds"
    )
    reason = models.TextField()
    active = models.BooleanField(default=True)
    released_at = models.DateTimeField(null=True, blank=True)


class ImagingUploadSpool(TenantModel):
    """Private bounded custody buffer. No path or bytes are exposed through APIs."""

    ingest = models.OneToOneField(IngestSession, on_delete=models.PROTECT)
    filename = models.CharField(max_length=80)
    checksum = models.CharField(max_length=64)
    byte_count = models.PositiveBigIntegerField()
    state = models.CharField(max_length=24, default="retained")


from .edge_models import EdgeCredential, EdgeIngestion, EdgeMppsEvent  # noqa: E402,F401


class NativeRequest(TenantModel):
    """DICOM identifiers for a real CARE request; contains no clinical workflow."""

    IMMUTABLE_FIELDS = ("service_request_id", "accession", "study_uid")
    service_request = models.OneToOneField(
        "emr.ServiceRequest", on_delete=models.PROTECT
    )
    accession = models.CharField(max_length=16)
    study_uid = models.CharField(max_length=64)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["tenant_id", "accession"], name="ci_native_accession_unique"
            )
        ]


class StudyClinicalLink(TenantModel):
    IMMUTABLE_FIELDS = ("service_request_id", "study_id")
    service_request = models.ForeignKey("emr.ServiceRequest", on_delete=models.PROTECT)
    study = models.ForeignKey(
        ImagingStudy, on_delete=models.PROTECT, related_name="clinical_links"
    )
    procedure = models.ForeignKey(
        "emr.Procedure", on_delete=models.PROTECT, null=True, blank=True
    )
    reason = models.TextField(blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["service_request", "study"], name="ci_native_sr_study_unique"
            )
        ]

    def clean(self):
        sr = self.service_request
        if (
            self.study.facility_id != sr.facility_id
            or self.study.patient_id != sr.patient_id
        ):
            raise ValidationError("Study and clinical request identity do not match")
        if self.procedure_id and self.procedure.status == "entered_in_error":
            raise ValidationError("Procedure is entered in error")
        if self.procedure_id and (
            self.procedure.patient_id != sr.patient_id
            or self.procedure.encounter_id != sr.encounter_id
            or self.procedure.encounter.facility_id != sr.facility_id
        ):
            raise ValidationError(
                "Procedure and clinical request identity do not match"
            )

    def save(self, *args, **kwargs):
        self.clean()
        return super().save(*args, **kwargs)
