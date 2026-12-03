import unittest

from tests.test_terrain_qgis import RasterTestCase
from tests.qgis_support import HAVE_QGIS

if HAVE_QGIS:
    from qgis.core import Qgis, QgsProcessingException, QgsVariantUtils


@unittest.skipUnless(HAVE_QGIS, "PyQGIS indisponível")
class OrientationQgisTests(RasterTestCase):
    def test_rectangular_field_pass_count_coverage_and_east_rising_dem(self):
        from agroplan.algorithms.orientation import PlantingOrientationAlgorithm

        field = self.vector("Polygon", "POLYGON((500005 975,500045 975,500045 995,500005 995,500005 975))")
        dem = self.raster([[0, 2, 4, 6, 8] for _ in range(5)])
        result = self.run_algorithm(PlantingOrientationAlgorithm, {
            "AREA": field, "DEM": dem, "SPACING": 10, "ANGLE_STEP": 90,
            "SAMPLE_STEP": 10, "OUTPUT": "memory:",
        })
        candidates = {feature["azimuth_deg"]: feature for feature in result["OUTPUT"].getFeatures()}
        self.assertEqual(set(candidates), {0, 90})
        self.assertEqual(candidates[0]["pass_count"], 4)
        self.assertEqual(candidates[90]["pass_count"], 2)
        for axis in (0, 90):
            self.assertAlmostEqual(candidates[axis]["total_m"], 80)
            self.assertAlmostEqual(candidates[axis]["coverage_pct"], 100)
            self.assertAlmostEqual(candidates[axis]["sampled_pct"], 100)
        self.assertAlmostEqual(candidates[0]["mean_slope_pct"], 0)
        self.assertAlmostEqual(candidates[90]["mean_slope_pct"], 20)

    def test_hole_splits_a_pass_and_reduces_swath_coverage_without_dem(self):
        from agroplan.algorithms.orientation import PlantingOrientationAlgorithm

        field = self.vector(
            "Polygon",
            "POLYGON((500005 975,500045 975,500045 995,500005 995,500005 975),"
            "(500007 980,500007 990,500013 990,500013 980,500007 980))",
        )
        result = self.run_algorithm(PlantingOrientationAlgorithm, {
            "AREA": field, "SPACING": 10, "ANGLE_MAX": 90, "ANGLE_STEP": 90,
            "OUTPUT": "memory:",
        })
        rows = list(result["OUTPUT"].getFeatures())
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["pass_count"], 5)
        self.assertAlmostEqual(row["total_m"], 70)
        self.assertAlmostEqual(row["coverage_pct"], 100 * 700 / 740)
        self.assertTrue(QgsVariantUtils.isNull(row["sampled_pct"]))
        self.assertTrue(QgsVariantUtils.isNull(row["mean_slope_pct"]))

    def test_returned_phase_reproduces_candidate_passes_in_straight_lines(self):
        from agroplan.algorithms.geometry import StraightLinesAlgorithm
        from agroplan.algorithms.orientation import PlantingOrientationAlgorithm

        field = self.vector("Polygon", "POLYGON((0 7,20 7,20 27,0 27,0 7))")
        result = self.run_algorithm(PlantingOrientationAlgorithm, {
            "AREA": field, "SPACING": 10, "ANGLE_STEP": 45, "OUTPUT": "memory:",
        })
        rows = {row["azimuth_deg"]: row for row in result["OUTPUT"].getFeatures()}
        self.assertEqual(rows[0]["phase_m"], 5)
        self.assertEqual(rows[90]["phase_m"], 8)
        self.assertEqual(rows[0]["pass_count"], 2)
        for azimuth, row in rows.items():
            with self.subTest(azimuth=azimuth):
                generated = self.run_algorithm(StraightLinesAlgorithm, {
                    "INPUT": field, "AZIMUTH": azimuth, "SPACING": 10,
                    "PHASE": row["phase_m"], "OUTPUT": "memory:",
                })
                passes = list(generated["OUTPUT"].getFeatures())
                self.assertEqual(len(passes), row["pass_count"])
                self.assertAlmostEqual(sum(f.geometry().length() for f in passes), row["total_m"])

    def test_invalid_polygon_fails_even_when_context_skips_invalid_geometries(self):
        from agroplan.algorithms.orientation import PlantingOrientationAlgorithm

        self.context.setInvalidGeometryCheck(Qgis.InvalidGeometryCheck.SkipInvalid)
        field = self.vector(
            "Polygon", "POLYGON((0 0,20 0,20 20,0 20,0 0))",
            "POLYGON((30 0,50 20,30 20,50 0,30 0))",
        )
        with self.assertRaises(QgsProcessingException):
            self.run_algorithm(PlantingOrientationAlgorithm, {
                "AREA": field, "SPACING": 10, "ANGLE_STEP": 90, "OUTPUT": "memory:",
            })


if __name__ == "__main__":
    unittest.main()
