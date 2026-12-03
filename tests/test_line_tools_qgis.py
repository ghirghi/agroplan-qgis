import json
import math
from pathlib import Path
import tempfile
import unittest

from tests.qgis_support import HAVE_QGIS, ensure_qgis
from tests.test_geometry_qgis import memory_layer, run_algorithm

if HAVE_QGIS:
    from qgis.PyQt.QtCore import QMetaType
    from qgis.core import (
        QgsFeature,
        QgsField,
        QgsGeometry,
        QgsProcessingContext,
        QgsProcessingException,
        QgsProcessingFeatureSourceDefinition,
        QgsProcessingFeedback,
        QgsVectorLayer,
    )


def parts(geometry):
    return geometry.asMultiPolyline() if geometry.isMultipart() else [geometry.asPolyline()]


@unittest.skipUnless(HAVE_QGIS, "Runtime QGIS indisponível")
class MachineLineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = ensure_qgis()

    def test_smooth_samples_endpoints_and_a_short_final_interval(self):
        from agroplan.algorithms.line_tools import SmoothMachineLinesAlgorithm

        source = memory_layer("LineString", "LINESTRING(0 0,11 0)")
        result = run_algorithm(
            SmoothMachineLinesAlgorithm(),
            {"INPUT": source, "VERTEX_INTERVAL": 3, "MAX_VERTICES": 5},
            "OUTPUT",
        )

        feature = next(result["OUTPUT"].getFeatures())
        vertices = parts(feature.geometry())[0]
        self.assertEqual([(point.x(), point.y()) for point in vertices], [(0, 0), (3, 0), (6, 0), (9, 0), (11, 0)])
        self.assertEqual(feature["verts_in"], 2)
        self.assertEqual(feature["verts_out"], 5)

    def test_smooth_rounds_corner_while_preserving_endpoints(self):
        from agroplan.algorithms.line_tools import SmoothMachineLinesAlgorithm

        source = memory_layer("LineString", "LINESTRING(0 0,10 0,10 10)")
        result = run_algorithm(
            SmoothMachineLinesAlgorithm(),
            {"INPUT": source, "VERTEX_INTERVAL": 0.5, "ITERATIONS": 1, "OFFSET": 0.25},
            "OUTPUT",
        )

        geometry = next(result["OUTPUT"].getFeatures()).geometry()
        vertices = parts(geometry)[0]
        self.assertEqual((vertices[0].x(), vertices[0].y()), (0, 0))
        self.assertEqual((vertices[-1].x(), vertices[-1].y()), (10, 10))
        self.assertGreater(geometry.distance(QgsGeometry.fromWkt("POINT(10 0)")), 1.5)
        for first, second in zip(vertices, vertices[1:]):
            chord = math.hypot(second.x() - first.x(), second.y() - first.y())
            self.assertLessEqual(chord, 0.5 + 1e-9)

    def test_smoothing_budget_is_shared_across_parts(self):
        from agroplan.algorithms.line_tools import SmoothMachineLinesAlgorithm

        source = memory_layer("MultiLineString", "MULTILINESTRING((0 0,9 0),(0 10,9 10))")
        with self.assertRaisesRegex(QgsProcessingException, "vértices"):
            run_algorithm(
                SmoothMachineLinesAlgorithm(),
                {"INPUT": source, "VERTEX_INTERVAL": 3, "MAX_VERTICES": 7},
                "OUTPUT",
            )

        result = run_algorithm(
            SmoothMachineLinesAlgorithm(),
            {"INPUT": source, "VERTEX_INTERVAL": 3, "MAX_VERTICES": 8},
            "OUTPUT",
        )
        feature = next(result["OUTPUT"].getFeatures())
        self.assertEqual([len(line) for line in parts(feature.geometry())], [4, 4])
        self.assertEqual(feature["verts_out"], 8)

    def test_closed_line_keeps_its_first_vertex_and_closure(self):
        from agroplan.algorithms.line_tools import SmoothMachineLinesAlgorithm

        source = memory_layer("LineString", "LINESTRING(0 0,10 0,10 10,0 10,0 0)")
        result = run_algorithm(
            SmoothMachineLinesAlgorithm(), {"INPUT": source, "VERTEX_INTERVAL": 2}, "OUTPUT"
        )

        result_part = parts(next(result["OUTPUT"].getFeatures()).geometry())[0]
        self.assertEqual((result_part[0].x(), result_part[0].y()), (0, 0))
        self.assertEqual(result_part[-1], result_part[0])

    def test_simplify_removes_redundant_vertices_and_preserves_endpoints(self):
        from agroplan.algorithms.line_tools import SimplifyMachineLinesAlgorithm

        source = memory_layer("LineString", "LINESTRING(0 0,2 0.1,5 -0.1,10 0)")
        result = run_algorithm(
            SimplifyMachineLinesAlgorithm(), {"INPUT": source, "TOLERANCE": 0.2}, "OUTPUT"
        )

        feature = next(result["OUTPUT"].getFeatures())
        self.assertEqual([(point.x(), point.y()) for point in parts(feature.geometry())[0]], [(0, 0), (10, 0)])
        self.assertEqual(feature["verts_in"], 4)
        self.assertEqual(feature["verts_out"], 2)
        self.assertEqual(len(parts(next(source.getFeatures()).geometry())[0]), 4)

    def test_simplify_preserves_closure_and_start_vertex(self):
        from agroplan.algorithms.line_tools import SimplifyMachineLinesAlgorithm

        source = memory_layer("LineString", "LINESTRING(0 0,5 0,10 0,10 10,0 10,0 0)")
        result = run_algorithm(
            SimplifyMachineLinesAlgorithm(), {"INPUT": source, "TOLERANCE": 1}, "OUTPUT"
        )

        feature = next(result["OUTPUT"].getFeatures())
        vertices = parts(feature.geometry())[0]
        self.assertEqual((vertices[0].x(), vertices[0].y()), (0, 0))
        self.assertEqual(vertices[0], vertices[-1])
        self.assertEqual(feature["verts_out"], 5)

    def test_selection_retains_attributes_and_original_z(self):
        from agroplan.algorithms.line_tools import SimplifyMachineLinesAlgorithm

        source = QgsVectorLayer("LineStringZ?crs=EPSG:3857", "Passadas medidas", "memory")
        provider = source.dataProvider()
        provider.addAttributes([QgsField("row_id", QMetaType.Type.QString)])
        source.updateFields()
        rows = []
        for identifier, y in (("A", 0), ("B", 10)):
            feature = QgsFeature(source.fields())
            feature.setAttributes([identifier])
            feature.setGeometry(QgsGeometry.fromWkt(f"LINESTRING Z (0 {y} 12,5 {y} 16,10 {y} 15)"))
            rows.append(feature)
        success, _ = provider.addFeatures(rows)
        self.assertTrue(success)
        selected = next(feature for feature in source.getFeatures() if feature["row_id"] == "B")
        source.selectByIds([selected.id()])
        context = QgsProcessingContext()
        context.temporaryLayerStore().addMapLayer(source)
        definition = QgsProcessingFeatureSourceDefinition(source.id(), selectedFeaturesOnly=True)

        result = run_algorithm(
            SimplifyMachineLinesAlgorithm(), {"INPUT": definition, "TOLERANCE": 0.2},
            "OUTPUT", context=context,
        )

        output = list(result["OUTPUT"].getFeatures())
        self.assertEqual([feature["row_id"] for feature in output], ["B"])
        self.assertFalse(output[0].geometry().constGet().is3D())
        self.assertEqual(source.selectedFeatureIds(), [selected.id()])
        self.assertTrue(source.getFeature(selected.id()).geometry().constGet().is3D())

    def test_optional_deviation_rejects_excess_change(self):
        from agroplan.algorithms.line_tools import SimplifyMachineLinesAlgorithm

        source = memory_layer("LineString", "LINESTRING(0 0,5 1,10 0)")
        with self.assertRaisesRegex(QgsProcessingException, "Desvio"):
            run_algorithm(
                SimplifyMachineLinesAlgorithm(),
                {"INPUT": source, "TOLERANCE": 2, "MAX_DEVIATION": 0.5}, "OUTPUT",
            )

    def test_optional_radius_rejects_a_tight_smoothed_turn(self):
        from agroplan.algorithms.line_tools import SmoothMachineLinesAlgorithm

        source = memory_layer("LineString", "LINESTRING(0 0,10 0,10 10)")
        with self.assertRaisesRegex(QgsProcessingException, "Raio aproximado"):
            run_algorithm(
                SmoothMachineLinesAlgorithm(),
                {"INPUT": source, "VERTEX_INTERVAL": 0.5, "MIN_RADIUS": 10}, "OUTPUT",
            )

    def test_rejects_non_simple_lines_and_non_metric_crs(self):
        from agroplan.algorithms.line_tools import SmoothMachineLinesAlgorithm

        for source in (
            memory_layer("LineString", "LINESTRING(0 0,10 10,0 10,10 0)"),
            memory_layer("LineString", "LINESTRING(0 0,0.005 0.005)", crs="EPSG:4326"),
        ):
            with self.subTest(crs=source.crs().authid()), self.assertRaises(QgsProcessingException):
                run_algorithm(SmoothMachineLinesAlgorithm(), {"INPUT": source}, "OUTPUT")

    def test_cancellation_raises(self):
        from agroplan.algorithms.line_tools import SmoothMachineLinesAlgorithm

        source = memory_layer("LineString", "LINESTRING(0 0,10 0)")
        feedback = QgsProcessingFeedback()
        feedback.cancel()
        with self.assertRaisesRegex(QgsProcessingException, "cancelada"):
            run_algorithm(SmoothMachineLinesAlgorithm(), {"INPUT": source}, "OUTPUT", feedback=feedback)

    def test_cannot_write_over_external_source_file(self):
        from agroplan.algorithms.line_tools import SimplifyMachineLinesAlgorithm

        document = {
            "type": "FeatureCollection",
            "crs": {"type": "name", "properties": {"name": "EPSG:3857"}},
            "features": [{
                "type": "Feature",
                "properties": {"row_id": "B"},
                "geometry": {"type": "LineString", "coordinates": [[0, 0], [10, 0]]},
            }],
        }
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "passes.geojson"
            original = json.dumps(document).encode("utf-8")
            path.write_bytes(original)
            source = QgsVectorLayer(str(path), "Linhas externas", "ogr")
            self.assertTrue(source.isValid())
            algorithm = SimplifyMachineLinesAlgorithm()
            algorithm.initAlgorithm()
            with self.assertRaisesRegex(QgsProcessingException, "coincide"):
                algorithm.processAlgorithm(
                    {"INPUT": source, "OUTPUT": str(path)}, QgsProcessingContext(), QgsProcessingFeedback()
                )
            self.assertEqual(path.read_bytes(), original)
            del source
