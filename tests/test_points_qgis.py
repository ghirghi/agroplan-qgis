import tempfile
import unittest
from pathlib import Path

from tests.qgis_support import HAVE_QGIS, ensure_qgis
from tests.test_geometry_qgis import memory_layer, run_algorithm

if HAVE_QGIS:
    from qgis.core import (
        Qgis, QgsFeature, QgsGeometry, QgsPoint, QgsProcessingContext, QgsProcessingException,
        QgsProcessingFeatureSourceDefinition, QgsProcessingFeedback, QgsVectorLayer,
    )


def point_layer(*rows, has_z=True, crs='EPSG:3857'):
    geometry_type = 'PointZ' if has_z else 'Point'
    layer = QgsVectorLayer(f'{geometry_type}?crs={crs}&field=tag:string&field=cota:double&field=keep:int',
                           'pontos', 'memory')
    features = []
    for geometry, tag, cota, keep in rows:
        feature = QgsFeature(layer.fields())
        if geometry:
            feature.setGeometry(QgsGeometry.fromWkt(geometry))
        feature.setAttributes([tag, cota, keep])
        features.append(feature)
    if not layer.dataProvider().addFeatures(features)[0]:
        raise RuntimeError('Falha ao criar pontos de teste.')
    return layer


@unittest.skipUnless(HAVE_QGIS, 'Runtime QGIS indisponível')
class PointAlgorithmTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = ensure_qgis()

    def test_xyz_reads_named_columns_with_decimal_comma(self):
        from agroplan.algorithms.points import ImportXyzAlgorithm

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'pontos.csv'
            path.write_text('cota;leste;norte\n-1,125;40,25;12,5\n', encoding='utf-8-sig')
            layer = run_algorithm(ImportXyzAlgorithm(), {
                'INPUT': str(path), 'CRS': 'EPSG:31982', 'DELIMITER': 1, 'DECIMAL': 1,
                'X_COLUMN': 'leste', 'Y_COLUMN': 'norte', 'Z_COLUMN': 'cota',
            }, 'OUTPUT')['OUTPUT']

        feature = next(layer.getFeatures())
        self.assertEqual(feature.attributes()[:3], [40.25, 12.5, -1.125])
        self.assertEqual(feature.geometry().constGet().z(), -1.125)
        self.assertEqual(layer.crs().authid(), 'EPSG:31982')

    def test_xyz_headerless_reports_nonfinite_line_and_protects_file(self):
        from agroplan.algorithms.points import ImportXyzAlgorithm

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'levantamento.xyz'
            content = '0 0 12\n10 11 inf\n'
            path.write_text(content, encoding='utf-8')
            parameters = {'INPUT': str(path), 'CRS': 'EPSG:31982', 'DELIMITER': 3, 'HEADER': False}
            context = QgsProcessingContext()
            with self.assertRaisesRegex(QgsProcessingException, r'linha 2.*Z'):
                run_algorithm(ImportXyzAlgorithm(), parameters, 'OUTPUT', context=context)
            self.assertEqual(context.temporaryLayerStore().count(), 0)
            algorithm = ImportXyzAlgorithm()
            algorithm.initAlgorithm()
            with self.assertRaisesRegex(QgsProcessingException, 'coincide'):
                algorithm.processAlgorithm({**parameters, 'OUTPUT': str(path)},
                                           context, QgsProcessingFeedback())
            self.assertEqual(path.read_text(encoding='utf-8'), content)

    def test_validation_reports_every_duplicate_and_empty_geometry(self):
        from agroplan.algorithms.points import ValidatePointsAlgorithm

        source = point_layer(('POINT Z(0 0 12)', 'first', 12, 0),
                             ('POINT Z(0 0 19)', 'second', 19, 0),
                             (None, 'without geometry', None, 0),
                             ('POINT Z(10 0 16)', 'ok', 16, 0))
        context = QgsProcessingContext()
        context.setInvalidGeometryCheck(Qgis.InvalidGeometryCheck.GeometrySkipInvalid)
        outputs = run_algorithm(ValidatePointsAlgorithm(), {'INPUT': source}, 'OUTPUT', 'ISSUES',
                                context=context)

        rows = {feature['tag']: feature for feature in outputs['OUTPUT'].getFeatures()}
        self.assertEqual(set(rows), {'first', 'second', 'without geometry', 'ok'})
        self.assertEqual({tag: feature['src_fid'] for tag, feature in rows.items()},
                         {feature['tag']: feature.id() for feature in source.getFeatures()})
        self.assertTrue(rows['first']['qc_dup'])
        self.assertTrue(rows['second']['qc_dup'])
        self.assertEqual(rows['second'].geometry().constGet().z(), 19)
        self.assertTrue(rows['without geometry']['qc_xy'])
        self.assertTrue(rows['without geometry']['qc_z'])
        self.assertTrue(rows['ok']['qc_ok'])
        self.assertCountEqual([f['codigo'] for f in outputs['ISSUES'].getFeatures()],
                              ['XY_DUPLICADO', 'XY_DUPLICADO', 'XY_INVALIDO', 'Z_INVALIDO'])
        self.assertEqual(source.featureCount(), 4)
        self.assertNotIn('qc_ok', source.fields().names())

    def test_grid_reduction_keeps_critical_points_and_original_elevation(self):
        from agroplan.algorithms.points import ReducePointsAlgorithm

        source = point_layer(('POINT Z(1 1 8.125)', 'low', 800, 0),
                             ('POINT Z(2 2 15.25)', 'critical', 900, 1),
                             ('POINT Z(3 3 22.5)', 'high', 0, 0),
                             ('POINT Z(4 4 18.5)', 'middle', 500, 0),
                             ('POINT Z(12 4 11.5)', 'other', 600, 0))
        layer = run_algorithm(ReducePointsAlgorithm(), {
            'INPUT': source, 'METHOD': 0, 'DISTANCE': 10, 'KEEP_FIELD': 'keep', 'GRID_EXTREMES': True,
        }, 'OUTPUT')['OUTPUT']

        self.assertEqual({f['tag']: (f.geometry().constGet().z(), f['cota']) for f in layer.getFeatures()},
                         {'low': (8.125, 800), 'critical': (15.25, 900), 'high': (22.5, 0),
                          'other': (11.5, 600)})
        self.assertEqual(source.featureCount(), 5)

    def test_validation_checks_nonfinite_xy_and_z_independently(self):
        from agroplan.algorithms.points import ValidatePointsAlgorithm

        source = point_layer()
        for tag, point in [('xy', QgsPoint(float('nan'), float('nan'), 4)),
                           ('z', QgsPoint(1, 1, float('inf')))]:
            feature = QgsFeature(source.fields())
            feature.setGeometry(QgsGeometry(point))
            feature.setAttributes([tag, None, 0])
            self.assertTrue(source.dataProvider().addFeatures([feature])[0])
        outputs = run_algorithm(ValidatePointsAlgorithm(), {'INPUT': source}, 'OUTPUT', 'ISSUES')

        rows = {f['tag']: (f['qc_xy'], f['qc_z']) for f in outputs['OUTPUT'].getFeatures()}
        self.assertEqual(rows, {'xy': (True, False), 'z': (False, True)})
        self.assertCountEqual([f['codigo'] for f in outputs['ISSUES'].getFeatures()],
                              ['XY_INVALIDO', 'Z_INVALIDO'])

    def test_reduction_uses_only_selected_features_for_the_quota(self):
        from agroplan.algorithms.points import ReducePointsAlgorithm

        source = point_layer(('POINT Z(0 0 8)', 'exclude', 8, 1),
                             ('POINT Z(1 0 15)', 'critical', 15, 1),
                             ('POINT Z(2 0 22)', 'else', 22, 0))
        source.selectByIds([f.id() for f in source.getFeatures() if f['tag'] != 'exclude'])
        context = QgsProcessingContext()
        context.temporaryLayerStore().addMapLayer(source)
        selection = QgsProcessingFeatureSourceDefinition(source.id(), selectedFeaturesOnly=True)
        layer = run_algorithm(ReducePointsAlgorithm(), {
            'INPUT': selection, 'METHOD': 3, 'COUNT': 1, 'KEEP_FIELD': 'keep',
        }, 'OUTPUT', context=context)['OUTPUT']
        self.assertEqual([f['tag'] for f in layer.getFeatures()], ['critical'])

    def test_reduction_percent_keeps_an_integral_quota(self):
        from agroplan.algorithms.points import ReducePointsAlgorithm

        source = point_layer(*[(f'POINT Z({index} 0 {index})', str(index), index, 0) for index in range(25)])
        layer = run_algorithm(ReducePointsAlgorithm(), {'INPUT': source, 'METHOD': 2, 'PERCENT': 28},
                              'OUTPUT')['OUTPUT']
        self.assertEqual(layer.featureCount(), 7)

    def test_outlier_uses_numeric_field_and_preserves_unassessed_points(self):
        from agroplan.algorithms.points import PointOutliersAlgorithm

        source = point_layer(('POINT(0 0)', 'spike', 40, 0), ('POINT(1 0)', 'one', 10, 0),
                             ('POINT(0 1)', 'two', 10, 0), ('POINT(-1 0)', 'three', 10, 0),
                             ('POINT(100 100)', 'isolated', 0, 0), has_z=False)
        layer = run_algorithm(PointOutliersAlgorithm(), {
            'INPUT': source, 'Z_FIELD': 'cota', 'RADIUS': 5, 'NEIGHBORS': 4,
            'MIN_NEIGHBORS': 3, 'THRESHOLD': 5,
        }, 'OUTPUT')['OUTPUT']
        rows = {f['tag']: f for f in layer.getFeatures()}
        self.assertEqual(len(rows), 5)
        self.assertEqual((rows['spike']['z_med'], rows['spike']['z_resid']), (10, 30))
        self.assertEqual(rows['spike']['z_status'], 'DISCREPANTE')
        self.assertEqual(rows['one']['z_status'], 'OK')
        self.assertEqual(rows['isolated']['z_status'], 'SEM_VIZINHOS')

    def test_density_includes_empty_grid_cells(self):
        from agroplan.algorithms.points import PointDensityAlgorithm

        source = point_layer(('POINT Z(1 1 8)', 'one', 8, 0),
                             ('POINT Z(21 1 15)', 'two', 15, 0),
                             ('POINT Z(22 1 22)', 'three', 22, 0))
        layer = run_algorithm(PointDensityAlgorithm(), {'INPUT': source, 'CELL_SIZE': 10}, 'OUTPUT')['OUTPUT']
        self.assertEqual(sorted((f.geometry().boundingBox().xMinimum(), f['n_pontos'], f['pts_m2'])
                                for f in layer.getFeatures()), [(0, 1, 0.01), (10, 0, 0), (20, 2, 0.02)])

    def test_density_mask_clips_cells_and_respects_its_hole(self):
        from agroplan.algorithms.points import PointDensityAlgorithm

        source = point_layer(('POINT Z(1 1 8)', 'inside', 8, 0),
                             ('POINT Z(4 4 15)', 'hole', 15, 0),
                             ('POINT Z(9 9 22)', 'outside', 22, 0))
        mask = memory_layer('Polygon', 'POLYGON((0 0,8 0,8 8,0 8,0 0),(2 2,6 2,6 6,2 6,2 2))')
        layer = run_algorithm(PointDensityAlgorithm(), {'INPUT': source, 'MASK': mask, 'CELL_SIZE': 10},
                              'OUTPUT')['OUTPUT']
        row = next(layer.getFeatures())
        self.assertEqual(layer.featureCount(), 1)
        self.assertEqual((row['n_pontos'], row.geometry().area()), (1, 48))
        self.assertAlmostEqual(row['pts_m2'], 1 / 48)

    def test_density_extent_can_describe_an_entirely_uncovered_grid(self):
        from agroplan.algorithms.points import PointDensityAlgorithm

        source = point_layer(('POINT Z(0 0 8)', 'outside', 8, 0))
        layer = run_algorithm(PointDensityAlgorithm(), {'INPUT': source, 'CELL_SIZE': 10,
                                                        'EXTENT': '11,29,1,9 [EPSG:3857]'},
                              'OUTPUT')['OUTPUT']
        self.assertEqual(sorted((f.geometry().boundingBox().xMinimum(), f['n_pontos'])
                                for f in layer.getFeatures()), [(10, 0), (20, 0)])

    def test_density_rejects_nonmetric_crs_and_cancellation(self):
        from agroplan.algorithms.points import PointDensityAlgorithm

        source = point_layer(('POINT Z(1 1 8)', 'one', 8, 0), crs='EPSG:4326')
        with self.assertRaisesRegex(QgsProcessingException, 'metros'):
            run_algorithm(PointDensityAlgorithm(), {'INPUT': source}, 'OUTPUT')
        feedback = QgsProcessingFeedback()
        feedback.cancel()
        with self.assertRaisesRegex(QgsProcessingException, 'cancelada'):
            run_algorithm(PointDensityAlgorithm(), {'INPUT': source}, 'OUTPUT', feedback=feedback)
