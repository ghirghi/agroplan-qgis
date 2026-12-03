import unittest


class PointMathTests(unittest.TestCase):
    def test_number_conversion_rejects_nonfinite_and_wrong_decimal(self):
        from agroplan.core.point_math import parse_coordinate

        self.assertEqual(parse_coordinate(' -12,125 ', ','), -12.125)
        for text in ('NaN', 'inf', '1e999', '1.2', '1,2,3', '2_000'):
            with self.subTest(text=text), self.assertRaises(ValueError):
                parse_coordinate(text, ',')

    def test_critical_points_survive_a_smaller_requested_quota(self):
        from agroplan.core.point_math import choose_sample

        self.assertEqual(choose_sample(7, 1, {2, 5}, seed=3), {2, 5})
        self.assertEqual(choose_sample(7, 4, {2, 5}, seed=3), {1, 2, 5, 6})

    def test_distance_reduction_checks_adjacent_cells_and_critical_points(self):
        from agroplan.core.point_math import choose_distance

        points = [(-0.1, 0), (0.1, 0), (2.2, 0), (3.2, 0), (0.25, 0)]
        self.assertEqual(choose_distance(points, 1, {1, 4}), {1, 2, 3, 4})

    def test_grid_extremes_are_added_to_critical_points(self):
        from agroplan.core.point_math import choose_grid

        points = [(1, 1), (2, 2), (3, 3), (11, 1)]
        self.assertEqual(choose_grid(points, 10, {1}, elevations=[20, 22, 25, 21]), {0, 1, 2, 3})

    def test_density_grid_rejects_excessive_extent_without_iterating_it(self):
        from agroplan.core.point_math import density_grid

        with self.assertRaisesRegex(ValueError, 'células'):
            density_grid([(0, 0), (10_000, 10_000)], 1, max_cells=100)

    def test_robust_outlier_threshold_uses_the_median_absolute_deviation(self):
        from agroplan.core.point_math import elevation_discrepancy

        self.assertEqual(elevation_discrepancy(35, [10, 10, 12, 14, 14], 1, mad_factor=3),
                         (12, 23, 8.8956, True))
        self.assertEqual(elevation_discrepancy(35, [10, 10, 12], 30), (10, 25, 30, False))
