import unittest
from pathlib import Path
from tests.qgis_support import HAVE_QGIS
from tests.test_terrain_qgis import RasterTestCase

if HAVE_QGIS:
    from osgeo import gdal
    from qgis.core import (QgsCoordinateReferenceSystem, QgsFeature, QgsGeometry, QgsProcessingException,
                           QgsProcessingFeedback, QgsRasterLayer, QgsRasterRange, QgsRectangle, QgsVectorLayer)


@unittest.skipUnless(HAVE_QGIS, 'Requer PyQGIS real')
class TopographyRegressionTests(RasterTestCase):
    def points(self):
        from tests.test_surfaces_qgis import SurfaceTests
        return SurfaceTests.height_points(self)

    def test_requested_resolution_and_origin_survive_nonmultiple_extent_and_mask(self):
        from agroplan.algorithms.surfaces import GenerateDtmAlgorithm
        extent = QgsRectangle(500003, 951, 500050, 992)
        mask = self.vector('Polygon', 'POLYGON((500003 951,500050 951,500050 992,500003 992,500003 951))')
        for method, cut in ((0, None), (2, None), (0, mask)):
            with self.subTest(method=method, mask=cut is not None):
                output = str(Path(self.temp.name) / 'resolution_{}_{}.tif'.format(method, cut is not None))
                self.run_algorithm(GenerateDtmAlgorithm, {'INPUT': self.points(), 'Z_FIELD': 'z',
                    'RESOLUTION': 10, 'EXTENT': extent, 'METHOD': method, 'MASK': cut, 'OUTPUT': output})
                raster = gdal.Open(output)
                self.assertEqual(raster.GetGeoTransform(), (500003, 10, 0, 992, 0, -10))
                raster = None

    def test_breaklines_without_crs_are_rejected(self):
        from agroplan.algorithms.surfaces import GenerateDtmAlgorithm
        line = self.vector('LineStringZ', 'LINESTRING Z(500000 950 20,500050 1000 20)')
        line.setCrs(QgsCoordinateReferenceSystem())
        with self.assertRaises(QgsProcessingException):
            self.run_algorithm(GenerateDtmAlgorithm, {'INPUT': self.points(), 'Z_FIELD': 'z',
                'BREAKLINES': line, 'RESOLUTION': 10, 'OUTPUT': 'TEMPORARY_OUTPUT'})

    def test_multipoint_source_fid_does_not_become_duplicate_geopackage_key(self):
        from agroplan.algorithms.surfaces import SampleElevationAlgorithm, TerrainAccuracyAlgorithm
        source = QgsVectorLayer('MultiPoint?crs=EPSG:32623&field=fid:integer&field=height:double', 'Controles', 'memory')
        feature = QgsFeature(source.fields())
        feature.setGeometry(QgsGeometry.fromWkt('MULTIPOINT((500015 985),(500035 985))'))
        feature.setAttributes([7, 1])
        source.dataProvider().addFeatures([feature])
        dem = self.raster([[0, 2, 4, 6, 8] for _ in range(5)])
        for algorithm, name in ((SampleElevationAlgorithm, 'sample'), (TerrainAccuracyAlgorithm, 'accuracy')):
            output = Path(self.temp.name) / (name + '.gpkg')
            options = {'DEM': dem, 'POINTS': source, 'Z_FIELD': 'height', 'OUTPUT': str(output), 'SUMMARY': 'memory:'}
            self.run_algorithm(algorithm, options)
            from osgeo import ogr
            dataset = ogr.Open(str(output))
            layer = dataset.GetLayer(0)
            self.assertEqual(layer.GetFeatureCount(), 2)
            self.assertEqual([item.GetField('src_fid') for item in layer], [7, 7])
            layer = dataset = None

    def test_canceled_dtm_never_publishes_partial_data(self):
        from agroplan.algorithms.surfaces import GenerateDtmAlgorithm
        for existing in (False, True):
            output = Path(self.temp.name) / ('cancel_{}.tif'.format(existing))
            if existing:
                output.write_bytes(b'previous-safe-content')
            self.feedback = QgsProcessingFeedback()
            self.feedback.progressChanged.connect(lambda progress: self.feedback.cancel() if progress >= 10 else None)
            with self.assertRaises(QgsProcessingException):
                self.run_algorithm(GenerateDtmAlgorithm, {'INPUT': self.points(), 'Z_FIELD': 'z',
                    'METHOD': 2, 'RESOLUTION': .25, 'OUTPUT': str(output)})
            self.assertEqual(output.read_bytes() if output.exists() else None,
                             b'previous-safe-content' if existing else None)

    def test_vrt_dependencies_cannot_be_overwritten(self):
        from agroplan.algorithms.surfaces import PrepareHydrologyAlgorithm
        dem = self.raster([[1, 2], [3, 4]])
        path = Path(self.temp.name) / 'source.vrt'
        vrt = gdal.BuildVRT(str(path), [dem.source()])
        vrt = None
        layer = QgsRasterLayer(str(path), 'VRT')
        self.addCleanup(layer.setDataSource, '', '', 'gdal')
        original = Path(dem.source()).read_bytes()
        with self.assertRaises(QgsProcessingException):
            self.run_algorithm(PrepareHydrologyAlgorithm, {'DEM': layer, 'CONDITIONED': dem.source(),
                                                         'DEPRESSIONS': 'TEMPORARY_OUTPUT'})
        self.assertEqual(Path(dem.source()).read_bytes(), original)

    def test_layer_only_nodata_is_not_silently_reintroduced(self):
        from agroplan.algorithms.raster_tools import BuildOverviewsAlgorithm
        dem = self.raster([[10, 20], [30, 40]])
        dem.dataProvider().setUserNoDataValue(1, [QgsRasterRange(10, 10)])
        with self.assertRaises(QgsProcessingException):
            self.run_algorithm(BuildOverviewsAlgorithm, {'DEM': dem, 'LEVELS': 1, 'OUTPUT': 'TEMPORARY_OUTPUT'})
