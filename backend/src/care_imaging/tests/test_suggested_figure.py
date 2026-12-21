"""Check the same source-to-mark transform used for generated draft illustrations."""

import json
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import Mock

from django.test import SimpleTestCase
from PIL import Image
from rest_framework.exceptions import ValidationError

from care_imaging.archive import Orthanc
from care_imaging.ai.contours import valid_contour
from care_imaging.ai.previews import suggested_figure
from care_imaging.tests.test_imaging_ai import encode, response, source_fields
from care_imaging.tests.test_profiles import instance


class SuggestedFigureTests(SimpleTestCase):
    def test_bounded_polygon_uses_xy_points_inside_yx_box(self):
        box = [100, 400, 250, 900]
        polygon = [[400, 100], [900, 100], [850, 200], [400, 250]]
        self.assertTrue(valid_contour(polygon, box))
        self.assertTrue(valid_contour(polygon[::-1], box))
        limit = [[400 + x, 100] for x in range(255)] + [[500, 200]]
        self.assertTrue(valid_contour(limit, box))
        for invalid in (
            None,
            {},
            [],
            polygon[:2],
            limit + [[400, 150]],
            polygon + [polygon[0]],
            polygon[:2] + polygon[1:],
            polygon[:2] * 2,
            [[400, 100], [500, 150], [600, 200]],
            [[400, 100], [900, 250], [900, 100], [400, 250]],
            *(
                polygon + [point]
                for point in (
                    [399, 150],
                    [901, 150],
                    [550, 99],
                    [600, 251],
                    [600.0, 160],
                    [600, "180"],
                    [500],
                    [620, 100, 1],
                )
            ),
        ):
            with self.subTest(points=invalid):
                self.assertFalse(valid_contour(invalid, box))
        self.assertFalse(
            valid_contour([[False, 0], [100, 20], [0, 200]], [0, 0, 200, 200])
        )
        self.assertFalse(valid_contour(polygon, []))

    def test_contour_requires_one_ct_region_before_any_retrieval(self):
        archive = Mock(spec=Orthanc)
        contour = "[[400,100],[900,100],[400,250]]"
        regions = [[100, 400, 250, 900]]
        for modality, boxes, raw in (
            ("MR", regions, contour),
            ("CT", [], contour),
            ("CT", regions * 2, contour),
            ("CT", regions, "null"),
            ("CT", regions, "invalid"),
            ("CT", regions, " " * 4096 + contour),
            ("CT", regions, "[[400,100],[900,100],[400,250],[400,100]]"),
        ):
            with (
                self.subTest(modality=modality, boxes=boxes),
                self.assertRaises(ValidationError),
            ):
                suggested_figure(archive, None, modality, json.dumps(boxes), raw)
        archive.retrieve_instance.assert_not_called()

    def test_non_square_source_preserves_coordinates_on_reopen(self):
        ds = instance("MR")
        ds.BurnedInAnnotation = "NO"
        ds.Rows, ds.Columns = 601, 1201
        ds.PixelData = bytes(ds.Rows * ds.Columns * 2)
        blob = encode(ds)
        receipt = SimpleNamespace(**source_fields(ds, blob))
        archive = Mock(spec=Orthanc)
        archive.retrieve_instance.return_value = response(blob)
        png, view = suggested_figure(
            archive, receipt, "MR", "[[100,600,400,900],[600,100,900,400]]"
        )
        first, second = view["marks"]
        self.assertEqual(first["kind"], "arrow")
        self.assertEqual(first["text"], "CareAI 1")
        self.assertEqual(first["points"][0], [900, 150])
        self.assertEqual(second["points"][0], [300, 450])
        with Image.open(BytesIO(png.getvalue())) as image:
            self.assertEqual(image.width, 1024)
            self.assertGreater(image.getbbox()[2], 760)

    def test_invalid_regions_never_fetch_the_source(self):
        archive = Mock(spec=Orthanc)
        for raw in (
            "null",
            "{}",
            "[[]]",
            "[[0,1,2,1]]",
            "[[0,false,2,3]]",
            "[[0,1,2,1001]]",
            "[[0,1,2,3]]" * 4,
            "[1,2,3,4]",
        ):
            with self.subTest(raw=raw), self.assertRaises(ValidationError):
                suggested_figure(archive, None, "MR", raw)
        archive.retrieve_instance.assert_not_called()
