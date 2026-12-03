import unittest

from agroplan.core.terrain_math import (
    ab_axes,
    available_soil_water_mm,
    grid_azimuths,
    sample_distances,
    segment_slope_percent,
)


class TerrainMathTests(unittest.TestCase):
    def test_soil_water_is_volumetric_difference_times_depth(self):
        self.assertAlmostEqual(available_soil_water_mm(30, 15, 0.6), 90)
        self.assertAlmostEqual(available_soil_water_mm(23, 23, 1.2), 0)

    def test_soil_water_rejects_inconsistent_or_nonfinite_inputs(self):
        for args in [(15, 30, 1), (101, 20, 1), (30, -1, 1), (30, 15, 0),
                     (float("nan"), 10, 1), (30, 10, float("inf"))]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                available_soil_water_mm(*args)

    def test_directional_slope_has_sign_and_preserves_no_data(self):
        self.assertEqual(segment_slope_percent(10, 14, 20), 20)
        self.assertEqual(segment_slope_percent(14, 10, 20), -20)
        self.assertIsNone(segment_slope_percent(14, None, 20))
        with self.assertRaises(ValueError):
            segment_slope_percent(10, 14, 0)

    def test_grid_azimuths_are_axial_and_upper_bound_is_exclusive(self):
        self.assertEqual(grid_azimuths(0, 180, 45), [0, 45, 90, 135])
        self.assertEqual(grid_azimuths(30, 100, 50), [30, 80])
        with self.assertRaises(ValueError):
            grid_azimuths(0, 180, 0.00001)

    def test_ab_axes_are_clockwise_from_grid_north(self):
        self.assertEqual(ab_axes(0), ((0, 1), (1, 0)))
        direction, across = ab_axes(90)
        self.assertAlmostEqual(direction[0], 1)
        self.assertAlmostEqual(direction[1], 0)
        self.assertAlmostEqual(across[0], 0)
        self.assertAlmostEqual(across[1], -1)

    def test_distances_include_both_endpoints_and_respect_budget(self):
        self.assertEqual(list(sample_distances(25, 10, 4)), [0, 10, 20, 25])
        self.assertEqual(list(sample_distances(20, 10, 3)), [0, 10, 20])
        with self.assertRaises(ValueError):
            sample_distances(25, 10, 3)
        with self.assertRaises(ValueError):
            sample_distances(25, 5e-324, 1_000_000)


if __name__ == "__main__":
    unittest.main()
