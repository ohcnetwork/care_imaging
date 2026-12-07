"""Bounded manual ingestion with original-byte receipts and explicit reconciliation."""

import fcntl
import hashlib
import os
import math
from pathlib import Path
import uuid
from contextlib import contextmanager

from pydicom.uid import CTImageStorage, ExplicitVRLittleEndian, UID
from django.db import connection, transaction
from django.utils import timezone
from rest_framework.exceptions import APIException, ValidationError

from .domain import audit
from .models import (
    ImagingStudy,
    ImagingUploadSpool,
    IngestSession,
    OrderStudyLink,
    ReconciliationCase,
    SOPReceipt,
    ViewerSession,
)
from .tenancy import archive_config, scoped, setting, tenant_id


class Conflict(APIException):
    status_code = 409
    default_detail = "The upload conflicts with an existing resource"


def identifier_values(patient, facility):
    values = {str(patient.external_id)}
    identifiers = list(patient.instance_identifiers or [])
    facility_identifiers = patient.facility_identifiers or {}
    identifiers.extend(facility_identifiers.get(str(facility.id), []) or [])
    for item in identifiers:
        if isinstance(item, dict) and item.get("value"):
            values.add(str(item["value"]))
    return values


def spool_upload(upload):
    root_value = setting("CARE_IMAGING_QUARANTINE_ROOT")
    if not root_value:
        from .tenancy import ConfigurationUnavailable

        raise ConfigurationUnavailable()
    root = (
        Path(root_value).resolve()
        / hashlib.sha256(tenant_id().encode()).hexdigest()[:16]
    )
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    root.chmod(0o700)
    max_instance = int(setting("CARE_IMAGING_MAX_INSTANCE_BYTES", 64 * 1024 * 1024))
    max_total = int(setting("CARE_IMAGING_MAX_SPOOL_BYTES", 2 * 1024 * 1024 * 1024))
    name = uuid.uuid4().hex + ".dcm"
    path = root / name
    digest, size = hashlib.sha256(), 0
    # Linux is the validated service profile; flock bounds aggregate spool use
    # under concurrent uploads. Files stay until explicit operator retention work.
    with (root / ".capacity.lock").open("a+b") as lock:
        os.chmod(root / ".capacity.lock", 0o600)
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        occupied = sum(p.stat().st_size for p in root.glob("*.dcm"))
        try:
            with path.open("xb") as target:
                path.chmod(0o600)
                for chunk in upload.chunks(64 * 1024):
                    size += len(chunk)
                    if size > max_instance or occupied + size > max_total:
                        error = APIException(
                            "Imaging upload or private spool capacity exceeded"
                        )
                        error.status_code = 413
                        raise error
                    digest.update(chunk)
                    target.write(chunk)
                target.flush()
                os.fsync(target.fileno())
            directory = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        except BaseException:
            path.unlink(missing_ok=True)
            raise
    return path, digest.hexdigest(), size


def parse_dicom(path):
    try:
        from pydicom.filereader import data_element_generator, read_partial

        pixel = {}
        with Path(path).open("rb") as source:
            if source.read(132)[128:] != b"DICM":
                raise ValidationError("A DICOM Part 10 file is required")

            def stop_file_meta(tag, vr, length):
                if tag.group != 2:
                    return True
                if (
                    length == 0xFFFFFFFF
                    or vr == "SQ"
                    or source.tell() + length > 1024 * 1024
                ):
                    raise ValidationError(
                        "DICOM file metadata exceeds the supported limit"
                    )
                return False

            # Bound file-meta values before read_partial's file-meta reader can
            # allocate them. Use pydicom's own explicit-LE parser with deferral.
            for _ in data_element_generator(
                source, False, True, stop_when=stop_file_meta, defer_size=0
            ):
                pass
            source.seek(0)

            def stop_at_pixel(tag, vr, length):
                if int(tag) == 0x7FE00010:
                    pixel.update(length=length, offset=source.tell())
                    return True
                if source.tell() > 1024 * 1024 or (
                    length != 0xFFFFFFFF and length > 1024 * 1024
                ):
                    raise ValidationError(
                        "DICOM metadata exceeds the supported header limit"
                    )
                if int(tag) in {0x7FE00008, 0x7FE00009}:
                    raise ValidationError("Floating point pixel data is unsupported")
                return False

            data = read_partial(source, stop_when=stop_at_pixel, defer_size=1024)
        syntax = str(data.file_meta.TransferSyntaxUID)
        if syntax != str(ExplicitVRLittleEndian):
            raise ValidationError(
                "Unsupported transfer syntax; this validated profile accepts Explicit VR Little Endian"
            )
        if str(data.SOPClassUID) != str(CTImageStorage):
            raise ValidationError(
                "Unsupported SOP class; the current validated profile accepts single-frame CT"
            )
        if not pixel:
            raise ValidationError("DICOM PixelData is missing")
        rows, columns = int(data.Rows), int(data.Columns)
        bits, stored = int(data.BitsAllocated), int(data.BitsStored)
        if not (
            1 <= rows <= 4096
            and 1 <= columns <= 4096
            and bits == 16
            and 1 <= stored <= 16
            and int(data.HighBit) == stored - 1
            and int(data.PixelRepresentation) in {0, 1}
            and int(data.SamplesPerPixel) == 1
            and str(data.PhotometricInterpretation) == "MONOCHROME2"
        ):
            raise ValidationError("Unsupported CT pixel layout")
        expected = rows * columns * 2
        if (
            pixel["length"] != expected
            or pixel["offset"] + expected > Path(path).stat().st_size
        ):
            raise ValidationError(
                "DICOM pixel data is truncated or has an invalid declared length"
            )
        spacing = [float(value) for value in data.PixelSpacing]
        orientation = [float(value) for value in data.ImageOrientationPatient]
        position = [float(value) for value in data.ImagePositionPatient]
        if (
            len(spacing) != 2
            or not all(math.isfinite(v) and 0 < v <= 1000 for v in spacing)
            or len(orientation) != 6
            or len(position) != 3
            or not all(math.isfinite(v) for v in orientation + position)
        ):
            raise ValidationError("Required CT geometry is invalid")
        if (
            any(
                abs(sum(v * v for v in orientation[start : start + 3]) - 1) > 0.01
                for start in (0, 3)
            )
            or abs(sum(orientation[i] * orientation[i + 3] for i in range(3))) > 0.01
        ):
            raise ValidationError("CT orientation vectors are invalid")
        if str(data.file_meta.MediaStorageSOPInstanceUID) != str(
            data.SOPInstanceUID
        ) or str(data.file_meta.MediaStorageSOPClassUID) != str(data.SOPClassUID):
            raise ValidationError(
                "DICOM file meta identifiers conflict with the dataset"
            )
        values = {
            "study_uid": str(data.StudyInstanceUID),
            "series_uid": str(data.SeriesInstanceUID),
            "sop_uid": str(data.SOPInstanceUID),
        }
        for value in values.values():
            if len(value) > 64 or not UID(value).is_valid:
                raise ValidationError("Invalid DICOM identifier")
        if str(getattr(data, "NumberOfFrames", "1")) != "1":
            raise ValidationError(
                "Multiframe ingestion is not validated in this profile"
            )
        for keyword, maximum in (
            ("PatientID", 64),
            ("IssuerOfPatientID", 64),
            ("AccessionNumber", 16),
            ("StudyDescription", 64),
        ):
            element = data.data_element(keyword) if keyword in data else None
            if element is not None and (
                element.VM > 1 or len(str(element.value)) > maximum
            ):
                raise ValidationError(
                    "DICOM text field length or multiplicity is unsupported"
                )
        if str(getattr(data, "Modality", "")) != "CT":
            raise ValidationError(
                "CT SOP class requires the supported CT modality profile"
            )
        study_date = str(getattr(data, "StudyDate", ""))
        if study_date:
            from datetime import date

            if len(study_date) != 8 or not study_date.isdigit():
                raise ValidationError("Invalid DICOM study date")
            try:
                date(int(study_date[:4]), int(study_date[4:6]), int(study_date[6:8]))
            except ValueError as error:
                raise ValidationError("Invalid DICOM study date") from error
        values.update(
            {
                "patient_id": str(getattr(data, "PatientID", ""))[:128],
                "issuer": str(getattr(data, "IssuerOfPatientID", ""))[:64],
                "accession": str(getattr(data, "AccessionNumber", ""))[:16],
                "modality": str(getattr(data, "Modality", "CT"))[:16],
                "description": str(getattr(data, "StudyDescription", ""))[:128],
                "acquisition_date": str(getattr(data, "StudyDate", ""))[:8],
            }
        )
        return values
    except ValidationError:
        raise
    except Exception as error:
        raise ValidationError("Malformed or incomplete DICOM file") from error


def quarantine(ingest, study, kind, reason, identifiers):
    ingest.state, ingest.detail = "quarantined", reason
    ingest.save()
    case, _ = ReconciliationCase.objects.get_or_create(
        tenant_id=tenant_id(),
        facility=ingest.facility,
        study=study,
        kind=kind,
        state="open",
        **({"ingest": ingest} if study is None else {}),
        defaults={
            "ingest": ingest,
            "reason": reason,
            "identifiers": identifiers,
            "created_by": ingest.created_by,
        },
    )
    return case


def reserve_ingest(
    actor, facility, order, key, path, checksum, size, archive_id, native_request=None
):
    """Reserve a key atomically after bounded file I/O, before archive work."""
    with transaction.atomic():
        if key:
            lock = hashlib.sha256(
                f"{tenant_id()}:{archive_id}:{actor.pk}:{key}".encode()
            ).digest()
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT pg_advisory_xact_lock(%s)",
                    [int.from_bytes(lock[:8], "big", signed=True)],
                )
            existing = (
                scoped(IngestSession)
                .select_related("study")
                .filter(created_by=actor, idempotency_key=key)
                .first()
            )
            if existing:
                original_archive = existing.meta.get("archive_id") or (
                    existing.study.archive_id if existing.study_id else ""
                )
                same = (
                    existing.checksum == checksum
                    and existing.order_id == (order.pk if order else None)
                    and existing.native_request_id
                    == (native_request.pk if native_request else None)
                    and existing.facility_id == facility.pk
                    and original_archive == archive_id
                )
                path.unlink()  # Newly generated duplicate custody file only.
                if not same:
                    raise Conflict(
                        "Idempotency key conflicts with the current upload context"
                    )
                return existing, False
        ingest = IngestSession.objects.create(
            order=order,
            native_request=native_request,
            facility=facility,
            checksum=checksum,
            byte_count=size,
            idempotency_key=key,
            created_by=actor,
            meta={"archive_id": archive_id},
        )
        ImagingUploadSpool.objects.create(
            ingest=ingest,
            filename=path.name,
            checksum=checksum,
            byte_count=size,
            created_by=actor,
        )
        return ingest, True


def ingest_file(
    actor, upload, facility, order=None, idempotency_key="", *, native_request=None
):
    if order is not None and native_request is not None:
        raise ValidationError("Use one clinical request binding")
    if native_request is not None:
        from .native import request_for

        native_request.service_request = request_for(
            actor, native_request.service_request.external_id, importing=True
        )
        if native_request.service_request.facility_id != facility.pk:
            raise ValidationError("Clinical request facility does not match")
    if order is not None:
        from .protocols import require_protocol
        from .domain import authorized_clinical_order

        require_protocol(order.service_request)
        if not authorized_clinical_order(order.service_request):
            raise ValidationError(
                "Cannot import into an inactive or unauthorized clinical order"
            )
    from .permissions import require_facility, require_service
    from care.users.models import User

    actor = User.objects.filter(pk=actor.pk, is_active=True).first()
    if actor is None:
        from rest_framework.exceptions import PermissionDenied

        raise PermissionDenied("Active user authorization is required")
    require_facility(actor, facility, "can_import_imaging")
    if order is not None:
        require_service(actor, order.service_request, True)
    config = archive_config()
    path, checksum, size = spool_upload(upload)
    ingest, created = reserve_ingest(
        actor,
        facility,
        order,
        idempotency_key,
        path,
        checksum,
        size,
        config.archive_id,
        native_request,
    )
    if not created:
        if native_request is not None and (
            ingest.state == "failed"
            or (
                ingest.state == "receiving"
                and (timezone.now() - ingest.created_date).total_seconds()
                >= int(setting("CARE_IMAGING_RECEIVING_RETRY_AFTER_SECONDS", 300))
            )
        ):
            return retry_retained_ingest(ingest, actor)
        return ingest
    try:
        tags = parse_dicom(path)
    except ValidationError:
        quarantine(
            ingest,
            None,
            "malformed",
            "Malformed or unsupported DICOM; retained for operator review",
            {},
        )
        audit(actor, "ingest.rejected", ingest, outcome="rejected")
        raise
    with archive_study_lock(tags["study_uid"]):
        return archive_ingest(
            ingest, path, checksum, size, tags, actor, facility, order, native_request
        )


def study_lock_id(study_uid):
    key = hashlib.sha256(
        f"{tenant_id()}:{archive_config().archive_id}:{study_uid}".encode()
    ).digest()
    return int.from_bytes(key[:8], "big", signed=True)


def lock_study_transaction(study_uid):
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", [study_lock_id(study_uid)])


@contextmanager
def archive_study_lock(study_uid):
    lock_id = study_lock_id(study_uid)
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_lock(%s)", [lock_id])
    try:
        yield
    finally:
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_unlock(%s)", [lock_id])


def native_study_requires_review(study):
    return bool(
        study
        and (
            study.hidden_at is not None
            or study.availability not in {"receiving", "archived", "available"}
            or scoped(ReconciliationCase).filter(study=study, state="open").exists()
        )
    )


def prepare_late_image_review(tags, actor, facility, order, native_request=None):
    """Commit a clinical read barrier before network writes, even if they fail.

    Caller holds the archive study advisory lock. The later clinical-order
    transfer transaction must never roll back revocation of an existing viewer.
    """
    from .domain import authorized_clinical_order
    from .models import ImagingOrder
    from .permissions import require_facility, require_service
    from django.db.models import F

    config = archive_config()
    original = (
        scoped(ImagingStudy)
        .filter(
            archive_id=config.archive_id,
            study_uid=tags["study_uid"],
            availability="available",
        )
        .first()
    )
    if native_request is not None:
        from .native import request_for

        if native_study_requires_review(original):
            return
        sr = request_for(
            actor, native_request.service_request.external_id, importing=True
        )
        if (
            original
            and original.facility_id == facility.pk
            and original.patient_id == sr.patient_id
            and not scoped(SOPReceipt)
            .filter(archive_id=config.archive_id, sop_uid=tags["sop_uid"])
            .exists()
        ):
            with transaction.atomic():
                original = scoped(ImagingStudy).select_for_update().get(pk=original.pk)
                original.availability = "receiving"
                original.save(update_fields=["availability", "modified_date"])
                scoped(ViewerSession).filter(
                    study=original, revoked_at__isnull=True
                ).update(revoked_at=timezone.now())
                audit(actor, "native.study_late_images", original)
        return
    if (
        original is None
        or original.facility_id != facility.pk
        or order is None
        or original.patient_id != order.service_request.patient_id
    ):
        return
    order = scoped(ImagingOrder).select_related("service_request").get(pk=order.pk)
    require_facility(actor, facility, "can_import_imaging")
    require_service(actor, order.service_request, True)
    if (
        not authorized_clinical_order(order.service_request)
        or order.status == "cancelled"
    ):
        return
    if (
        scoped(SOPReceipt)
        .filter(archive_id=config.archive_id, sop_uid=tags["sop_uid"])
        .exists()
    ):
        return
    with transaction.atomic():
        original = scoped(ImagingStudy).select_for_update().get(pk=original.pk)
        if original.availability != "available":
            return
        original.availability = "receiving"
        original.save(update_fields=["availability", "modified_date"])
        scoped(ViewerSession).filter(study=original, revoked_at__isnull=True).update(
            revoked_at=timezone.now()
        )
        linked = scoped(ImagingOrder).filter(study_links__study=original)
        linked.update(
            qc_approved_at=None, qc_approved_by=None, revision=F("revision") + 1
        )
        linked.exclude(status__in=["cancelled", "failed"]).update(status="qc")
        audit(actor, "study.late_import_review_required", original)


def archive_ingest(
    ingest, path, checksum, size, tags, actor, facility, order, native_request=None
):
    """The cancellation boundary is AFTER upload I/O and BEFORE archive custody.

    Locking the current clinical order through one bounded archive transfer
    serializes a concurrent clinical cancellation. If cancellation committed
    while the incoming file was spooling, no archive write may begin.
    """
    from care.emr.models.service_request import ServiceRequest
    from .domain import authorized_clinical_order
    from .models import ImagingOrder
    from .permissions import require_facility, require_service

    try:
        prepare_late_image_review(tags, actor, facility, order, native_request)
        with transaction.atomic():
            from care.users.models import User

            actor = User.objects.filter(pk=actor.pk, is_active=True).first()
            if actor is None:
                from rest_framework.exceptions import PermissionDenied

                raise PermissionDenied("Active user authorization is required")
            require_facility(actor, facility, "can_import_imaging")
            if native_request is not None:
                from .native import request_for

                native_request.service_request = (
                    ServiceRequest.objects.select_for_update().get(
                        pk=native_request.service_request_id
                    )
                )
                request_for(
                    actor, native_request.service_request.external_id, importing=True
                )
            if order is not None:
                current_sr = ServiceRequest.objects.select_for_update().get(
                    pk=order.service_request_id
                )
                order = scoped(ImagingOrder).select_for_update().get(pk=order.pk)
                order.service_request = current_sr
                require_service(actor, current_sr, True)
                from .protocols import require_protocol

                require_protocol(current_sr)
                if (
                    not authorized_clinical_order(current_sr)
                    or order.status == "cancelled"
                ):
                    quarantine(
                        ingest,
                        None,
                        "order_cancelled",
                        "Clinical order was cancelled or is no longer authorized; original retained without archive transfer",
                        tags,
                    )
                    ingest.state = "cancelled"
                    ingest.save()
                    audit(
                        actor,
                        "ingest.cancelled_before_archive",
                        ingest,
                        outcome="cancelled",
                    )
                    return ingest
            return _archive_ingest(
                ingest,
                path,
                checksum,
                size,
                tags,
                actor,
                facility,
                order,
                native_request,
            )
    except APIException:
        # The transfer transaction rolls back on network/policy errors, but the
        # fsynced original and its failure record must survive for safe retry.
        IngestSession.objects.filter(pk=ingest.pk, tenant_id=tenant_id()).update(
            state="failed",
            detail="Transfer did not complete; original retained for authorized retry",
        )
        raise


def _archive_ingest(
    ingest, path, checksum, size, tags, actor, facility, order, native_request=None
):
    from .archive import Orthanc, ArchiveConflict, ArchiveError

    config = archive_config()
    native_sr = native_request.service_request if native_request else None
    if native_sr and not (
        tags["issuer"] == setting("CARE_IMAGING_PATIENT_ID_ISSUER")
        and tags["patient_id"] == str(native_sr.patient.external_id)
        and tags["accession"] == native_request.accession
    ):
        quarantine(
            ingest,
            None,
            "identity_review",
            "DICOM identifiers do not match the explicitly authorized CARE request",
            tags,
        )
        return ingest
    original = (
        scoped(ImagingStudy)
        .filter(archive_id=config.archive_id, study_uid=tags["study_uid"])
        .first()
    )
    if original and original.facility_id != facility.pk:
        quarantine(
            ingest,
            None,
            "facility_conflict",
            "Study identifier requires separate facility review; incoming file retained",
            {},
        )
        audit(actor, "ingest.quarantined", ingest, outcome="conflict")
        return ingest
    if (
        original
        and original.patient_id
        and (
            original.patient_id
            != (
                native_sr.patient_id
                if native_sr
                else order.service_request.patient_id
                if order
                else None
            )
        )
    ):
        quarantine(
            ingest,
            original,
            "patient_conflict",
            "Study UID is already associated with a different patient or requires explicit order review",
            tags,
        )
        audit(actor, "ingest.quarantined", ingest, outcome="conflict")
        return ingest
    if native_sr and native_study_requires_review(original):
        quarantine(
            ingest,
            original,
            "existing_study_review",
            "Existing study requires review; incoming original retained without archive transfer",
            {},
        )
        audit(
            actor, "native.ingest_requires_existing_review", ingest, outcome="rejected"
        )
        return ingest
    if (
        native_sr
        and original
        and original.availability == "available"
        and not scoped(SOPReceipt)
        .filter(archive_id=config.archive_id, sop_uid=tags["sop_uid"])
        .exists()
    ):
        original.availability = "receiving"
        original.save(update_fields=["availability", "modified_date"])
        scoped(ViewerSession).filter(study=original, revoked_at__isnull=True).update(
            revoked_at=timezone.now()
        )
    # An existing receipt detects same-SOP content conflicts before any store.
    receipt = (
        scoped(SOPReceipt)
        .filter(archive_id=config.archive_id, sop_uid=tags["sop_uid"])
        .first()
    )
    if receipt and receipt.checksum != checksum:
        quarantine(
            ingest,
            original,
            "sop_conflict",
            "SOP identifier was received with different bytes; original not overwritten",
            tags,
        )
        audit(actor, "ingest.conflict", ingest, outcome="conflict")
        return ingest
    try:
        archive = Orthanc(config)
        result = archive.store(path, checksum=checksum)
    except ArchiveConflict:
        quarantine(
            ingest,
            original,
            "sop_conflict",
            "Archive rejected conflicting SOP content; original not overwritten",
            tags,
        )
        audit(actor, "ingest.conflict", ingest, outcome="conflict")
        return ingest
    except ArchiveError:
        ingest.state, ingest.detail = (
            "failed",
            "Archive unavailable; original retained for operator retry",
        )
        ingest.save()
        audit(actor, "ingest.failed", ingest, outcome="failed")
        error = APIException("Archive storage failed; original upload retained")
        error.status_code = 503
        raise error
    if (
        original
        and receipt
        and order
        and original.order_links.filter(order=order).exists()
    ):
        # Identical duplicate receipt is idempotent and does not invalidate a
        # completed acquisition, QC approval, viewer grant or existing report.
        ingest.study, ingest.state, ingest.completed_at = (
            original,
            "archived",
            timezone.now(),
        )
        ingest.detail = (
            "Identical stored instance verified; acquisition and QC unchanged"
        )
        ingest.save()
        audit(
            actor,
            "ingest.identical_duplicate",
            ingest,
            detail={"study_id": str(original.external_id)},
        )
        return ingest
    summary = archive.study_summary(tags["study_uid"])
    with transaction.atomic():
        study, _ = ImagingStudy.objects.select_for_update().get_or_create(
            tenant_id=tenant_id(),
            archive_id=config.archive_id,
            study_uid=tags["study_uid"],
            defaults={
                "facility": facility,
                "modality": tags["modality"],
                "description": tags["description"],
                "acquisition_date": tags["acquisition_date"],
                "created_by": actor,
                "provenance": {
                    "source": "manual_upload",
                    "original_preserved": True,
                    "source_patient_id": tags["patient_id"],
                },
            },
        )
        if study.facility_id != facility.pk:
            quarantine(
                ingest,
                study,
                "facility_conflict",
                "Study UID belongs to another facility; no clinical link created",
                tags,
            )
            return ingest
        study.series_count, study.instance_count = (
            summary["series_count"],
            summary["instance_count"],
        )
        study.summary_updated_at = timezone.now()
        # Every late image returns an available study to receiving, requiring review.
        if study.availability == "available" and not receipt:
            study.availability = "receiving"
        ingest.study, ingest.completed_at = study, timezone.now()
        SOPReceipt.objects.get_or_create(
            tenant_id=tenant_id(),
            archive_id=config.archive_id,
            sop_uid=tags["sop_uid"],
            defaults={
                "ingest": ingest,
                "study_uid": tags["study_uid"],
                "series_uid": tags["series_uid"],
                "checksum": checksum,
                "byte_count": size,
                "archive_instance_id": result["archive_instance_id"],
                "verified_at": timezone.now(),
                "created_by": actor,
            },
        )
        if native_sr:
            from .models import StudyClinicalLink

            study.patient, study.availability = native_sr.patient, "available"
            study.provenance = {
                **study.provenance,
                "acquisition_completeness": "unconfirmed",
                "native_service_request": str(native_sr.external_id),
            }
            study.save()
            StudyClinicalLink.objects.get_or_create(
                service_request=native_sr,
                study=study,
                defaults={
                    "tenant_id": tenant_id(),
                    "created_by": actor,
                    "reason": "Trusted CARE request, issuer, patient and accession matched; original custody verified",
                },
            )
            ingest.state, ingest.detail = (
                "archived",
                "Original custody verified and linked to native CARE request",
            )
            ingest.save()
            audit(actor, "native.ingest_archived", ingest)
            return ingest
        safe_match = bool(
            order
            and setting("CARE_IMAGING_PATIENT_ID_ISSUER")
            and tags["issuer"] == setting("CARE_IMAGING_PATIENT_ID_ISSUER")
            and tags["patient_id"] == str(order.service_request.patient.external_id)
            and tags["accession"] == order.accession
        )
        if safe_match:
            study.patient, study.availability = (
                order.service_request.patient,
                "receiving",
            )
            OrderStudyLink.objects.get_or_create(
                order=order,
                study=study,
                defaults={
                    "tenant_id": tenant_id(),
                    "method": "identifiers",
                    "reason": "Patient identifier and accession matched the explicitly authorized order",
                    "created_by": actor,
                },
            )
            ingest.state, ingest.detail = (
                "archived",
                "Original bytes verified; complete acquisition review before making available",
            )
        else:
            study.availability = "quarantined"
            quarantine(
                ingest,
                study,
                "identity_review",
                "Patient identifier or accession requires explicit reconciliation",
                tags,
            )
        study.save()
        ingest.save()
        audit(
            actor,
            "ingest.archived",
            ingest,
            detail={"study_id": str(study.external_id), "bytes": size},
        )
    return ingest


@transaction.atomic
def resolve_case(case, order, actor, reason, *, patient=None):
    case = scoped(ReconciliationCase).select_for_update().get(pk=case.pk)
    if case.state != "open" or not str(reason).strip():
        raise ValidationError("An open case and a review reason are required")
    if case.kind == "order_cancelled":
        raise ValidationError(
            "Cancelled upload requires a newly authorized import; original is retained"
        )
    if case.kind in {
        "sop_conflict",
        "malformed",
        "patient_conflict",
        "facility_conflict",
        "existing_study_review",
    }:
        raise ValidationError(
            "This conflict cannot be linked automatically; original remains retained for investigation"
        )
    study = scoped(ImagingStudy).select_for_update().get(pk=case.study_id)
    if study.facility_id != case.facility_id:
        raise ValidationError(
            "Reconciliation facility does not match the archived study"
        )
    if order is not None:
        if patient is not None or order.facility_id != study.facility_id:
            raise ValidationError("Select one order in the study facility")
        selected_patient = order.service_request.patient
    else:
        from .permissions import patient_clinical_allowed

        if patient is None or not patient_clinical_allowed(
            actor, patient, study.facility, write=True
        ):
            from rest_framework.exceptions import PermissionDenied

            raise PermissionDenied(
                "Patient clinical access and facility import permission are required"
            )
        if study.order_links.exists():
            raise ValidationError("This study already has clinical order links")
        selected_patient = patient
    if study.patient_id is not None and study.patient_id != selected_patient.pk:
        raise ValidationError("An existing clinical patient binding cannot be changed")
    study.patient, study.availability = selected_patient, "receiving"
    if order is None:
        study.provenance = {
            **study.provenance,
            "link_method": "patient_only_manual_review",
            "resolved_by": str(actor.external_id),
            "resolved_at": timezone.now().isoformat(),
            "resolution_reason": reason,
        }
    study.save()
    if order is not None:
        OrderStudyLink.objects.get_or_create(
            order=order,
            study=study,
            defaults={
                "tenant_id": tenant_id(),
                "method": "manual_review",
                "reason": reason,
                "created_by": actor,
            },
        )
    case.state, case.resolved_at, case.resolved_by, case.resolution_reason = (
        "resolved",
        timezone.now(),
        actor,
        reason,
    )
    case.save()
    audit(
        actor,
        "reconciliation.resolved",
        case,
        detail={
            "order_id": str(order.external_id) if order is not None else None,
            "study_id": str(study.external_id),
            "reason": reason[:1000],
        },
    )
    return case


def retry_retained_ingest(ingest, actor):
    if ingest.state == "archived":
        return ingest
    stale_receiving = bool(
        ingest.state == "receiving"
        and ingest.created_date
        and (timezone.now() - ingest.created_date).total_seconds()
        >= int(setting("CARE_IMAGING_RECEIVING_RETRY_AFTER_SECONDS", 300))
    )
    if ingest.state != "failed" and not stale_receiving:
        raise ValidationError(
            "Only a failed or stale transfer can be retried; active uploads and identity cases require review"
        )
    config = archive_config()
    if ingest.meta.get("archive_id") != config.archive_id:
        raise ValidationError(
            "Retained upload archive binding changed; operator review is required"
        )
    if ingest.native_request_id:
        from .native import request_for

        request_for(
            actor, ingest.native_request.service_request.external_id, importing=True
        )
    if ingest.order_id:
        from .domain import authorized_clinical_order

        if not authorized_clinical_order(ingest.order.service_request):
            raise ValidationError("The clinical order is no longer authorized")
    spool = scoped(ImagingUploadSpool).get(ingest=ingest)
    if (
        not spool.filename.endswith(".dcm")
        or len(spool.filename) != 36
        or not all(c in "0123456789abcdef" for c in spool.filename[:-4])
    ):
        raise ValidationError("Invalid retained upload reference")
    root = (
        Path(setting("CARE_IMAGING_QUARANTINE_ROOT")).resolve()
        / hashlib.sha256(tenant_id().encode()).hexdigest()[:16]
    )
    path = root / spool.filename
    if not path.is_file() or path.stat().st_size != spool.byte_count:
        raise ValidationError("Retained upload is unavailable")
    checksum = hashlib.sha256()
    with path.open("rb") as source:
        while chunk := source.read(64 * 1024):
            checksum.update(chunk)
    if checksum.hexdigest() != spool.checksum:
        raise ValidationError("Retained upload checksum failed")
    tags = parse_dicom(path)
    audit(actor, "ingest.retry_requested", ingest)
    with archive_study_lock(tags["study_uid"]):
        ingest.refresh_from_db()
        if ingest.state == "archived":
            return ingest
        ingest.state = "receiving"
        ingest.save()
        return archive_ingest(
            ingest,
            path,
            spool.checksum,
            spool.byte_count,
            tags,
            actor,
            ingest.facility,
            ingest.order,
            ingest.native_request,
        )
