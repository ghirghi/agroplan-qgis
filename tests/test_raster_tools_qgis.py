import unittest
from array import array
from pathlib import Path

from tests.qgis_support import HAVE_QGIS
from tests.test_terrain_qgis import RasterTestCase

if HAVE_QGIS:
    from osgeo import gdal, osr
    import numpy as np
    from qgis.core import (
        QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsPointXY, QgsProcessingException,
        QgsRasterLayer,
    )


@unittest.skipUnless(HAVE_QGIS, "PyQGIS indisponível")
class RasterToolsQgisTests(RasterTestCase):
    def raster_at(self, name, rows, x=500003, y=1007, size=10, *, epsg=32623, scale=None):
        path = Path(self.temp.name) / f"{name}.tif"
        height, width = len(rows), len(rows[0])
        dataset = gdal.GetDriverByName("GTiff").Create(str(path), width, height, 1, gdal.GDT_Float32)
        dataset.SetGeoTransform((x, size, 0, y, 0, -size))
        spatial_ref = osr.SpatialReference()
        spatial_ref.ImportFromEPSG(epsg)
        dataset.SetProjection(spatial_ref.ExportToWkt())
        band = dataset.GetRasterBand(1)
        band.SetNoDataValue(-9999)
        if scale is not None:
            band.SetScale(scale)
        pixels = array("f", (value for row in rows for value in row))
        band.WriteRaster(0, 0, width, height, pixels.tobytes(), buf_type=gdal.GDT_Float32)
        band = None
        dataset = None
        layer = QgsRasterLayer(str(path), name)
        self.assertTrue(layer.isValid())
        self.addCleanup(layer.setDataSource, "", "", "gdal")
        return layer

    def product(self, algorithm, **parameters):
        output = Path(self.temp.name) / "output.tif"
        result = self.run_algorithm(algorithm, {**parameters, "OUTPUT": str(output)})
        raster = gdal.Open(result["OUTPUT"])
        self.assertIsNotNone(raster)
        values = raster.ReadAsArray()
        grid = raster.GetGeoTransform()
        overviews = raster.GetRasterBand(1).GetOverviewCount()
        raster = None
        return result, values, grid, overviews

    def test_resample_average_ignores_source_nodata(self):
        from agroplan.algorithms.raster_tools import ResampleDtmAlgorithm

        dem = self.raster_at("first", [[1, 3, 20, 20], [-9999, 5, 20, 20]])
        _, pixels, grid, _ = self.product(ResampleDtmAlgorithm, DEM=dem, RESOLUTION=20, METHOD=2)
        np.testing.assert_allclose(pixels, [[3, 20]])
        self.assertEqual(grid, (500003, 20, 0, 1007, 0, -20))

    def test_resample_average_ignores_nonfinite_unmarked_pixels(self):
        from agroplan.algorithms.raster_tools import ResampleDtmAlgorithm

        dem = self.raster_at("first", [[1, 3], [float("nan"), 5]])
        _, pixels, _, _ = self.product(ResampleDtmAlgorithm, DEM=dem, RESOLUTION=20, METHOD=2)
        np.testing.assert_allclose(pixels, [[3]])

    def test_smooth_median_skips_gaps_and_keeps_the_gap_itself(self):
        from agroplan.algorithms.raster_tools import SmoothDtmAlgorithm

        dem = self.raster_at("first", [[1, 1, 1], [1, 99, -9999], [1, 1, 1]])
        _, pixels, grid, _ = self.product(SmoothDtmAlgorithm, DEM=dem, WINDOW=3, METHOD=1)
        self.assertEqual(pixels[1, 1], 1)
        self.assertTrue(np.isnan(pixels[1, 2]))
        self.assertEqual(grid, (500003, 10, 0, 1007, 0, -10))

    def test_clip_uses_extent_and_polygon_hole_in_original_grid(self):
        from agroplan.algorithms.raster_tools import ClipDtmAlgorithm

        dem = self.raster_at("first", [[2] * 5 for _ in range(5)])
        mask = self.vector("Polygon",
            "POLYGON((500013 967,500043 967,500043 997,500013 997,500013 967),"
            "(500023 977,500023 987,500033 987,500033 977,500023 977))")
        _, pixels, grid, _ = self.product(ClipDtmAlgorithm, DEM=dem, MASK=mask,
            EXTENT="500013,500043,967,997 [EPSG:32623]")
        self.assertEqual(grid, (500013, 10, 0, 997, 0, -10))
        self.assertEqual(pixels.shape, (3, 3))
        self.assertTrue(np.isnan(pixels[1, 1]))
        self.assertEqual(np.count_nonzero(pixels == 2), 8)

    def test_mosaic_later_valid_input_wins_without_overwriting_with_nodata(self):
        from agroplan.algorithms.raster_tools import MosaicDtmAlgorithm

        first = self.raster_at("first", [[1, 2, 3], [4, 5, 6]])
        second = self.raster_at("second", [[10, -9999, 12], [13, 14, 15]], x=500013)
        _, pixels, grid, _ = self.product(MosaicDtmAlgorithm, INPUTS=[first, second])
        np.testing.assert_allclose(pixels, [[1, 10, 3, 12], [4, 13, 14, 15]])
        self.assertEqual(grid, (500003, 10, 0, 1007, 0, -10))

    def test_align_uses_exact_shifted_reference_lattice(self):
        from agroplan.algorithms.raster_tools import AlignDtmAlgorithm

        dem = self.raster_at("first", [[1, 2, 3], [4, 5, 6]])
        reference = self.raster_at("reference", [[0, 0], [0, 0]], x=500016, y=1004)
        _, pixels, grid, _ = self.product(AlignDtmAlgorithm, DEM=dem, REFERENCE=reference, METHOD=0)
        np.testing.assert_allclose(pixels, [[2, 3], [5, 6]])
        self.assertEqual(grid, (500016, 10, 0, 1004, 0, -10))

    def test_align_reprojects_to_exact_reference_grid(self):
        from agroplan.algorithms.raster_tools import AlignDtmAlgorithm

        dem = self.raster_at("first", [[17, 26], [35, 44]])
        web_mercator = QgsCoordinateReferenceSystem("EPSG:3857")
        transform = QgsCoordinateTransform(dem.crs(), web_mercator, self.context.transformContext())
        center = transform.transform(QgsPointXY(500008, 1002))
        reference = self.raster_at("reference", [[0]], x=center.x() - 3, y=center.y() + 3,
                                   size=6, epsg=3857)
        result, pixels, grid, _ = self.product(AlignDtmAlgorithm, DEM=dem, REFERENCE=reference, METHOD=0)
        np.testing.assert_allclose(pixels, [[17]])
        self.assertEqual(grid, (center.x() - 3, 6, 0, center.y() + 3, 0, -6))
        self.assertEqual(QgsRasterLayer(result["OUTPUT"], "aligned").crs(), web_mercator)

    def test_fill_only_eligible_enclosed_holes(self):
        from agroplan.algorithms.raster_tools import FillDtmGapsAlgorithm

        rows = [[10] * 7 for _ in range(7)]
        for row, col in ((0, 1), (2, 2), (4, 4), (4, 5)):
            rows[row][col] = -9999
        dem = self.raster_at("first", rows)
        _, pixels, _, _ = self.product(FillDtmGapsAlgorithm, DEM=dem, SEARCH_DISTANCE=2, MAX_HOLE_PIXELS=1)
        self.assertAlmostEqual(pixels[2, 2], 10)
        self.assertTrue(np.isnan(pixels[0, 1]))
        self.assertTrue(np.isnan(pixels[4, 4]))
        self.assertTrue(np.isnan(pixels[4, 5]))

    def test_shift_preserves_nodata_and_origin_bytes(self):
        from agroplan.algorithms.raster_tools import ShiftElevationAlgorithm

        dem = self.raster_at("first", [[4, -9999], [0, 1]])
        original = Path(dem.source()).read_bytes()
        _, pixels, _, _ = self.product(ShiftElevationAlgorithm, DEM=dem, OFFSET=-2.25)
        np.testing.assert_allclose(pixels, [[1.75, np.nan], [-2.25, -1.25]])
        self.assertEqual(Path(dem.source()).read_bytes(), original)

    def test_shift_refuses_unapplied_input_scale(self):
        from agroplan.algorithms.raster_tools import ShiftElevationAlgorithm

        dem = self.raster_at("first", [[4.0]], scale=2)
        with self.assertRaises(QgsProcessingException):
            self.product(ShiftElevationAlgorithm, DEM=dem, OFFSET=1)
        self.assertFalse((Path(self.temp.name) / "output.tif").exists())

    def test_compare_sums_cut_and_fill_only_over_paired_valid_cells(self):
        from agroplan.algorithms.raster_tools import CompareDtmAlgorithm

        before = self.raster_at("before", [[5, 5], [5, -9999]])
        after = self.raster_at("after", [[7, 2], [-9999, 100]])
        result, pixels, _, _ = self.product(CompareDtmAlgorithm, BEFORE=before, AFTER=after)
        np.testing.assert_allclose(pixels, [[2, -3], [np.nan, np.nan]])
        self.assertAlmostEqual(result["FILL_M3"], 200)
        self.assertAlmostEqual(result["CUT_M3"], 300)
        self.assertEqual(result["VALID_PIXELS"], 2)

    def test_compare_rejects_shifted_origin(self):
        from agroplan.algorithms.raster_tools import CompareDtmAlgorithm

        before = self.raster_at("before", [[5, 5]])
        after = self.raster_at("after", [[7, 2]], x=500004)
        with self.assertRaises(QgsProcessingException):
            self.product(CompareDtmAlgorithm, BEFORE=before, AFTER=after)

    def test_overviews_are_internal_to_the_copy(self):
        from agroplan.algorithms.raster_tools import BuildOverviewsAlgorithm

        dem = self.raster_at("first", [[2] * 4 for _ in range(4)])
        original = Path(dem.source()).read_bytes()
        _, pixels, _, overviews = self.product(BuildOverviewsAlgorithm, DEM=dem, LEVELS=2)
        np.testing.assert_allclose(pixels, 2)
        self.assertEqual(overviews, 2)
        self.assertEqual(Path(dem.source()).read_bytes(), original)
        self.assertFalse(Path(dem.source() + ".ovr").exists())

    def test_mosaic_refuses_destination_matching_any_input(self):
        from agroplan.algorithms.raster_tools import MosaicDtmAlgorithm

        first = self.raster_at("first", [[1, 2]])
        second = self.raster_at("second", [[7, 8]])
        original = Path(second.source()).read_bytes()
        with self.assertRaises(QgsProcessingException):
            self.run_algorithm(MosaicDtmAlgorithm, {"INPUTS": [first, second], "OUTPUT": second.source()})
        self.assertEqual(Path(second.source()).read_bytes(), original)

    def test_cancellation_leaves_existing_output_untouched(self):
        from agroplan.algorithms.raster_tools import ShiftElevationAlgorithm

        dem = self.raster_at("first", [[3] * 4 for _ in range(4)])
        old = self.raster_at("output", [[16] * 4 for _ in range(4)])
        output = Path(old.source())
        original = output.read_bytes()
        old.setDataSource("", "", "gdal")

        def cancel_after_write(progress):
            if progress > 0:
                self.feedback.cancel()

        self.feedback.progressChanged.connect(cancel_after_write)
        with self.assertRaises(QgsProcessingException):
            self.run_algorithm(ShiftElevationAlgorithm, {"DEM": dem, "OFFSET": 5, "OUTPUT": str(output)})
        self.assertEqual(output.read_bytes(), original)
