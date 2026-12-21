"""Render only receipt-verified, single-frame monochrome pixels for review."""

import json
from base64 import b64encode
from hashlib import sha256
from io import BytesIO
from math import isfinite

import requests
from PIL import Image, ImageDraw
from pydicom.multival import MultiValue
from rest_framework.exceptions import ValidationError

from ..archive import CHUNK_SIZE, ArchiveProtocolError, ArchiveUnavailable
from .contours import MAX_CONTOUR_BYTES, MAX_FINDINGS, valid_contour, valid_finding_box
from ..ingestion import read_pixel_header
from ..presentation import parse_presentation

# Intake permits 4096 x 4096 x 2 samples and 1 MiB of metadata.
MAX_INSTANCE = 33 * 1024 * 1024
MAX_PREVIEW = 300 * 1024


def _verified_source(archive, receipt):
    if not 0 < receipt.byte_count <= MAX_INSTANCE:
        raise ValidationError("Source exceeds the preview size limit")
    source = BytesIO()
    digest = sha256()
    with archive.retrieve_instance(receipt.archive_instance_id) as response:
        try:
            for chunk in response.iter_content(CHUNK_SIZE):
                if source.tell() + len(chunk) > receipt.byte_count:
                    raise ArchiveProtocolError("Unexpected image length")
                digest.update(chunk)
                source.write(chunk)
        except requests.RequestException:
            raise ArchiveUnavailable("Archive retrieval failed") from None
    if source.tell() != receipt.byte_count or digest.hexdigest() != receipt.checksum:
        raise ArchiveProtocolError("Unverified image contents")
    source.seek(0)
    return source


def _first(value):
    return float(value[0] if isinstance(value, MultiValue) else value)


def _grayscale(data, pixels):
    # Unused bits may hold overlays. Discard them before sign extension.
    mask = (1 << data.BitsStored) - 1
    sign = (1 << (data.BitsStored - 1)) if data.PixelRepresentation else 0
    inverse = data.PhotometricInterpretation == "MONOCHROME1"
    pad_min, pad_max = 1, 0
    if "PixelPaddingValue" in data or "PixelPaddingRangeLimit" in data:
        pad = int(data.PixelPaddingValue)
        pad_min, pad_max = sorted(
            (pad, int(getattr(data, "PixelPaddingRangeLimit", pad)))
        )
    slope, intercept = 1.0, 0.0
    if "RescaleSlope" in data or "RescaleIntercept" in data:
        slope, intercept = float(data.RescaleSlope), float(data.RescaleIntercept)
        if not slope or not isfinite(65535 * abs(slope) + abs(intercept)):
            raise ValueError

    def rescale(raw):
        stored = ((raw & mask) ^ sign) - sign
        if not pad_min <= stored <= pad_max:
            return stored * slope + intercept
        return None

    if "WindowCenter" in data or "WindowWidth" in data:
        center, width = _first(data.WindowCenter), _first(data.WindowWidth)
        if not isfinite(center) or not isfinite(width) or width < 1:
            raise ValueError
        # DICOM LINEAR applies the first window after modality rescaling.
        low = center - 0.5 - (width - 1) / 2
        span = width - 1
    else:
        values = [
            v for _, raw in pixels.getcolors(65536) if (v := rescale(raw)) is not None
        ]
        low = min(values, default=0)
        span = max(values, default=0) - low

    def level(raw):
        value = rescale(raw)
        if value is None:
            return 0
        fraction = (value - low) / span if span else float(value > low)
        gray = round(255 * min(1, max(0, fraction)))
        return 255 - gray if inverse else gray

    # Pillow maps the unsigned encoded samples in one pass, including 16-bit data.
    levels = [level(raw) for raw in range(mask + 1)]
    return pixels.point(levels * (1 << (data.BitsAllocated - data.BitsStored)), "L"), {
        "width": max(2, span + 1),
        "level": low + (span + 1) / 2,
        "invert": inverse,
        "rotation": 0,
        "marks": [],
    }


def checked_header(source, receipt, modality):
    """Verify identity and the supported pixel profile before local decoding."""
    try:
        data, kind, offset, length = read_pixel_header(source, receipt.byte_count)
        if (
            kind != modality
            or data.StudyInstanceUID != receipt.study_uid
            or data.SeriesInstanceUID != receipt.series_uid
            or data.SOPInstanceUID != receipt.sop_uid
            or offset + length != receipt.byte_count
            or getattr(data, "BurnedInAnnotation", None) != "NO"
            or getattr(data, "RecognizableVisualFeatures", "NO") != "NO"
            or getattr(data, "VOILUTFunction", "LINEAR") != "LINEAR"
            or any(
                key in data
                for key in (
                    "ModalityLUTSequence",
                    "VOILUTSequence",
                    "PresentationLUTSequence",
                )
            )
        ):
            raise ValueError
        return data, offset, length
    except Exception:
        # Parser exceptions can include source metadata. Never propagate them.
        raise ValidationError("This image cannot be safely previewed") from None


def _render(archive, receipt, modality):
    """Strip all DICOM attributes, overlays and extraneous data from the output."""
    with _verified_source(archive, receipt) as source:
        data, offset, length = checked_header(source, receipt, modality)
        try:
            source.seek(offset)
            size = (int(data.Columns), int(data.Rows))
            if data.BitsAllocated == 16:
                pixels = Image.frombytes("I", size, source.read(length), "raw", "I;16")
            else:
                pixels = Image.frombytes("L", size, source.read(length))
            return _grayscale(data, pixels)
        except Exception:
            # Parser exceptions can include source metadata. Never propagate them.
            raise ValidationError("This image cannot be safely previewed") from None


def preview(archive, receipt, modality):
    image, _ = _render(archive, receipt, modality)
    image.thumbnail((512, 512), Image.Resampling.LANCZOS)
    result = BytesIO()
    image.save(result, "PNG")
    if result.tell() > MAX_PREVIEW:
        raise ValidationError("This image cannot be safely previewed")
    return b64encode(result.getbuffer()).decode("ascii")


def suggested_figure(archive, receipt, modality, raw_regions, raw_contour=None):
    """Render from the verified source. Store editable arrows in DICOM pixel indices."""
    contour = None
    try:
        regions = json.loads(raw_regions)
        if (
            not isinstance(regions, list)
            or len(regions) > MAX_FINDINGS
            or not all(valid_finding_box(box) for box in regions)
        ):
            raise ValueError
        if raw_contour is not None:
            if (
                modality != "CT"
                or len(regions) != 1
                or not isinstance(raw_contour, str)
                or len(raw_contour.encode("utf-8")) > MAX_CONTOUR_BYTES
            ):
                raise ValueError
            contour = json.loads(raw_contour)
            if not valid_contour(contour, regions[0]):
                raise ValueError
    except (ValueError, RecursionError):
        raise ValidationError("Invalid suggested image regions") from None
    image, view = _render(archive, receipt, modality)
    cols, rows = image.size
    image.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
    image = image.convert("RGB")
    draw = ImageDraw.Draw(image)
    for i, (top, left, bottom, right) in enumerate(regions, 1):
        # Cornerstone's ArrowAnnotate stores the arrow tip first. Use the
        # source dimensions for replay; the PNG may be a reduced illustration.
        x, y = (left + right) / 2000, (top + bottom) / 2000
        end_x = x + (0.18 if x < 0.5 else -0.18)
        end_y = y + (0.13 if y < 0.5 else -0.13)
        points = [(x, y), (end_x, end_y)]
        label = f"CareAI {i}"
        view["marks"].append(
            {
                "kind": "arrow",
                "text": label,
                "points": [[u * (cols - 1), v * (rows - 1)] for u, v in points],
            }
        )
        (a, b), (ex, ey) = [
            (u * (image.width - 1), v * (image.height - 1)) for u, v in points
        ]
        dx, dy = (ex - a) * 0.18, (ey - b) * 0.18
        color = "#ffca47"
        width = max(2, image.width // 250)
        draw.line((a, b, ex, ey), fill="black", width=width + 2)
        draw.line((a, b, ex, ey), fill=color, width=width)
        draw.polygon(
            [
                (a, b),
                (a + dx - dy * 0.48, b + dy + dx * 0.48),
                (a + dx + dy * 0.48, b + dy - dx * 0.48),
            ],
            fill=color,
            outline="black",
        )
        draw.text(
            (ex, ey),
            label,
            anchor="mm",
            fill=color,
            stroke_width=2,
            stroke_fill="black",
            font_size=max(12, image.width // 32),
        )
    if contour:
        # Keep the line narrow so the underlying image remains visible.
        outline = [
            (round(x * (image.width - 1) / 1000), round(y * (image.height - 1) / 1000))
            for x, y in contour
        ]
        outline.append(outline[0])
        thickness = max(1, round(max(image.size) / 400))
        draw.line(outline, fill="#003d39", width=thickness + 2, joint="curve")
        draw.line(outline, fill="#20d3c2", width=thickness, joint="curve")
    output = BytesIO()
    image.save(output, "PNG")
    output.seek(0)
    presentation = parse_presentation(json.dumps(view), modality)
    if contour:
        # Only this verified-source path may add an outline to saved viewer state.
        presentation["contour"] = contour
    return output, presentation
