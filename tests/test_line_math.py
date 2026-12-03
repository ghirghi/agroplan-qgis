import math
import unittest

from agroplan.core.line_math import polyline_stations, sample_vertices, smoothing_vertex_bound


class LineMathTests(unittest.TestCase):
    def test_stations_include_ends_and_leave_a_short_remainder(self):
        self.assertEqual(list(polyline_stations(11, 3, 5)), [0, 3, 6, 9, 11])
        self.assertEqual(list(polyline_stations(9, 3, 4)), [0, 3, 6, 9])

    def test_stations_reject_a_count_over_budget_before_iteration(self):
        with self.assertRaises(ValueError):
            polyline_stations(100, 1e-12, 10)

    def test_rejects_nonfinite_or_nonpositive_lengths_and_intervals(self):
        for length, interval in ((math.inf, 1), (1, math.nan), (0, 1), (1, 0)):
            with self.subTest(length=length, interval=interval), self.assertRaises(ValueError):
                polyline_stations(length, interval, 10)

    def test_follows_polyline_arclength_through_a_bend_and_duplicate_vertex(self):
        points = [(0, 0), (3, 0), (3, 0), (3, 4)]
        stations = polyline_stations(7, 2, 5)

        self.assertEqual(
            list(sample_vertices(points, stations)),
            [(0, 0), (2, 0), (3, 1), (3, 3), (3, 4)],
        )

    def test_chaikin_growth_is_checked_against_intermediate_budget(self):
        self.assertEqual(smoothing_vertex_bound(5, 3, 40), 40)
        with self.assertRaises(ValueError):
            smoothing_vertex_bound(5, 3, 39)
