import unittest

from tests.qgis_support import HAVE_QGIS, ensure_qgis
from tests.test_geometry_qgis import memory_layer, run_algorithm

if HAVE_QGIS:
    from qgis.core import QgsProcessingException


@unittest.skipUnless(HAVE_QGIS, "Runtime QGIS indisponível")
class TramlineAlgorithmTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = ensure_qgis()

    def test_two_wheel_corridors_use_only_external_sprayer_lines(self):
        from agroplan.algorithms.tramlines import TramlineCorridorsAlgorithm

        passes = memory_layer("LineString", "LINESTRING(0 0,0 20)")
        result = run_algorithm(
            TramlineCorridorsAlgorithm(),
            {"INPUT": passes, "TRACK_WIDTH": 3.0, "TIRE_WIDTH": 0.45, "TOLERANCE": 0.075},
            "OUTPUT",
        )

        pieces = {}
        for feature in result["OUTPUT"].getFeatures():
            geometry = feature.geometry()
            self.assertAlmostEqual(geometry.area(), 12.0)
            self.assertAlmostEqual(feature["width_m"], 0.60)
            self.assertEqual(feature["pass_fid"], next(passes.getFeatures()).id())
            pieces[feature["side"]] = geometry.boundingBox()
        self.assertEqual(set(pieces), {"esquerda", "direita"})
        self.assertAlmostEqual(pieces["esquerda"].xMinimum(), -1.8)
        self.assertAlmostEqual(pieces["direita"].xMinimum(), 1.2)
        self.assertAlmostEqual(pieces["direita"].yMaximum(), 20.0)

    def test_external_corridors_are_reprojected_and_overlap_is_counted_once(self):
        from agroplan.algorithms.tramlines import PlantingExclusionsAlgorithm

        rows = memory_layer("LineString", "LINESTRING(0 0,20 0)", "LINESTRING(0 10,20 10)")
        corridors = memory_layer(
            "Polygon",
            "POLYGON((0.00004491576 -0.00000898315,0.00006288207 -0.00000898315,"
            "0.00006288207 0.00000898315,0.00004491576 0.00000898315,"
            "0.00004491576 -0.00000898315))",
            "POLYGON((0.00005389892 -0.00000898315,0.00007186522 -0.00000898315,"
            "0.00007186522 0.00000898315,0.00005389892 0.00000898315,"
            "0.00005389892 -0.00000898315))",
            crs="EPSG:4326",
        )
        result = run_algorithm(
            PlantingExclusionsAlgorithm(), {"INPUT": rows, "CORRIDORS": corridors}, "OUTPUT",
        )

        segments = list(result["OUTPUT"].getFeatures())
        row = next(feature for feature in rows.getFeatures() if feature.geometry().boundingBox().yMinimum() == 0)
        self.assertEqual(len(segments), 1)
        self.assertEqual(segments[0]["row_fid"], row.id())
        self.assertAlmostEqual(segments[0]["length_m"], 3.0, places=4)
        self.assertAlmostEqual(segments[0].geometry().length(), 3.0, places=4)

    def test_nonintersecting_external_inputs_produce_empty_output(self):
        from agroplan.algorithms.tramlines import PlantingExclusionsAlgorithm

        rows = memory_layer("LineString", "LINESTRING(0 0,0 100)")
        corridors = memory_layer("Polygon", "POLYGON((1 0,3 0,3 5,1 5,1 0))")
        result = run_algorithm(
            PlantingExclusionsAlgorithm(), {"INPUT": rows, "CORRIDORS": corridors}, "OUTPUT",
        )

        self.assertEqual(result["OUTPUT"].featureCount(), 0)

    def test_exclusions_preserve_seed_row_attributes_when_names_collide(self):
        from qgis.PyQt.QtCore import QMetaType
        from qgis.core import QgsField

        from agroplan.algorithms.tramlines import PlantingExclusionsAlgorithm

        rows = memory_layer("LineString", "LINESTRING(0 0,20 0)")
        provider = rows.dataProvider()
        provider.addAttributes([
            QgsField("row_id", QMetaType.Type.QString), QgsField("fid", QMetaType.Type.Int),
            QgsField("length_m", QMetaType.Type.Double),
        ])
        rows.updateFields()
        feature_id = next(rows.getFeatures()).id()
        provider.changeAttributeValues({feature_id: {0: "A-14", 1: 122, 2: 20.0}})
        corridors = memory_layer(
            "Polygon", "POLYGON((1 -1,3 -1,3 1,1 1,1 -1))",
            "POLYGON((7 -1,9 -1,9 1,7 1,7 -1))",
        )
        result = run_algorithm(
            PlantingExclusionsAlgorithm(), {"INPUT": rows, "CORRIDORS": corridors}, "OUTPUT",
        )

        segments = list(result["OUTPUT"].getFeatures())
        self.assertEqual(len(segments), 2)
        for segment in segments:
            self.assertEqual(segment["row_id"], "A-14")
            self.assertEqual(segment["src_fid"], 122)
            self.assertEqual(segment["src_length_m"], 20.0)
            self.assertEqual(segment["length_m"], 2.0)

    def test_fails_when_sprayer_centerline_crosses_itself(self):
        from agroplan.algorithms.tramlines import TramlineCorridorsAlgorithm

        passes = memory_layer("LineString", "LINESTRING(0 0,10 10,0 10,10 0)")
        with self.assertRaises(QgsProcessingException):
            run_algorithm(TramlineCorridorsAlgorithm(), {"INPUT": passes}, "OUTPUT")
