import math
import unittest

from agroplan.core.machines import wheel_geometry


class WheelGeometryTests(unittest.TestCase):
    def test_wheel_offsets_and_width_include_both_tolerance_margins(self):
        geometry = wheel_geometry(3.0, 0.45, 0.075)

        self.assertAlmostEqual(geometry.center_offset, 1.5)
        self.assertAlmostEqual(geometry.corridor_width, 0.60)

    def test_tolerance_can_make_both_envelopes_overlap(self):
        geometry = wheel_geometry(2.0, 0.5, 1.0)

        self.assertEqual(geometry.corridor_width, 2.5)

    def test_rejects_invalid_dimensions(self):
        for dimensions in (
            (0, 0.45, 0),
            (3, 0, 0),
            (3, 0.45, -0.1),
            (3, 3.1, 0),
            (math.nan, 0.45, 0),
            (3, math.inf, 0),
            (3, 0.45, math.inf),
            (3, 0.45, 1e308),
        ):
            with self.subTest(dimensions=dimensions), self.assertRaises(ValueError):
                wheel_geometry(*dimensions)
