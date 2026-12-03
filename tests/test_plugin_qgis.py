import tempfile
import json
import unittest
from pathlib import Path
from tests.qgis_support import HAVE_QGIS, ensure_qgis


@unittest.skipUnless(HAVE_QGIS, 'Requer runtime PyQGIS real')
class PluginIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = ensure_qgis()

    def test_provider_exposes_every_tool_without_project_or_grass(self):
        from qgis.core import QgsApplication
        from agroplan.catalog import TOOLS
        from agroplan.provider import AgroPlanProvider
        registry = QgsApplication.processingRegistry()
        provider = AgroPlanProvider()
        self.assertTrue(registry.addProvider(provider))
        try:
            self.assertEqual({alg.name() for alg in provider.algorithms()},
                             {tool.id for tool in TOOLS})
            for tool in TOOLS:
                algorithm = registry.algorithmById('agroplan:' + tool.id)
                self.assertIsNotNone(algorithm)
                self.assertTrue(algorithm.createInstance().name() == tool.id)
        finally:
            registry.removeProvider(provider)

    def test_dock_opens_tramline_tools_first_with_no_layers_loaded(self):
        from qgis.PyQt.QtWidgets import QMainWindow
        from agroplan.dock import AgroPlanDock
        from qgis.PyQt.QtCore import Qt
        window = QMainWindow()
        dock = AgroPlanDock(window)
        try:
            dock.category.setCurrentIndex(dock.category.findData('Rastros sem plantio'))
            self.assertEqual(dock.tools.count(), 2)
            dock.tools.setCurrentRow(1)
            self.assertEqual(dock.tools.currentItem().data(Qt.ItemDataRole.UserRole),
                             'planting_exclusions')
            self.assertTrue(dock.execute.isEnabled())
            dock.search.setText('nenhuma ferramenta com este texto')
            self.assertEqual(dock.tools.count(), 0)
            self.assertFalse(dock.execute.isEnabled())
            dock.search.clear()
            self.assertTrue(dock.execute.isEnabled())
        finally:
            dock.deleteLater()
            window.deleteLater()

    def test_plugin_load_unload_releases_provider_and_dock(self):
        from qgis.PyQt.QtWidgets import QMainWindow
        from qgis.core import QgsApplication
        from agroplan.plugin import AgroPlanPlugin

        class Interface:
            def __init__(self):
                self.window = QMainWindow()

            def mainWindow(self):
                return self.window

            def addPluginToMenu(self, menu, action):
                self.window.menuBar().addAction(action)

            def removePluginMenu(self, menu, action):
                self.window.menuBar().removeAction(action)

            def addToolBarIcon(self, action):
                pass

            def removeToolBarIcon(self, action):
                pass

            def addDockWidget(self, area, dock):
                self.window.addDockWidget(area, dock)

            def removeDockWidget(self, dock):
                self.window.removeDockWidget(dock)

        interface = Interface()
        plugin = AgroPlanPlugin(interface)
        try:
            plugin.initGui()
            plugin.initGui()
            plugin.run()
            self.assertIsNotNone(plugin.dock)
            self.assertIsNotNone(QgsApplication.processingRegistry().providerById('agroplan'))
            plugin.unload()
            self.assertIsNone(QgsApplication.processingRegistry().providerById('agroplan'))
            plugin.initGui()
            self.assertIsNotNone(QgsApplication.processingRegistry().providerById('agroplan'))
        finally:
            plugin.unload()
            interface.window.deleteLater()

    def test_neutral_export_preserves_external_data(self):
        from qgis.core import QgsFeature, QgsGeometry, QgsVectorLayer
        from osgeo import ogr
        from agroplan.algorithms.export import ExportLayerAlgorithm
        import processing
        layer = QgsVectorLayer('LineString?crs=EPSG:31983&field=row_id:integer', 'Linhas externas', 'memory')
        feature = QgsFeature(layer.fields())
        feature.setAttributes([9])
        feature.setGeometry(QgsGeometry.fromWkt('LINESTRING(400000 7500000,400000 7500100)'))
        layer.dataProvider().addFeatures([feature])
        with tempfile.TemporaryDirectory() as directory:
            result = processing.run(ExportLayerAlgorithm().create(),
                                    {'INPUT': layer, 'OUTPUT': str(Path(directory) / 'external.gpkg'),
                                     'MANUFACTURER': 2, 'ROW_FIELD': 'row_id',
                                     'MANIFEST': str(Path(directory) / 'manifest.json')})
            # Read independently through OGR without retaining QGIS's provider-pool handle.
            dataset = ogr.Open(result['OUTPUT'])
            self.assertIsNotNone(dataset)
            output = dataset.GetLayer(0)
            self.assertEqual(output.GetFeatureCount(), 1)
            saved = output.GetNextFeature()
            self.assertEqual(saved.GetField('row_id'), 9)
            self.assertAlmostEqual(saved.GetGeometryRef().Length(), 100)
            self.assertEqual(layer.featureCount(), 1)
            report = json.loads(Path(result['MANIFEST']).read_text(encoding='utf-8'))
            self.assertEqual(report['manufacturer'], 'John Deere')
            self.assertEqual(report['source_row_field'], 'row_id')
            self.assertFalse(report['native_machine_command'])
            self.assertEqual(report['feature_count'], 1)
            saved = output = dataset = None

    def test_export_refuses_to_overwrite_source_with_manifest(self):
        from qgis.core import QgsProcessingException, QgsVectorLayer
        from agroplan.algorithms.export import ExportLayerAlgorithm
        import processing
        with tempfile.TemporaryDirectory() as directory:
            source_path = Path(directory) / 'original.json'
            original = '{"type":"FeatureCollection","features":[{"type":"Feature",' \
                       '"properties":{"row_id":1},"geometry":{"type":"LineString",' \
                       '"coordinates":[[0,0],[1,1]]}}]}'
            source_path.write_text(original, encoding='utf-8')
            layer = QgsVectorLayer(str(source_path), 'Origem', 'ogr')
            self.assertTrue(layer.isValid())
            try:
                with self.assertRaises(QgsProcessingException):
                    processing.run(ExportLayerAlgorithm().create(), {
                        'INPUT': layer, 'OUTPUT': 'memory:', 'MANIFEST': str(source_path)})
                self.assertEqual(source_path.read_text(encoding='utf-8'), original)
            finally:
                layer.setDataSource('', '', 'ogr')

    def test_export_refuses_same_vector_and_manifest_destination(self):
        from qgis.core import QgsProcessingException, QgsVectorLayer
        from agroplan.algorithms.export import ExportLayerAlgorithm
        import processing
        layer = QgsVectorLayer('LineString?crs=EPSG:31983', 'Externa', 'memory')
        with tempfile.TemporaryDirectory() as directory:
            output = str(Path(directory) / 'export.json')
            with self.assertRaises(QgsProcessingException):
                processing.run(ExportLayerAlgorithm().create(), {
                    'INPUT': layer, 'OUTPUT': output, 'MANIFEST': output})
            self.assertFalse(Path(output).exists())

    def test_shapefile_identifier_must_survive_dbf_name_limits(self):
        from qgis.core import QgsProcessingException, QgsVectorLayer
        from agroplan.algorithms.export import ExportLayerAlgorithm
        import processing
        layer = QgsVectorLayer('LineString?crs=EPSG:31983&field=row_identifier_long:integer',
                               'Externa', 'memory')
        with tempfile.TemporaryDirectory() as directory:
            output = str(Path(directory) / 'export.shp')
            with self.assertRaises(QgsProcessingException):
                processing.run(ExportLayerAlgorithm().create(), {
                    'INPUT': layer, 'OUTPUT': output, 'ROW_FIELD': 'row_identifier_long',
                    'MANIFEST': str(Path(directory) / 'manifest.json')})
            self.assertFalse(Path(output).exists())
