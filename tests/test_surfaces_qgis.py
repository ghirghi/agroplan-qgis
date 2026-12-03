import unittest
from tests.qgis_support import HAVE_QGIS
from tests.test_terrain_qgis import RasterTestCase

if HAVE_QGIS:
    from qgis.core import QgsFeature, QgsGeometry, QgsProcessingException, QgsRasterLayer, QgsVectorLayer


@unittest.skipUnless(HAVE_QGIS, 'Requer PyQGIS real')
class SurfaceTests(RasterTestCase):
    def height_points(self):
        layer = QgsVectorLayer('Point?crs=EPSG:32623&field=z:double', 'Apoio externo', 'memory')
        features = []
        for x, y, z in ((500000, 950, 10), (500050, 950, 15), (500000, 1000, 20), (500050, 1000, 25)):
            feature = QgsFeature(layer.fields())
            feature.setGeometry(QgsGeometry.fromWkt('POINT({} {})'.format(x, y)))
            feature['z'] = z
            features.append(feature)
        layer.dataProvider().addFeatures(features)
        layer.updateExtents()
        return layer

    def output_raster(self, value):
        layer = QgsRasterLayer(value, 'Saída')
        self.assertTrue(layer.isValid())
        self.addCleanup(layer.setDataSource, '', '', 'gdal')
        return layer

    def test_tin_from_external_points_reproduces_plane_without_polygon(self):
        from agroplan.algorithms.surfaces import GenerateDtmAlgorithm
        from qgis.core import QgsPointXY
        points = self.height_points()
        result = self.run_algorithm(GenerateDtmAlgorithm, {
            'INPUT': points, 'Z_FIELD': 'z', 'RESOLUTION': 10, 'METHOD': 0,
            'OUTPUT': 'TEMPORARY_OUTPUT',
        })
        raster = self.output_raster(result['OUTPUT'])
        value, valid = raster.dataProvider().sample(QgsPointXY(500025, 975), 1)
        self.assertTrue(valid)
        self.assertAlmostEqual(value, 17.5, places=3)
        self.assertEqual(points.featureCount(), 4)

    def test_mask_keeps_external_support_and_excludes_hole(self):
        from agroplan.algorithms.surfaces import GenerateDtmAlgorithm
        from qgis.core import QgsPointXY
        mask = self.vector('Polygon', 'POLYGON((500010 960,500040 960,500040 990,500010 990,500010 960),'
                           '(500020 970,500020 980,500030 980,500030 970,500020 970))')
        result = self.run_algorithm(GenerateDtmAlgorithm, {
            'INPUT': self.height_points(), 'Z_FIELD': 'z', 'RESOLUTION': 5, 'MASK': mask,
            'METHOD': 0, 'OUTPUT': 'TEMPORARY_OUTPUT',
        })
        raster = self.output_raster(result['OUTPUT'])
        self.assertTrue(raster.dataProvider().sample(QgsPointXY(500012.5, 962.5), 1)[1])
        self.assertFalse(raster.dataProvider().sample(QgsPointXY(500025, 975), 1)[1])

    def test_generation_rejects_excessive_pixel_count(self):
        from agroplan.algorithms.surfaces import GenerateDtmAlgorithm
        with self.assertRaises(QgsProcessingException):
            self.run_algorithm(GenerateDtmAlgorithm, {'INPUT': self.height_points(), 'Z_FIELD': 'z',
                                                     'RESOLUTION': .00001, 'OUTPUT': 'TEMPORARY_OUTPUT'})

    def test_sample_grid_is_independent_and_returns_known_heights(self):
        from agroplan.algorithms.surfaces import SampleElevationAlgorithm
        result = self.run_algorithm(SampleElevationAlgorithm, {
            'DEM': self.raster([[0, 2, 4, 6, 8] for _ in range(5)]),
            'GRID_SPACING': 10, 'OUTPUT': 'memory:',
        })
        rows = list(result['OUTPUT'].getFeatures())
        self.assertEqual(len(rows), 25)
        self.assertEqual(sorted({row['elev_m'] for row in rows}), [0, 2, 4, 6, 8])

    def test_accuracy_uses_control_height_and_reports_independent_errors(self):
        from agroplan.algorithms.surfaces import TerrainAccuracyAlgorithm
        controls = QgsVectorLayer('Point?crs=EPSG:32623&field=control_z:double', 'Controles', 'memory')
        for x, control in ((500015, 1), (500035, 5)):
            feature = QgsFeature(controls.fields())
            feature.setGeometry(QgsGeometry.fromWkt('POINT({} 985)'.format(x)))
            feature['control_z'] = control
            controls.dataProvider().addFeatures([feature])
        result = self.run_algorithm(TerrainAccuracyAlgorithm, {
            'DEM': self.raster([[0, 2, 4, 6, 8] for _ in range(5)]), 'POINTS': controls,
            'Z_FIELD': 'control_z', 'OUTPUT': 'memory:', 'SUMMARY': 'memory:',
        })
        row = next(result['SUMMARY'].getFeatures())
        self.assertEqual(row['n_valid'], 2)
        self.assertAlmostEqual(row['bias_m'], 1)
        self.assertAlmostEqual(row['mae_m'], 1)
        self.assertAlmostEqual(row['rmse_m'], 1)

    def test_prepare_hydrology_returns_copy_and_depression_depth(self):
        from agroplan.algorithms.surfaces import PrepareHydrologyAlgorithm
        from qgis.core import QgsPointXY
        dem = self.raster([[10, 9, 8, 7, 6], [11, 10, 9, 8, 7], [12, 11, 2, 9, 8],
                           [13, 12, 11, 10, 9], [14, 13, 12, 11, 10]])
        result = self.run_algorithm(PrepareHydrologyAlgorithm, {
            'DEM': dem, 'CONDITIONED': 'TEMPORARY_OUTPUT', 'DEPRESSIONS': 'TEMPORARY_OUTPUT',
        })
        depths = self.output_raster(result['DEPRESSIONS'])
        self.assertGreater(depths.dataProvider().sample(QgsPointXY(500025, 975), 1)[0], 0)
        self.assertEqual(dem.dataProvider().sample(QgsPointXY(500025, 975), 1)[0], 2)
