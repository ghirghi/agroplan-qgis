import unittest

from tests.test_terrain_qgis import RasterTestCase
from tests.qgis_support import HAVE_QGIS

if HAVE_QGIS:
    from qgis.core import QgsApplication, QgsProcessing, QgsProcessingException


@unittest.skipUnless(HAVE_QGIS, "PyQGIS indisponível")
class HydrologyQgisTests(RasterTestCase):
    def require_grass(self, module):
        registry = QgsApplication.processingRegistry()
        if not any(registry.algorithmById(f"{provider}:{module}") for provider in ("grass", "grass7")):
            self.skipTest(f"Backend {module} indisponível")

    def test_missing_grass_module_produces_actionable_error(self):
        from agroplan.algorithms.hydrology import grass_algorithm

        with self.assertRaisesRegex(QgsProcessingException, "GRASS"):
            grass_algorithm("r.agroplan_unavailable", ())

    def test_lake_integrates_only_connected_wet_cells(self):
        from agroplan.algorithms.hydrology import SurfaceStorageAlgorithm

        self.require_grass("r.lake")
        dem = self.raster([
            [10, 10, 10, 10, 10],
            [10, 2, 3, 10, 10],
            [10, 10, 10, 10, 10],
            [10, 10, 10, 2, 10],
            [10, 10, 10, 10, 10],
        ])
        result = self.run_algorithm(SurfaceStorageAlgorithm, {
            "DEM": dem, "POINT": "500015,985 [EPSG:32623]", "WATER_LEVEL": 5,
            "DEPTH": QgsProcessing.TEMPORARY_OUTPUT,
        })
        self.assertAlmostEqual(result["VOLUME_M3"], 500, places=4)
        self.assertAlmostEqual(result["WET_AREA_M2"], 200, places=4)

    def test_watershed_creates_requested_products(self):
        from agroplan.algorithms.hydrology import WatershedAlgorithm

        self.require_grass("r.watershed")
        dem = self.raster([[100 + r + c for c in range(12)] for r in range(12)])
        outputs = ("DIRECTION", "ACCUMULATION", "STREAMS", "BASINS")
        result = self.run_algorithm(WatershedAlgorithm, {
            "DEM": dem, "THRESHOLD": 3,
            **dict.fromkeys(outputs, QgsProcessing.TEMPORARY_OUTPUT),
        })
        for key in outputs:
            self.assertTrue(result[key], key)


if __name__ == "__main__":
    unittest.main()
