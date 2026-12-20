"""Supported DICOM pixel profiles. These are intake checks, not IOD certification."""

import math

from pydicom.dataset import Dataset
from pydicom.multival import MultiValue
from pydicom.uid import (
    CTImageStorage,
    ComputedRadiographyImageStorage,
    DigitalXRayImageStorageForPresentation,
    MRImageStorage,
)
from rest_framework.exceptions import ValidationError


# One catalogue for protocol configuration, advertised capabilities and intake.
# In particular, DX For Processing is a different SOP class.
SOP_CLASSES = {
    "CT": CTImageStorage,
    "DX": DigitalXRayImageStorageForPresentation,
    "CR": ComputedRadiographyImageStorage,
    "MR": MRImageStorage,
}


def _spacing(values):
    if len(values) != 2 or not all(
        math.isfinite(float(v)) and 0 < float(v) <= 1000 for v in values
    ):
        raise ValidationError("Invalid DICOM pixel spacing")


def _plane(data):
    _spacing(data.PixelSpacing)
    orientation = [float(value) for value in data.ImageOrientationPatient]
    position = [float(value) for value in data.ImagePositionPatient]
    if (
        len(orientation) != 6
        or len(position) != 3
        or not all(math.isfinite(v) for v in orientation + position)
        or any(
            abs(sum(v * v for v in orientation[start : start + 3]) - 1) > 0.01
            for start in (0, 3)
        )
        or abs(sum(orientation[i] * orientation[i + 3] for i in range(3))) > 0.01
    ):
        raise ValidationError("Image position or orientation is invalid")


def _validate_window(data):
    def values(value):
        return value if isinstance(value, MultiValue) else [value]

    centers = values(data.WindowCenter)
    widths = values(data.WindowWidth)
    if (
        not centers
        or len(centers) != len(widths)
        or not all(math.isfinite(float(c)) for c in centers)
        or not all(math.isfinite(float(w)) and float(w) >= 1 for w in widths)
    ):
        raise ValidationError("Invalid window center or width")


def _radiograph(data, modality, photometric):
    # PS3.3 C.8.11.4: imager spacing describes the detector. It cannot
    # substitute for calibrated patient spacing. Projection images do not
    # require patient-plane coordinates or imply a reconstructable volume.
    if modality == "DX" or "ImagerPixelSpacing" in data:
        _spacing(data.ImagerPixelSpacing)
    if "PixelSpacing" in data:
        _spacing(data.PixelSpacing)
    if "PixelSpacingCalibrationType" in data and (
        "PixelSpacing" not in data
        or data.PixelSpacingCalibrationType not in ("GEOMETRY", "FIDUCIAL")
    ):
        raise ValidationError("Invalid radiograph pixel calibration")
    # PS3.3 C.8.11.1 and C.8.11.3. Never accept a raw processing image as
    # a presentation image, or guess how to display an unknown grayscale LUT.
    if modality == "DX" or "PresentationIntentType" in data:
        if data.PresentationIntentType != "FOR PRESENTATION":
            raise ValidationError("Presentation-ready X-ray images are required")
    if modality == "DX" or "PresentationLUTShape" in data:
        expected = "INVERSE" if photometric == "MONOCHROME1" else "IDENTITY"
        if data.PresentationLUTShape != expected:
            raise ValidationError(
                "Presentation shape conflicts with photometric interpretation"
            )
    if modality == "DX" and (
        float(data.RescaleSlope) != 1
        or float(data.RescaleIntercept) != 0
        or data.RescaleType != "US"
        or data.PixelIntensityRelationship not in ("LIN", "LOG")
        or int(data.PixelIntensityRelationshipSign) not in (-1, 1)
    ):
        raise ValidationError("Unsupported DX pixel transformation")


def pixel_profile(data: Dataset) -> tuple[str, int]:
    """Return the verified modality and native, even-padded pixel value length."""
    modality = str(data.Modality)
    if modality not in SOP_CLASSES or data.SOPClassUID != SOP_CLASSES[modality]:
        raise ValidationError("Unsupported DICOM SOP class or modality pairing")
    if str(getattr(data, "NumberOfFrames", "1")) != "1":
        raise ValidationError("A single-frame DICOM instance is required")
    projection = modality in ("DX", "CR")
    rows, columns = int(data.Rows), int(data.Columns)
    bits, stored = int(data.BitsAllocated), int(data.BitsStored)
    photo = str(data.PhotometricInterpretation)
    if not (
        1 <= rows <= 4096
        and 1 <= columns <= 4096
        and bits in ((8, 16) if projection else (16,))
        and (6 if projection else 1) <= stored <= bits
        and int(data.HighBit) == stored - 1
        and int(data.PixelRepresentation) in ((0,) if projection else (0, 1))
        and int(data.SamplesPerPixel) == 1
        and photo
        in (("MONOCHROME1", "MONOCHROME2") if projection else ("MONOCHROME2",))
    ):
        raise ValidationError("Unsupported single-frame monochrome pixel layout")
    if projection:
        _radiograph(data, modality, photo)
    else:
        _plane(data)
    if modality != "CT":
        if (
            any(
                tag in data
                for tag in (
                    "ModalityLUTSequence",
                    "VOILUTSequence",
                    "PresentationLUTSequence",
                )
            )
            or getattr(data, "VOILUTFunction", "LINEAR") != "LINEAR"
        ):
            raise ValidationError("Only linear grayscale presentation is supported")
        if modality == "DX" or "WindowCenter" in data or "WindowWidth" in data:
            _validate_window(data)
    # PS3.5 §8.1.1: the value field, including an odd 8-bit frame, has
    # even length. Padding is part of the file, not another sample.
    length = rows * columns * (bits // 8)
    return modality, length + length % 2
