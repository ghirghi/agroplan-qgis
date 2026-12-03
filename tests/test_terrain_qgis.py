import tempfile
import unittest
from array import array
from pathlib import Path

from tests.qgis_support import HAVE_QGIS, ensure_qgis

if HAVE_QGIS:
    from osgeo import gdal, osr
    from qgis.core import (
        Qgis,
        QgsCoordinateReferenceSystem,
        QgsCoordinateTransform,
        QgsFeature,
        QgsGeometry,
        QgsPointXY,
        QgsProcessing,
        QgsProcessingContext,
        QgsProcessingException,
        QgsProcessingFeedback,
        QgsRasterLayer,
        QgsVariantUtils,
        QgsVectorLayer,
    )


class RasterTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = ensure_qgis()

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.context = QgsProcessingContext()
        self.addCleanup(setattr, self, "context", None)
        self.feedback = QgsProcessingFeedback()

    def raster(self, rows, epsg=32623):
        path = Path(self.temp.name) / "dem.tif"
        height, width = len(rows), len(rows[0])
        raster = gdal.GetDriverByName("GTiff").Create(str(path), width, height, 1, gdal.GDT_Float32)
        raster.SetGeoTransform((500000, 10, 0, 1000, 0, -10))
        crs = osr.SpatialReference()
        crs.ImportFromEPSG(epsg)
        raster.SetProjection(crs.ExportToWkt())
        band = raster.GetRasterBand(1)
        band.SetNoDataValue(-9999)
        pixels = array("f", (value for row in rows for value in row))
        band.WriteRaster(0, 0, width, height, pixels.tobytes(), buf_type=gdal.GDT_Float32)
        band = None
        raster = None
        layer = QgsRasterLayer(str(path), "MDT")
        self.assertTrue(layer.isValid())
        # Release the GDAL file handle before TemporaryDirectory cleanup on Windows.
        self.addCleanup(layer.setDataSource, "", "", "gdal")
        return layer

    def run_algorithm(self, algorithm_class, parameters):
        import processing

        algorithm = algorithm_class().create()
        return processing.run(algorithm, parameters, context=self.context, feedback=self.feedback)

    def vector(self, geometry_type, *wkts, epsg=32623):
        layer = QgsVectorLayer(f"{geometry_type}?crs=EPSG:{epsg}", "externa", "memory")
        features = []
        for wkt in wkts:
            feature = QgsFeature(layer.fields())
            feature.setGeometry(QgsGeometry.fromWkt(wkt))
            features.append(feature)
        success, _ = layer.dataProvider().addFeatures(features)
        self.assertTrue(success)
        layer.updateExtents()
        return layer


@unittest.skipUnless(HAVE_QGIS, "PyQGIS indisponível")
class TerrainQgisTests(RasterTestCase):
    def test_soil_water_returns_millimetres(self):
        from agroplan.algorithms.terrain import SoilWaterAlgorithm

        result = self.run_algorithm(SoilWaterAlgorithm, {
            "FIELD_CAPACITY": 32, "WILTING_POINT": 12, "ROOT_DEPTH": 0.5,
        })
        self.assertAlmostEqual(result["AVAILABLE_MM"], 100)

    def test_contours_of_east_rising_plane_have_defined_elevation(self):
        from agroplan.algorithms.terrain import ContoursAlgorithm

        dem = self.raster([[0, 2, 4, 6, 8] for _ in range(5)])
        result = self.run_algorithm(ContoursAlgorithm, {
            "DEM": dem, "INTERVAL": 3, "OUTPUT": QgsProcessing.TEMPORARY_OUTPUT,
        })
        contours = result["OUTPUT"]
        if isinstance(contours, str):
            contours = QgsVectorLayer(contours, "curvas", "ogr")
        self.assertTrue(contours.isValid())
        self.assertEqual(sorted(feature["elev_m"] for feature in contours.getFeatures()), [3, 6])

    def test_slope_and_aspect_of_east_rising_plane(self):
        from agroplan.algorithms.terrain import SlopeAspectAlgorithm

        dem = self.raster([[0, 2, 4, 6, 8] for _ in range(5)])
        result = self.run_algorithm(SlopeAspectAlgorithm, {
            "DEM": dem, "SLOPE": QgsProcessing.TEMPORARY_OUTPUT,
            "ASPECT": QgsProcessing.TEMPORARY_OUTPUT, "AS_PERCENT": True,
        })
        for key, expected in (("SLOPE", 20), ("ASPECT", 270)):
            layer = result[key]
            if isinstance(layer, str):
                layer = QgsRasterLayer(layer, key)
            self.assertTrue(layer.isValid())
            value, ok = layer.dataProvider().sample(QgsPointXY(500025, 975), 1)
            self.assertTrue(ok)
            self.assertAlmostEqual(value, expected, places=4)

    def test_profile_preserves_nodata_and_does_not_bridge_gap(self):
        from agroplan.algorithms.terrain import LineProfileAlgorithm

        dem = self.raster([[0, 2, -9999, 6, 8] for _ in range(5)])
        line = self.vector("LineString", "LINESTRING(500005 975,500045 975)")
        result = self.run_algorithm(LineProfileAlgorithm, {
            "DEM": dem, "LINES": line, "STEP": 10, "OUTPUT": "memory:",
        })
        samples = sorted(result["OUTPUT"].getFeatures(), key=lambda f: f["dist_m"])
        self.assertEqual([f["dist_m"] for f in samples], [0, 10, 20, 30, 40])
        self.assertEqual([samples[i]["elev_m"] for i in (0, 1, 3, 4)], [0, 2, 6, 8])
        self.assertTrue(QgsVariantUtils.isNull(samples[2]["elev_m"]))
        self.assertTrue(QgsVariantUtils.isNull(samples[3]["slope_pct"]))
        self.assertAlmostEqual(samples[1]["slope_pct"], 20)
        self.assertAlmostEqual(samples[4]["slope_pct"], 20)

    def test_profile_rejects_nonmetric_dem(self):
        from agroplan.algorithms.terrain import LineProfileAlgorithm

        dem = self.raster([[0, 2], [0, 2]], epsg=2263)
        line = self.vector("LineString", "LINESTRING(500005 995,500015 995)", epsg=2263)
        with self.assertRaises(QgsProcessingException):
            self.run_algorithm(LineProfileAlgorithm, {
                "DEM": dem, "LINES": line, "STEP": 10, "OUTPUT": "memory:",
            })

    def test_degenerate_line_fails_even_when_context_skips_invalid_geometries(self):
        from agroplan.algorithms.terrain import LineProfileAlgorithm

        self.context.setInvalidGeometryCheck(Qgis.InvalidGeometryCheck.SkipInvalid)
        dem = self.raster([[0, 2], [0, 2]])
        lines = self.vector(
            "LineString", "LINESTRING(500005 995,500015 995)",
            "LINESTRING(500005 985,500005 985)",
        )
        with self.assertRaises(QgsProcessingException):
            self.run_algorithm(LineProfileAlgorithm, {
                "DEM": dem, "LINES": lines, "STEP": 10, "OUTPUT": "memory:",
            })

    def test_profile_reprojects_external_lines_before_sampling(self):
        from agroplan.algorithms.terrain import LineProfileAlgorithm

        dem = self.raster([[0, 2, 4, 6, 8] for _ in range(5)])
        wgs84 = QgsCoordinateReferenceSystem("EPSG:4326")
        transform = QgsCoordinateTransform(dem.crs(), wgs84, self.context.transformContext())
        line_wgs84 = QgsGeometry.fromPolylineXY([
            transform.transform(QgsPointXY(500005, 975)),
            transform.transform(QgsPointXY(500045, 975)),
        ])
        line = self.vector("LineString", line_wgs84.asWkt(), epsg=4326)
        result = self.run_algorithm(LineProfileAlgorithm, {
            "DEM": dem, "LINES": line, "STEP": 50, "OUTPUT": "memory:",
        })
        output = result["OUTPUT"]
        samples = sorted(output.getFeatures(), key=lambda f: f["dist_m"])
        self.assertEqual(output.crs(), dem.crs())
        self.assertEqual([f["elev_m"] for f in samples], [0, 8])
        self.assertAlmostEqual(samples[-1]["dist_m"], 40, places=6)

    def test_slope_output_cannot_replace_the_dem(self):
        from agroplan.algorithms.terrain import SlopeAspectAlgorithm

        dem = self.raster([[0, 2, 4, 6, 8] for _ in range(5)])
        with self.assertRaises(QgsProcessingException):
            self.run_algorithm(SlopeAspectAlgorithm, {
                "DEM": dem, "SLOPE": dem.source(),
                "ASPECT": QgsProcessing.TEMPORARY_OUTPUT,
            })
        elevation, ok = dem.dataProvider().sample(QgsPointXY(500025, 975), 1)
        self.assertTrue(ok)
        self.assertEqual(elevation, 4)


if __name__ == "__main__":
    unittest.main()
