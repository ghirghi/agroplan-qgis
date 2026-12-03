import unittest

from agroplan.core.raster_math import RasterGrid, overview_levels


class RasterMathTests(unittest.TestCase):
    def test_resampling_anchors_to_upper_left_and_covers_extent(self):
        original = RasterGrid(9, 5, (503, 3, 0, 207, 0, -4))
        result = original.resampled(5)
        self.assertEqual(result, RasterGrid(6, 4, (503, 5, 0, 207, 0, -5)))

    def test_clip_window_snaps_outward_to_original_cells(self):
        original = RasterGrid(9, 5, (503, 3, 0, 207, 0, -4))
        self.assertEqual(original.window((508, 194, 516, 203)), (1, 1, 4, 3))
        with self.assertRaises(ValueError):
            original.window((700, 700, 800, 800))

    def test_clip_window_retains_the_last_pixel_for_a_narrow_intersection(self):
        original = RasterGrid(2, 2, (0, 1, 0, 2, 0, -1))
        self.assertEqual(original.window((2 - 1e-9, 0, 2, 1e-9)), (1, 1, 1, 1))

    def test_offsets_require_the_same_lattice(self):
        grid = RasterGrid(2, 2, (503, 3, 0, 207, 0, -4))
        self.assertEqual(grid.offset_of(RasterGrid(2, 2, (509, 3, 0, 203, 0, -4))), (2, 1))
        with self.assertRaises(ValueError):
            grid.offset_of(RasterGrid(2, 2, (504, 3, 0, 207, 0, -4)))

    def test_overview_levels_stop_at_single_cell(self):
        self.assertEqual(overview_levels(5, 3, 8), [2, 4, 8])
        self.assertEqual(overview_levels(1, 1, 8), [])
