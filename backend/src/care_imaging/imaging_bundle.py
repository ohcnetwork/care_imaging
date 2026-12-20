"""FHIR R5 representation of selected figures and scalar CARE report results."""

import base64
import re
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from html import unescape
from math import dist, isfinite
from uuid import uuid5

from botocore.exceptions import BotoCoreError, ClientError
from django.shortcuts import get_object_or_404
from drf_spectacular.utils import extend_schema
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response

from care.emr.models import DiagnosticReport, FileUpload, Observation
from care.security.authorization import AuthorizationController
from care.security.authorization.file_upload import file_authorizer

from .archive import Orthanc
from .domain import audit
from .key_images import MAX_BYTES
from .models import ReportStudyLink, SOPReceipt
from .native import request_for
from .profiles import SOP_CLASSES
from .reporting import native_sources, validate_native_source
from .tenancy import archive_config, scoped
from .views import ImagingAPIView, study_allowed

# CARE's editor stores the attachment UUID, width and alignment in Markdown.
REPORT_IMAGE = re.compile(
    r"!\[(?P<caption>(?:[^\[\]\\\r\n]|\\[^\r\n])*)\]\(care-report-image:"
    r"(?P<file_id>[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})"
    r"/(?:25|50|75|100)/(?:left|center|right)\)"
)

DCM = "http://dicom.nema.org/resources/ontology/DCM"
URI = "urn:ietf:rfc:3986"
SUBSETTED = {
    "tag": [
        {
            "system": "http://terminology.hl7.org/CodeSystem/v3-ObservationValue",
            "code": "SUBSETTED",
        }
    ]
}
# DICOM PS3.16 CIDs 7470, 7471 and 7180. A generic three-point angle
# does not imply a specific diagnosis or a named anatomical measurement.
MEASUREMENTS = {
    "length": {"coding": [{"system": DCM, "code": "121206"}], "text": "Distance"},
    "angle": {"text": "Image angle"},
    "ellipse": {
        "coding": [{"system": "http://snomed.info/sct", "code": "131184002"}],
        "text": "Area of defined region",
    },
    "probe": {
        "coding": [{"system": DCM, "code": "112031"}],
        "text": "CT attenuation",
    },
}
UNITS = {
    "mm": ("mm", "mm"),
    "mm2": ("mm²", "mm2"),
    "deg": ("°", "deg"),
    "HU": ("HU", "[hnsf'U]"),
}


def report_for(user, resource_id, report_id):
    sr = request_for(user, resource_id)
    if not AuthorizationController.call("can_read_diagnostic_report", user, sr):
        raise PermissionDenied("Report access is required")
    report = get_object_or_404(
        DiagnosticReport,
        external_id=report_id,
        service_request=sr,
        patient=sr.patient,
        encounter=sr.encounter,
        facility=sr.facility,
    )
    file_authorizer(user, "diagnostic_report", str(report.external_id), "read")
    return report


def figures_for(user, report, *, inline_ids=None):
    files = FileUpload.objects.filter(
        file_type="diagnostic_report",
        associating_id=str(report.external_id),
        upload_completed=True,
        is_archived=False,
    ).order_by("pk")
    if inline_ids is not None:
        files = list(
            files.filter(
                external_id__in=inline_ids, meta__mime_type="image/png"
            ).select_related("created_by")
        )
        if len(files) != len(inline_ids):
            raise ValidationError("A report image is no longer available")
    sources = {str(s.study.external_id): s for s in native_sources(report)}
    checked = set()
    for file in files:
        info = (file.meta or {}).get("care_imaging")
        if not info:
            if inline_ids is not None:
                raise ValidationError(
                    "This imaging export requires viewer-captured figures"
                )
            continue
        source = sources.get(info.get("study_id"))
        if not source or not study_allowed(user, source.study):
            raise PermissionDenied("Source study unavailable")
        study = source.study
        if study.pk not in checked:
            validate_native_source(report, source)
            checked.add(study.pk)
        receipt = get_object_or_404(
            scoped(SOPReceipt),
            external_id=info["receipt_id"],
            study_uid=study.study_uid,
            archive_id=study.archive_id,
            verified_at__isnull=False,
        )
        yield file, info, study, receipt


class ReportViews(ImagingAPIView):
    @extend_schema(responses={200: dict})
    def get(self, request, resource_id, report_id):
        report = report_for(request.user, resource_id, report_id)
        views = [
            {
                "id": str(file.external_id),
                "studyId": str(study.external_id),
                "seriesUID": receipt.series_uid,
                "sopUID": receipt.sop_uid,
                "presentation": info.get("presentation"),
            }
            for file, info, study, receipt in figures_for(request.user, report)
        ]
        return Response({"views": views})


def logical(kind, obj):
    return {"type": kind, "identifier": {"system": URI, "value": obj.external_id.urn}}


def _image_bytes(file, info):
    try:
        response = file.files_manager.get_object(file)
        stream = response["Body"]
        try:
            content = stream.read(MAX_BYTES + 1)
        finally:
            stream.close()
    except (BotoCoreError, ClientError, OSError) as exc:
        raise ValidationError("Could not read a report image") from exc
    if len(content) > MAX_BYTES or sha256(content).hexdigest() != info["sha256"]:
        raise ValidationError("The stored image no longer matches the capture")
    return content


def _image_sizes(study):
    """Read dimensions from the authorized source, never from a scaled PNG."""
    sizes = {}
    for row in Orthanc(archive_config()).metadata(study.study_uid):
        try:
            if row["0020000D"]["Value"] != [study.study_uid]:
                raise ValidationError("Image belongs to another study")
            (series,) = row["0020000E"]["Value"]
            (sop,) = row["00080018"]["Value"]
            (columns,) = row["00280011"]["Value"]
            (rows,) = row["00280010"]["Value"]
            if (series, sop) in sizes or not (
                1 <= columns <= 4096 and 1 <= rows <= 4096
            ):
                raise ValidationError("Ambiguous or invalid source image dimensions")
            sizes[series, sop] = (columns, rows)
        except (KeyError, TypeError, ValueError) as error:
            raise ValidationError("Invalid source image metadata") from error
    return sizes


def _region(mark, size):
    # The viewer indexes pixel centers from zero. ImagingSelection 2D
    # coordinates start at the upper-left *corner* of the first pixel.
    points = mark["points"]
    kind = mark["kind"]
    if kind == "ellipse":
        # Cornerstone stores vertical then horizontal handles. R5 uses
        # major then minor diameter endpoints in the source pixel plane.
        if dist(*points[:2]) < dist(*points[2:]):
            points = points[2:] + points[:2]
    coordinates = []
    for point in points:
        for value, bound in zip(point, size, strict=True):
            if not 0 <= value + 0.5 <= bound:
                raise ValidationError("A mark is outside the source image")
            coordinates.append(round(value + 0.5, 5))
    return {
        "regionType": {"probe": "point", "ellipse": "ellipse"}.get(kind, "polyline"),
        "coordinate": coordinates,
    }


def _selection_code(mark):
    # DICOM PS3.16 CID 7010, For Report Attachment. R5 has no arrow
    # graphic. Keep its ordered vertices, indicate the tip and retain the label.
    code = {"coding": [{"system": DCM, "code": "113020"}]}
    if mark:
        code["text"] = (
            f"Arrow (tip first): {mark['text']}"
            if mark["kind"] == "arrow"
            else "Point probe"
            if mark["kind"] == "probe"
            else MEASUREMENTS[mark["kind"]]["text"]
        )
    return code


def _native_quantities(report):
    """Use what CARE recorded, independent of subsequent definition changes.

    These are report results, not viewer measurements. Matching a number or
    code is not sufficient evidence of a derivation from an image region.
    """
    observations = Observation.objects.filter(
        diagnostic_report=report,
        patient_id=report.patient_id,
        encounter_id=report.encounter_id,
        subject_type="encounter",
        subject_id=report.encounter.external_id,
        is_group=False,
        status__in=("final", "amended"),
        value_type__in=("integer", "decimal", "quantity"),
    ).order_by("pk")
    for row in observations:
        if row.component or not row.main_code.get("code"):
            continue
        raw = row.value.get("value")
        if raw is None or raw == "":
            continue
        try:
            amount = Decimal(str(raw))
            value = float(amount)
        except (ValueError, InvalidOperation, OverflowError) as error:
            raise ValidationError("Invalid numerical report value") from error
        # DRF emits ordinary JSON numbers. Never silently round or underflow
        # a recorded result when converting the stored string.
        if not isfinite(value) or Decimal(str(value)) != amount:
            raise ValidationError("Cannot represent this numerical result precisely")
        quantity = {"value": value}
        unit = row.value.get("unit")
        if unit and unit.get("code"):
            quantity["unit"] = unit.get("display") or unit["code"]
            if unit.get("system"):
                quantity.update(system=unit["system"], code=unit["code"])
        coding = {
            key: row.main_code[key]
            for key in ("system", "version", "code", "display")
            if row.main_code.get(key)
        }
        fields = {
            "meta": SUBSETTED,
            "status": row.status,
            "code": {"coding": [coding]},
            "encounter": logical("Encounter", report.encounter),
            "valueQuantity": quantity,
        }
        if row.effective_datetime:
            fields["effectiveDateTime"] = row.effective_datetime.isoformat()
        yield row.external_id, fields


def bundle_for(user, report):
    """Include each inline illustration once. The layout stays in CARE's print document."""
    subject = logical("Patient", report.patient)
    order = logical("ServiceRequest", report.service_request)
    entries = []

    def add(kind, key, **values):
        entries.append(
            {
                "fullUrl": key.urn,
                "resource": {
                    "resourceType": kind,
                    "id": str(key),
                    **values,
                },
            }
        )
        return {"reference": key.urn}

    if report.status not in ("preliminary", "final", "registered", "partial"):
        raise ValidationError("Cannot export this report status")
    code = report.code or {}
    concept = {
        "text": code.get("display") or report.service_request.title or "Imaging report"
    }
    if code.get("system") and code.get("code"):
        concept["coding"] = [{"system": code["system"], "code": code["code"]}]
    add(
        "DiagnosticReport",
        report.external_id,
        meta=SUBSETTED,
        status=report.status,
        code=concept,
        subject=subject,
        basedOn=[order],
        encounter=logical("Encounter", report.encounter),
        category=[
            {
                "coding": [
                    {
                        "system": "http://terminology.hl7.org/CodeSystem/v2-0074",
                        "code": "RAD",
                    }
                ]
            }
        ],
    )
    diagnostic = entries[0]["resource"]
    text = report.conclusion or ""
    placements = [
        (match["file_id"], re.sub(r"\\(.)", r"\1", match["caption"]))
        for match in REPORT_IMAGE.finditer(text)
    ]
    # Reject malformed or escaped references instead of exporting them as text.
    decoded = unescape(text).replace(r"\:", ":").replace(r"\-", "-")
    if decoded.lower().count("care-report-image:") != len(placements):
        raise ValidationError("Invalid inline report image reference")
    narrative = REPORT_IMAGE.sub("", text).strip()
    if narrative:
        diagnostic["conclusion"] = narrative
    for identifier, fields in _native_quantities(report):
        obs = add("Observation", identifier, subject=subject, basedOn=[order], **fields)
        diagnostic.setdefault("result", []).append(obs)

    inline_ids = {key for key, _ in placements}
    selected = {
        str(row[0].external_id): row
        for row in figures_for(user, report, inline_ids=inline_ids)
    }
    studies, series, instances = {}, {}, {}

    def add_study(study):
        if study.pk not in studies:
            ref = add(
                "ImagingStudy",
                uuid5(report.external_id, "ImagingStudy/" + str(study.external_id)),
                meta=SUBSETTED,
                status="available",
                subject=subject,
                basedOn=[order],
                identifier=[
                    {"system": "urn:dicom:uid", "value": "urn:oid:" + study.study_uid}
                ],
            )
            diagnostic.setdefault("study", []).append(ref)
            resource = entries[-1]["resource"]
            if study.modality:
                resource["modality"] = [
                    {"coding": [{"system": DCM, "code": study.modality}]}
                ]
            studies[study.pk] = (ref, resource)
        return studies[study.pk]

    if diagnostic.get("result"):
        # A report can contain measurements without inline figures. Link its
        # verified study, never imply that a particular frame was measured.
        # After approval, exclude studies that arrived later on the order.
        frozen = None
        if report.status == "final":
            frozen = set(
                scoped(ReportStudyLink)
                .filter(report=report, meta__has_key="source_snapshot")
                .values_list("study_id", flat=True)
            )
        for source in native_sources(report):
            if frozen is not None and source.study_id not in frozen:
                continue
            if not study_allowed(user, source.study):
                raise PermissionDenied("Source study unavailable")
            validate_native_source(report, source)
            add_study(source.study)

    sizes = {}
    media_by_file = {}
    total = 0
    for key, caption in placements:
        file, info, study, receipt = selected[key]
        # A figure can be placed in several findings with different captions.
        # Reference the same media and observations at every placement.
        if key in media_by_file:
            diagnostic["media"].append(
                {"link": media_by_file[key], "comment": caption or file.name}
            )
            continue
        if not file.created_by_id:
            raise ValidationError("Report image uploader is unavailable")
        if study.modality not in SOP_CLASSES:
            raise ValidationError("Unsupported study profile")
        ref, resource = add_study(study)
        modality = resource["modality"][0]
        items = resource.setdefault("series", [])
        group = (study.pk, receipt.series_uid)
        if group not in series:
            series[group] = []
            items.append(
                {
                    "uid": receipt.series_uid,
                    "modality": modality,
                    "instance": series[group],
                }
            )
        if receipt.pk not in instances:
            instances[receipt.pk] = {
                "uid": receipt.sop_uid,
                "sopClass": {
                    "system": URI,
                    "code": "urn:oid:" + str(SOP_CLASSES[study.modality]),
                },
            }
            series[group].append(instances[receipt.pk])
        content = _image_bytes(file, info)
        total += len(content)
        if total > 20 * 1024 * 1024:
            raise ValidationError("This imaging bundle exceeds the 20 MiB image limit")
        author = logical("Practitioner", file.created_by)
        created = file.created_date.isoformat()
        media = add(
            "DocumentReference",
            file.external_id,
            status="current",
            subject=subject,
            basedOn=[order],
            author=[author],
            date=created,
            modality=[modality],
            content=[
                {
                    "attachment": {
                        "contentType": "image/png",
                        "title": file.name,
                        "data": base64.b64encode(content).decode("ascii"),
                    }
                }
            ],
        )
        diagnostic.setdefault("media", []).append(
            {"link": media, "comment": caption or file.name}
        )
        media_by_file[key] = media
        # One selection per mark keeps a measurement tied to its own geometry
        # even when several marks or figures share the same source instance.
        # Older captures with no stored geometry select the whole instance.
        marks = info.get("presentation", {}).get("marks", [])
        if marks and study.pk not in sizes:
            sizes[study.pk] = _image_sizes(study)
        sources = []
        for index, mark in enumerate(marks or [None]):
            instance = instances[receipt.pk].copy()
            if mark:
                size = sizes[study.pk].get((receipt.series_uid, receipt.sop_uid))
                if not size:
                    raise ValidationError("Source image dimensions unavailable")
                instance["imageRegion2D"] = [_region(mark, size)]
            selection = add(
                "ImagingSelection",
                uuid5(file.external_id, f"ImagingSelection/{index}"),
                status="available",
                subject=subject,
                basedOn=[order],
                issued=created,
                performer=[{"actor": author}],
                code=_selection_code(mark),
                studyUid=study.study_uid,
                seriesUid=receipt.series_uid,
                derivedFrom=[ref],
                instance=[instance],
            )
            sources.append({"role": "source", "what": selection})
            if not mark or info.get("include_measurements") is not True:
                continue
            if mark.get("unit") not in UNITS:
                continue
            # Detector pitch alone is not evidence of patient calibration.
            # No receipt in this profile independently verifies calibration.
            if study.modality in ("DX", "CR") and mark["unit"] in ("mm", "mm2"):
                continue
            unit, ucum = UNITS[mark["unit"]]
            obs = add(
                "Observation",
                uuid5(file.external_id, f"Observation/{index}"),
                status="final" if report.status == "final" else "preliminary",
                subject=subject,
                basedOn=[order],
                derivedFrom=[selection, media],
                code=MEASUREMENTS[mark["kind"]],
                method={"text": "User-selected viewer measurement"},
                valueQuantity={
                    "value": mark["value"],
                    "unit": unit,
                    "system": "http://unitsofmeasure.org",
                    "code": ucum,
                },
            )
            diagnostic.setdefault("result", []).append(obs)
        add(
            "Provenance",
            uuid5(file.external_id, "Provenance"),
            target=[media],
            recorded=created,
            agent=[{"who": author}],
            entity=sources,
        )
    return {"resourceType": "Bundle", "type": "collection", "entry": entries}


class FhirJSONRenderer(JSONRenderer):
    media_type = "application/fhir+json"
    format = "fhir"


class ReportBundle(ImagingAPIView):
    renderer_classes = (FhirJSONRenderer, JSONRenderer)

    @extend_schema(responses={200: dict})
    def get(self, request, resource_id, report_id):
        report = report_for(request.user, resource_id, report_id)
        bundle = bundle_for(request.user, report)
        audit(request.user, "native.report_image_export", report)
        return Response(bundle)
