import unittest

from tests.qgis_support import HAVE_QGIS, ensure_qgis

if HAVE_QGIS:
    from qgis.core import (
        QgsFeature,
        QgsGeometry,
        QgsProcessingContext,
        QgsProcessingException,
        QgsProcessingFeedback,
        QgsProcessingFeatureSourceDefinition,
        QgsVectorLayer,
    )


def memory_layer(geometry_type, *wkts, crs="EPSG:3857"):
    layer = QgsVectorLayer(f"{geometry_type}?crs={crs}", "fixture", "memory")
    features = []
    for wkt in wkts:
        feature = QgsFeature(layer.fields())
        feature.setGeometry(QgsGeometry.fromWkt(wkt))
        features.append(feature)
    success, _ = layer.dataProvider().addFeatures(features)
    if not success:
        raise RuntimeError("Failed to write test fixture")
    layer.updateExtents()
    return layer


def run_algorithm(algorithm, inputs, *outputs, feedback=None, context=None):
    algorithm.initAlgorithm()
    context = context or QgsProcessingContext()
    parameters = {**inputs, **dict.fromkeys(outputs, "memory:")}
    result = algorithm.processAlgorithm(
        parameters, context, feedback or QgsProcessingFeedback()
    )
    return {
        key: context.takeResultLayer(result[key])
        for key in outputs
    }


@unittest.skipUnless(HAVE_QGIS, "Runtime QGIS indisponível")
class GeometryAlgorithmTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = ensure_qgis()

    def test_operational_area_subtracts_reprojected_obstacle(self):
        from agroplan.algorithms.geometry import OperationalAreaAlgorithm

        area = memory_layer("Polygon", "POLYGON((0 0,12 0,12 12,0 12,0 0))")
        obstacles = memory_layer(
            "Polygon",
            "POLYGON((0.00004491576 0.00004491576,0.00006288207 0.00004491576,"
            "0.00006288207 0.00006288207,0.00004491576 0.00006288207,"
            "0.00004491576 0.00004491576))",
            crs="EPSG:4326",
        )
        result = run_algorithm(
            OperationalAreaAlgorithm(), {"INPUT": area, "OBSTACLES": obstacles},
            "OPERATIONAL_AREA", "HEADLAND", "EXTERNAL_BOUNDARY", "INTERNAL_BOUNDARY",
        )

        operational = next(result["OPERATIONAL_AREA"].getFeatures()).geometry()
        outside = next(result["EXTERNAL_BOUNDARY"].getFeatures()).geometry()
        inside = next(result["INTERNAL_BOUNDARY"].getFeatures()).geometry()
        self.assertAlmostEqual(operational.area(), 140.0, places=4)
        self.assertAlmostEqual(outside.length(), 48.0)
        self.assertAlmostEqual(inside.length(), 8.0, places=4)
        self.assertEqual(next(area.getFeatures()).geometry().area(), 144.0)

    def test_headland_is_outside_the_plantable_polygon(self):
        from agroplan.algorithms.geometry import OperationalAreaAlgorithm

        area = memory_layer("Polygon", "POLYGON((0 0,12 0,12 12,0 12,0 0))")
        result = run_algorithm(
            OperationalAreaAlgorithm(), {"INPUT": area, "HEADLAND_WIDTH": 1.0},
            "OPERATIONAL_AREA", "HEADLAND", "EXTERNAL_BOUNDARY", "INTERNAL_BOUNDARY",
        )

        plantable = next(result["OPERATIONAL_AREA"].getFeatures()).geometry()
        headland = next(result["HEADLAND"].getFeatures()).geometry()
        self.assertEqual(plantable.area(), 100.0)
        self.assertEqual(headland.area(), 44.0)
        self.assertEqual(plantable.intersection(headland).area(), 0.0)

    def test_straight_lines_share_global_phase_across_parts_and_holes(self):
        from agroplan.algorithms.geometry import StraightLinesAlgorithm

        area = memory_layer(
            "MultiPolygon",
            "MULTIPOLYGON(((10 0,24 0,24 12,10 12,10 0),"
            "(14 4,18 4,18 8,14 8,14 4)),((27 0,31 0,31 5,27 5,27 0)))",
        )
        result = run_algorithm(
            StraightLinesAlgorithm(),
            {"INPUT": area, "AZIMUTH": 0, "SPACING": 4, "PHASE": 0},
            "OUTPUT",
        )

        actual = []
        for feature in result["OUTPUT"].getFeatures():
            geometry = feature.geometry()
            bounds = geometry.boundingBox()
            self.assertAlmostEqual(bounds.xMinimum(), bounds.xMaximum())
            self.assertTrue(geometry.difference(next(area.getFeatures()).geometry()).isEmpty())
            actual.append((feature["pass_idx"], bounds.xMinimum(), geometry.length()))
        self.assertEqual(
            sorted(actual),
            [(3, 12.0, 12.0), (4, 16.0, 4.0), (4, 16.0, 4.0),
             (5, 20.0, 12.0), (6, 24.0, 12.0), (7, 28.0, 5.0)],
        )

    def test_eastward_lines_use_signed_phase_across_crs_origin(self):
        from agroplan.algorithms.geometry import StraightLinesAlgorithm

        area = memory_layer("Polygon", "POLYGON((0 0,10 0,10 12,0 12,0 0))")
        result = run_algorithm(
            StraightLinesAlgorithm(),
            {"INPUT": area, "AZIMUTH": 90, "SPACING": 4, "PHASE": 1},
            "OUTPUT",
        )

        actual = {}
        for feature in result["OUTPUT"].getFeatures():
            bounds = feature.geometry().boundingBox()
            self.assertAlmostEqual(bounds.yMinimum(), bounds.yMaximum())
            actual[feature["pass_idx"]] = round(bounds.yMinimum(), 8)
        self.assertEqual(actual, {-3: 11.0, -2: 7.0, -1: 3.0})

    def test_uses_only_selected_features(self):
        from agroplan.algorithms.geometry import StraightLinesAlgorithm

        area = memory_layer(
            "Polygon", "POLYGON((1 0,3 0,3 5,1 5,1 0))",
            "POLYGON((11 0,13 0,13 5,11 5,11 0))",
        )
        features = sorted(area.getFeatures(), key=lambda feature: feature.id())
        area.selectByIds([features[1].id()])
        context = QgsProcessingContext()
        context.temporaryLayerStore().addMapLayer(area)
        source = QgsProcessingFeatureSourceDefinition(area.id(), selectedFeaturesOnly=True)
        result = run_algorithm(
            StraightLinesAlgorithm(), {"INPUT": source, "SPACING": 2},
            "OUTPUT", context=context,
        )

        self.assertEqual([feature["pass_idx"] for feature in result["OUTPUT"].getFeatures()], [6])

    def test_straight_lines_reject_unusable_inputs_and_excessive_work(self):
        from agroplan.algorithms.geometry import StraightLinesAlgorithm

        rectangle = "POLYGON((0 0,10 0,10 10,0 10,0 0))"
        projected = memory_layer("Polygon", rectangle)
        invalid = memory_layer("Polygon", "POLYGON((0 0,6 6,0 6,6 0,0 0))")
        for layer, spacing in (
            (memory_layer("Polygon", rectangle, crs="EPSG:4326"), 3.0),
            (memory_layer("Polygon", rectangle, crs="EPSG:2277"), 3.0),
            (invalid, 3.0),
            (projected, 0.0),
            (projected, float("inf")),
            (projected, 1e-7),
        ):
            with self.subTest(spacing=spacing, crs=layer.crs().authid()):
                with self.assertRaises(QgsProcessingException):
                    run_algorithm(
                        StraightLinesAlgorithm(), {"INPUT": layer, "SPACING": spacing},
                        "OUTPUT",
                    )

    def test_canceled_run_raises(self):
        from agroplan.algorithms.geometry import StraightLinesAlgorithm

        area = memory_layer("Polygon", "POLYGON((0 0,12 0,12 12,0 12,0 0))")
        feedback = QgsProcessingFeedback()
        feedback.cancel()

        with self.assertRaises(QgsProcessingException):
            run_algorithm(StraightLinesAlgorithm(), {"INPUT": area}, "OUTPUT", feedback=feedback)

    def test_curves_can_use_external_reference_without_polygon(self):
        from agroplan.algorithms.geometry import CurvedLinesAlgorithm

        reference = memory_layer("LineString", "LINESTRING(0 0,0 20)")
        result = run_algorithm(
            CurvedLinesAlgorithm(), {"INPUT": reference, "SPACING": 3, "OFFSET_COUNT": 1},
            "OUTPUT",
        )

        by_index = {
            feature["pass_idx"]: feature.geometry().boundingBox().xMinimum()
            for feature in result["OUTPUT"].getFeatures()
        }
        self.assertEqual(by_index, {-1: 3.0, 0: 0.0, 1: -3.0})

    def test_curves_reject_tight_turns_and_self_intersections(self):
        from agroplan.algorithms.geometry import CurvedLinesAlgorithm

        for wkt in (
            "LINESTRING(0 0,10 0,10 10)",
            "LINESTRING(0 0,10 10,0 10,10 0)",
        ):
            with self.subTest(wkt=wkt), self.assertRaises(QgsProcessingException):
                run_algorithm(
                    CurvedLinesAlgorithm(),
                    {"INPUT": memory_layer("LineString", wkt), "MIN_RADIUS": 5, "OFFSET_COUNT": 0},
                    "OUTPUT",
                )

    def test_curved_offsets_recheck_radius_after_offsetting(self):
        from agroplan.algorithms.geometry import CurvedLinesAlgorithm

        reference = memory_layer(
            "CircularString", "CIRCULARSTRING(100 0,70.7106781 70.7106781,0 100)"
        )
        with self.assertRaisesRegex(QgsProcessingException, "passada 1"):
            run_algorithm(
                CurvedLinesAlgorithm(),
                {"INPUT": reference, "SPACING": 18, "OFFSET_COUNT": 1, "MIN_RADIUS": 90},
                "OUTPUT",
            )

    def test_curve_reference_is_transformed_to_mask_crs(self):
        from agroplan.algorithms.geometry import CurvedLinesAlgorithm

        reference = memory_layer(
            "LineString", "LINESTRING(0 0,0 0.0001796631)", crs="EPSG:4326"
        )
        mask = memory_layer("Polygon", "POLYGON((-2 5,2 5,2 15,-2 15,-2 5))")
        result = run_algorithm(
            CurvedLinesAlgorithm(),
            {"INPUT": reference, "AREA": mask, "SPACING": 3, "OFFSET_COUNT": 1},
            "OUTPUT",
        )

        output = result["OUTPUT"]
        self.assertEqual(output.crs().authid(), "EPSG:3857")
        self.assertEqual(output.featureCount(), 1)
        feature = next(output.getFeatures())
        self.assertEqual(feature["pass_idx"], 0)
        self.assertAlmostEqual(feature["length_m"], 10.0)

    def test_curved_radius_check_uses_only_the_clipped_segments(self):
        from agroplan.algorithms.geometry import CurvedLinesAlgorithm

        reference = memory_layer("LineString", "LINESTRING(0 0,0 20,20 20)")
        mask = memory_layer("Polygon", "POLYGON((-2 5,2 5,2 15,-2 15,-2 5))")
        result = run_algorithm(
            CurvedLinesAlgorithm(),
            {"INPUT": reference, "AREA": mask, "OFFSET_COUNT": 0, "MIN_RADIUS": 5},
            "OUTPUT",
        )

        output = result["OUTPUT"]
        self.assertEqual(output.featureCount(), 1)
        self.assertEqual(next(output.getFeatures())["length_m"], 10.0)
