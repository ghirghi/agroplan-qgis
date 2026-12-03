import json
import unittest
from pathlib import Path
from tests.qgis_support import HAVE_QGIS
from tests.test_terrain_qgis import RasterTestCase

if HAVE_QGIS:
    from qgis.core import QgsProcessingException, QgsVectorLayer


@unittest.skipUnless(HAVE_QGIS, 'Requer runtime PyQGIS real')
class OutputSafetyTests(RasterTestCase):
    def test_multi_raster_source_is_protected_before_merging(self):
        from agroplan.algorithms.safety import validate_output_paths
        from qgis.core import QgsApplication
        dem = self.raster([[1, 2], [3, 4]])
        algorithm = QgsApplication.processingRegistry().algorithmById('gdal:merge').create()
        with self.assertRaises(QgsProcessingException):
            validate_output_paths(algorithm, {'INPUT': [dem], 'OUTPUT': dem.source()}, self.context,
                                  inputs=('INPUT',), outputs=('OUTPUT',))

    def source_rows(self):
        path = Path(self.temp.name) / 'original.geojson'
        content = json.dumps({
            'type': 'FeatureCollection',
            'crs': {'type': 'name', 'properties': {'name': 'EPSG:32623'}},
            'features': [{'type': 'Feature', 'properties': {'row_id': 4},
                          'geometry': {'type': 'LineString', 'coordinates': [[500005, 975], [500005, 995]]}}],
        })
        path.write_text(content, encoding='utf-8')
        layer = QgsVectorLayer(str(path), 'Linhas externas', 'ogr')
        self.assertTrue(layer.isValid())
        self.addCleanup(layer.setDataSource, '', '', 'ogr')
        return path, content, layer

    def test_operational_outputs_must_be_separate_before_first_write(self):
        from agroplan.algorithms.geometry import OperationalAreaAlgorithm
        field = self.vector('Polygon', 'POLYGON((0 0,20 0,20 20,0 20,0 0))')
        path = Path(self.temp.name) / 'same.gpkg'
        with self.assertRaises(QgsProcessingException):
            self.run_algorithm(OperationalAreaAlgorithm, {
                'INPUT': field, 'HEADLAND_WIDTH': 2, 'OPERATIONAL_AREA': str(path),
                'HEADLAND': str(path), 'EXTERNAL_BOUNDARY': 'memory:', 'INTERNAL_BOUNDARY': 'memory:',
            })
        self.assertFalse(path.exists())

    def test_profile_output_must_preserve_external_source(self):
        from agroplan.algorithms.terrain import LineProfileAlgorithm
        path, content, layer = self.source_rows()
        dem = self.raster([[0, 2, 4, 6, 8] for _ in range(5)])
        with self.assertRaises(QgsProcessingException):
            self.run_algorithm(LineProfileAlgorithm, {
                'DEM': dem, 'LINES': layer, 'STEP': 5, 'OUTPUT': str(path),
            })
        self.assertEqual(path.read_text(encoding='utf-8'), content)

    def test_exclusions_output_must_preserve_external_source(self):
        from agroplan.algorithms.tramlines import PlantingExclusionsAlgorithm
        path, content, layer = self.source_rows()
        corridors = self.vector('Polygon',
                               'POLYGON((500004 975,500006 975,500006 995,500004 995,500004 975))')
        with self.assertRaises(QgsProcessingException):
            self.run_algorithm(PlantingExclusionsAlgorithm, {
                'INPUT': layer, 'CORRIDORS': corridors, 'OUTPUT': str(path),
            })
        self.assertEqual(path.read_text(encoding='utf-8'), content)
