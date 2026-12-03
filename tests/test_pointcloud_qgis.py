import struct
import unittest
from pathlib import Path
from tests.qgis_support import HAVE_QGIS
from tests.test_terrain_qgis import RasterTestCase

if HAVE_QGIS:
    from qgis.core import QgsPointCloudLayer, QgsRasterLayer, QgsPointXY


def write_las(path):
    """Small standards-based LAS 1.2 fixture: 9 ground points and one canopy point."""
    points = [(x, y, .1 * x + .2 * y, 2) for x in (0, 10, 20) for y in (0, 10, 20)]
    points.append((10, 10, 50, 5))
    keys = (1, 1, 0, 3, 1024, 0, 1, 1, 3072, 0, 1, 32623, 3076, 0, 1, 9001)
    key_data = struct.pack('<' + 'H' * len(keys), *keys)
    vlr = struct.pack('<H16sHH32s', 0, b'LASF_Projection', 34735, len(key_data), b'GeoTIFF keys') + key_data
    header = bytearray(227)
    header[0:4] = b'LASF'
    struct.pack_into('<BB', header, 24, 1, 2)
    header[26:58] = b'AgroPlan fixture'.ljust(32, b'\0')
    header[58:90] = b'AgroPlan tests'.ljust(32, b'\0')
    struct.pack_into('<HHHII', header, 90, 1, 2026, 227, 227 + len(vlr), 1)
    struct.pack_into('<BHI', header, 104, 0, 20, len(points))
    struct.pack_into('<5I', header, 111, len(points), 0, 0, 0, 0)
    struct.pack_into('<3d', header, 131, .01, .01, .01)
    struct.pack_into('<3d', header, 155, 500000, 950, 0)
    struct.pack_into('<6d', header, 179, 500020, 500000, 970, 950, 50, 0)
    records = b''.join(struct.pack('<iiiHBBbBH', round(x * 100), round(y * 100), round(z * 100),
                                   0, 9, classification, 0, 0, 0)
                       for x, y, z, classification in points)
    Path(path).write_bytes(header + vlr + records)


@unittest.skipUnless(HAVE_QGIS, 'Requer PyQGIS/PDAL reais')
class PointCloudTests(RasterTestCase):
    def setUp(self):
        super().setUp()
        from qgis.core import QgsApplication
        registry = QgsApplication.processingRegistry()
        if any(registry.algorithmById(name) is None for name in ('pdal:filter', 'pdal:exportrastertin')):
            self.skipTest('Requer o provedor PDAL opcional')

    def cloud(self):
        path = Path(self.temp.name) / 'survey.las'
        write_las(path)
        options = QgsPointCloudLayer.LayerOptions()
        options.skipIndexGeneration = True
        layer = QgsPointCloudLayer(str(path), 'LAS externo', 'pdal', options)
        self.assertTrue(layer.isValid(), layer.error().message())
        self.assertEqual(layer.crs().authid(), 'EPSG:32623')
        return layer

    def test_extracts_existing_ground_class_without_new_classification(self):
        from agroplan.algorithms.pointcloud import ExtractGroundPointsAlgorithm
        cloud = self.cloud()
        try:
            result = self.run_algorithm(ExtractGroundPointsAlgorithm, {
                'INPUT': cloud, 'CLASSIFICATION': 2, 'OUTPUT': str(Path(self.temp.name) / 'ground.las'),
            })
        except Exception:
            print(self.feedback.textLog())
            raise
        options = QgsPointCloudLayer.LayerOptions()
        options.skipIndexGeneration = True
        output = QgsPointCloudLayer(result['OUTPUT'], 'Solo', 'pdal', options)
        self.assertTrue(output.isValid())
        self.assertEqual(output.pointCount(), 9)
        self.assertEqual(cloud.pointCount(), 10)

    def test_cloud_dtm_uses_ground_and_reproduces_plane(self):
        from agroplan.algorithms.pointcloud import DtmFromCloudAlgorithm
        result = self.run_algorithm(DtmFromCloudAlgorithm, {
            'INPUT': self.cloud(), 'CLASSIFICATION': 2, 'RESOLUTION': 5,
            'OUTPUT': 'TEMPORARY_OUTPUT',
        })
        raster = QgsRasterLayer(result['OUTPUT'], 'MDT')
        self.addCleanup(raster.setDataSource, '', '', 'gdal')
        self.assertTrue(raster.isValid())
        x = raster.extent().xMinimum() + 1.5 * raster.rasterUnitsPerPixelX()
        y = raster.extent().yMaximum() - 1.5 * raster.rasterUnitsPerPixelY()
        value, valid = raster.dataProvider().sample(QgsPointXY(x, y), 1)
        self.assertTrue(valid)
        self.assertAlmostEqual(value, .1 * (x - 500000) + .2 * (y - 950), places=3)

    def test_cloud_mask_is_intersected_with_existing_coverage(self):
        from agroplan.algorithms.pointcloud import DtmFromCloudAlgorithm
        mask = self.vector('Polygon', 'POLYGON((499990 940,500030 940,500030 980,499990 980,499990 940))')
        result = self.run_algorithm(DtmFromCloudAlgorithm, {
            'INPUT': self.cloud(), 'CLASSIFICATION': 2, 'RESOLUTION': 5, 'MASK': mask,
            'OUTPUT': 'TEMPORARY_OUTPUT',
        })
        raster = QgsRasterLayer(result['OUTPUT'], 'MDT limitado')
        self.addCleanup(raster.setDataSource, '', '', 'gdal')
        self.assertLessEqual(raster.width(), 4)
        self.assertLessEqual(raster.height(), 4)
