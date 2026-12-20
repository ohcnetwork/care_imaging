"""Generated Part 10 data exercises the same bounded reader used by intake."""

from pathlib import Path
from tempfile import TemporaryDirectory

from django.test import SimpleTestCase
from pydicom.dataset import FileDataset, FileMetaDataset
from pydicom.uid import (
    CTImageStorage,
    ComputedRadiographyImageStorage,
    DeflatedExplicitVRLittleEndian,
    DigitalXRayImageStorageForPresentation,
    DigitalXRayImageStorageForProcessing,
    EnhancedMRImageStorage,
    ExplicitVRLittleEndian,
    MRImageStorage,
)
from rest_framework.exceptions import ValidationError

from care_imaging.ingestion import parse_dicom


def instance(modality, bits=16, photo="MONOCHROME2"):
    meta = FileMetaDataset()
    meta.MediaStorageSOPClassUID = {
        "DX": DigitalXRayImageStorageForPresentation,
        "CR": ComputedRadiographyImageStorage,
        "CT": CTImageStorage,
        "MR": MRImageStorage,
    }[modality]
    meta.MediaStorageSOPInstanceUID = "2.25.1234"
    meta.TransferSyntaxUID = ExplicitVRLittleEndian
    ds = FileDataset(None, {}, file_meta=meta, preamble=bytes(128))
    ds.Modality = modality
    ds.SOPClassUID = meta.MediaStorageSOPClassUID
    ds.SOPInstanceUID = meta.MediaStorageSOPInstanceUID
    ds.StudyInstanceUID = "2.25.123"
    ds.SeriesInstanceUID = "2.25.1230"
    ds.Rows, ds.Columns = 3, 5
    ds.SamplesPerPixel = 1
    ds.PhotometricInterpretation = photo
    ds.PixelRepresentation = 0
    ds.BitsAllocated = bits
    ds.BitsStored = min(bits, 12)
    ds.HighBit = ds.BitsStored - 1
    ds.PixelData = bytes(ds.Rows * ds.Columns * bits // 8)
    if modality in ("CT", "MR"):
        ds.ImageOrientationPatient = [1, 0, 0, 0, 1, 0]
        ds.ImagePositionPatient = [0, 0, 0]
        ds.PixelSpacing = [0.5, 0.5]
    if modality == "DX":
        ds.ImagerPixelSpacing = [0.2, 0.2]
        ds.RescaleSlope, ds.RescaleIntercept, ds.RescaleType = 1, 0, "US"
        ds.PixelIntensityRelationship = "LIN"
        ds.PixelIntensityRelationshipSign = -1
        ds.PresentationIntentType = "FOR PRESENTATION"
        ds.PresentationLUTShape = "IDENTITY" if photo == "MONOCHROME2" else "INVERSE"
        ds.WindowWidth, ds.WindowCenter = 255, 128
    return ds


class ProfileTests(SimpleTestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.path = Path(root.name) / "synthetic.dcm"

    def read(self, ds):
        ds.save_as(self.path, enforce_file_format=True)
        return parse_dicom(self.path)

    def test_native_radiographs_do_not_require_cross_sectional_geometry(self):
        for modality in ("DX", "CR"):
            for bits in (8, 16):
                for photo in ("MONOCHROME1", "MONOCHROME2"):
                    with self.subTest(modality=modality, bits=bits, photo=photo):
                        ds = instance(modality, bits, photo)
                        self.assertEqual(self.read(ds)["modality"], modality)
                        self.assertNotIn("PixelSpacing", ds)
                        # 15 samples at 8 bits require one even-length padding byte.
                        self.path.write_bytes(self.path.read_bytes()[:-1])
                        with self.assertRaises(ValidationError):
                            parse_dicom(self.path)

    def test_xray_rejects_unrenderable_or_inconsistent_pixel_metadata(self):
        for keyword, value in [
            ("Modality", "CR"),
            ("SOPClassUID", DigitalXRayImageStorageForProcessing),
            ("PresentationIntentType", "FOR PROCESSING"),
            ("PresentationLUTShape", "INVERSE"),
            ("PhotometricInterpretation", "RGB"),
            ("RescaleSlope", 2),
            ("WindowCenter", [1, 2]),
            ("WindowWidth", 0),
            ("VOILUTFunction", "SIGMOID"),
            ("ImagerPixelSpacing", [0.1, 0]),
            ("PixelSpacing", [-1, 0.2]),
            ("PixelSpacingCalibrationType", "GEOMETRY"),
            ("NumberOfFrames", 2),
            ("PixelRepresentation", 1),
            ("SamplesPerPixel", 3),
            ("BitsStored", 17),
            ("HighBit", 12),
            ("PixelData", bytes(32)),
        ]:
            with self.subTest(tag=keyword):
                ds = instance("DX")
                setattr(ds, keyword, value)
                with self.assertRaises(ValidationError):
                    self.read(ds)

    def test_calibrated_dx_preserves_distinct_detector_and_patient_spacing(self):
        ds = instance("DX")
        ds.PixelSpacingCalibrationType = "FIDUCIAL"
        ds.PixelSpacing = [0.17, 0.17]
        ds.WindowWidth, ds.WindowCenter = [2000, 4096], [1000, 2048]
        self.assertEqual(self.read(ds)["modality"], "DX")

    def test_mr_and_ct_still_require_valid_patient_geometry(self):
        for modality in ("MR", "CT"):
            with self.subTest(modality=modality):
                ds = instance(modality)
                ds.PixelRepresentation = 1
                self.assertEqual(self.read(ds)["modality"], modality)
                del ds.ImagePositionPatient
                with self.assertRaises(ValidationError):
                    self.read(ds)
                ds = instance(modality)
                ds.ImageOrientationPatient = [1, 0, 0, 1, 0, 0]
                with self.assertRaises(ValidationError):
                    self.read(ds)

    def test_unsupported_storage_or_transfer_syntax_stays_closed(self):
        ds = instance("MR")
        ds.SOPClassUID = EnhancedMRImageStorage
        with self.assertRaises(ValidationError):
            self.read(ds)
        ds = instance("CR")
        ds.file_meta.TransferSyntaxUID = DeflatedExplicitVRLittleEndian
        with self.assertRaisesRegex(ValidationError, "Explicit VR Little Endian"):
            self.read(ds)
