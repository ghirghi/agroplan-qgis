import json
import struct
from pathlib import Path
import posixpath
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile

from tests.qgis_support import HAVE_QGIS, ensure_qgis


@unittest.skipUnless(HAVE_QGIS, 'Requer runtime PyQGIS real')
class MachineExportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = ensure_qgis()

    def layer(self, kind, wkts, crs='EPSG:4326'):
        from qgis.core import QgsVectorLayer, QgsFeature, QgsGeometry
        layer = QgsVectorLayer(kind + '?crs=' + crs + '&field=label:string', 'Entrada externa', 'memory')
        for i, wkt in enumerate(wkts):
            f = QgsFeature(layer.fields())
            f.setAttributes(['Feição ' + str(i + 1)])
            f.setGeometry(QgsGeometry.fromWkt(wkt))
            self.assertTrue(layer.dataProvider().addFeatures([f])[0])
        return layer

    def inputs(self):
        return {
            'BOUNDARIES': self.layer('Polygon', [
                'POLYGON((-47 -22,-46.99 -22,-46.99 -21.99,-47 -21.99,-47 -22),'
                '(-46.998 -21.998,-46.998 -21.997,-46.997 -21.997,-46.997 -21.998,-46.998 -21.998))']),
            'TRACKS': self.layer('LineString', [
                'LINESTRING(-46.999 -21.999,-46.991 -21.991)',
                'LINESTRING(-46.999 -21.995,-46.996 -21.993,-46.991 -21.992)']),
            'AREA_OBSTACLES': self.layer('Polygon', [
                'POLYGON((-46.995 -21.996,-46.994 -21.996,-46.994 -21.995,-46.995 -21.995,-46.995 -21.996))']),
            'POINT_OBSTACLES': self.layer('Point', ['POINT(-46.993 -21.994)']),
            'CUSTOMER': 'Cliente', 'FARM': 'Fazenda', 'FIELD': 'Talhão',
            'TRACK_NAME_FIELD': 'label',
        }

    def run_export(self, kind, output, extra=None, feedback=None):
        from agroplan.algorithms.machine_export import (
            ExportIsoxmlAlgorithm, ExportGen4Algorithm, ExportAggpsAlgorithm, ExportCn1Algorithm)
        import processing
        cls = {'isoxml': ExportIsoxmlAlgorithm, 'gen4': ExportGen4Algorithm,
               'aggps': ExportAggpsAlgorithm, 'cn1': ExportCn1Algorithm}[kind]
        params = self.inputs()
        params.update(extra or {})
        params['OUTPUT'] = str(output)
        return processing.run(cls(), params, feedback=feedback)

    def test_every_format_writes_readable_native_structure_without_changing_project(self):
        from qgis.core import QgsProject
        original_ids = set(QgsProject.instance().mapLayers())
        with tempfile.TemporaryDirectory() as directory:
            for kind, version in [('isoxml', 0), ('isoxml', 1), ('gen4', 0), ('aggps', 0), ('cn1', 0)]:
                with self.subTest(kind=kind, version=version):
                    out = Path(directory) / (kind + str(version) + '.zip')
                    self.run_export(kind, out, {'VERSION': version})
                    with zipfile.ZipFile(out) as package:
                        self.assertIsNone(package.testzip())
                        manifest = json.loads(package.read('agroplan-manifest.json'))
                        self.assertFalse(manifest['native_row_control'])
                        self.assertEqual(manifest['feature_counts']['TRACKS'], 2)
                        self.assertEqual(manifest['feature_counts']['BOUNDARIES'], 1)
                        names = package.namelist()
                        if kind == 'isoxml':
                            root = ET.fromstring(package.read('TASKDATA/TASKDATA.XML'))
                            self.assertEqual(root.get('VersionMajor'), '3' if version == 0 else '4')
                            tracks = root.findall('./PFD/LSG') if version == 0 else list(root.iter('GPN'))
                            self.assertEqual(len(tracks), 2)
                            self.assertTrue(any(n.get('A') == '2' for n in root.iter('LSG')))
                            points = list(root.iter('PNT'))
                            self.assertTrue(all(-90 <= float(p.get('C')) <= 90 for p in points))
                            self.assertTrue(all(-180 <= float(p.get('D')) <= 180 for p in points))
                        elif kind == 'gen4':
                            root = ET.fromstring(package.read('Gen4/MasterData.xml'))
                            self.assertEqual(root.find('.//{urn:schemas-johndeere-com:Setup}Field').get('Name'), 'Talhão')
                            self.assertTrue(any(n.startswith('Gen4/SpatialFiles/Boundary') for n in names))
                            self.assertTrue(any(n.endswith('.gjson') and 'AbCurve' in n for n in names))
                            for geometry in root.iter('{urn:schemas-johndeere-com:Setup}Geometry'):
                                path = geometry.find('{urn:schemas-johndeere-com:Setup}Path').text
                                filename = geometry.find('{urn:schemas-johndeere-com:Setup}FilenameWithExtension').text
                                self.assertIn(posixpath.normpath('Gen4/' + path.replace('\\', '/') + '/' + filename), names)
                        elif kind == 'aggps':
                            self.assertTrue(any(n.endswith('/swaths.shp') for n in names))
                            package.extractall(Path(directory) / 'aggps-read')
                            from osgeo import ogr
                            shp = next((Path(directory) / 'aggps-read').rglob('swaths.shp'))
                            ds = ogr.Open(str(shp))
                            try:
                                self.assertEqual(ds.GetLayer().GetFeatureCount(), 2)
                                feature = ds.GetLayer().GetNextFeature()
                                self.assertAlmostEqual(feature.GetGeometryRef().GetEnvelope()[0], -46.999, places=6)
                                feature = None
                            finally:
                                ds = None
                        else:
                            from agroplan.vendor.lk_export import cn1_format
                            guidance = [n for n in names if n.endswith('.ags')]
                            self.assertEqual(len(guidance), 2)
                            for name in guidance:
                                raw = package.read(name)
                                self.assertEqual(raw[:4], b'CNH1')
                                self.assertEqual(raw[9], 0x24)
                                self.assertEqual(raw[10], 8)
                                self.assertEqual(len(raw), 33 + struct.unpack_from('<I', raw, 4)[0])
                                self.assertEqual(raw[8], sum(raw[9:]) & 255)
                                records = cn1_format.decode_records(raw)
                                self.assertTrue(records)
                            self.assertTrue(any(n.endswith('.wob') for n in names))
        self.assertEqual(set(QgsProject.instance().mapLayers()), original_ids)

    def test_lines_only_reproject_utm_and_respect_selected_features(self):
        from qgis.core import QgsProcessingFeatureSourceDefinition, QgsProject
        line = self.layer('LineString', ['LINESTRING(300000 7400000,300010 7400010)',
                                         'LINESTRING(300020 7400000,300030 7400010)'], 'EPSG:31983')
        line.selectByIds([next(line.getFeatures()).id()])
        QgsProject.instance().addMapLayer(line, False)
        try:
            with tempfile.TemporaryDirectory() as directory:
                out = Path(directory) / 'linhas.zip'
                self.run_export('isoxml', out, {
                    'BOUNDARIES': None, 'AREA_OBSTACLES': None, 'POINT_OBSTACLES': None,
                    'TRACKS': QgsProcessingFeatureSourceDefinition(line.id(), True), 'VERSION': 1})
                with zipfile.ZipFile(out) as package:
                    root = ET.fromstring(package.read('TASKDATA/TASKDATA.XML'))
                    self.assertEqual(len(list(root.iter('GPN'))), 1)
                    p = next(root.iter('PNT'))
                    self.assertTrue(-50 < float(p.get('D')) < -40)
                    self.assertEqual(json.loads(package.read('agroplan-manifest.json'))['feature_counts']['TRACKS'], 1)
        finally:
            QgsProject.instance().removeMapLayer(line.id())

    def test_cn1_rejects_disconnected_boundaries_and_preserves_previous_zip(self):
        from qgis.core import QgsProcessingException
        boundary = self.layer('MultiPolygon', [
            'MULTIPOLYGON(((-47 -22,-46.99 -22,-46.99 -21.99,-47 -22)), '
            '((-47.02 -22,-47.01 -22,-47.01 -21.99,-47.02 -22)))'])
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / 'previous.zip'
            out.write_bytes(b'previous')
            with self.assertRaises(QgsProcessingException):
                self.run_export('cn1', out, {'BOUNDARIES': boundary})
            self.assertEqual(out.read_bytes(), b'previous')

    def test_cancel_invalid_geometry_and_unsafe_names_do_not_replace_output(self):
        from qgis.core import QgsProcessingFeedback, QgsProcessingException
        invalid = self.layer('Polygon', ['POLYGON((-47 -22,-46.99 -21.99,-47 -21.99,-46.99 -22,-47 -22))'])
        feedback = QgsProcessingFeedback()
        feedback.cancel()
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / 'previous.zip'
            for extra, fb in [({}, feedback), ({'CUSTOMER': '../escape'}, None),
                              ({'BOUNDARIES': invalid}, None),
                              ({'BOUNDARIES': None, 'TRACKS': None, 'POINT_OBSTACLES': None, 'AREA_OBSTACLES': None}, None)]:
                out.write_bytes(b'previous')
                with self.assertRaises(QgsProcessingException):
                    self.run_export('gen4', out, extra, fb)
                self.assertEqual(out.read_bytes(), b'previous')

    def test_cancellation_after_serialization_preserves_previous_package(self):
        from qgis.core import QgsProcessingFeedback, QgsProcessingException

        class CancelAtPackaging(QgsProcessingFeedback):
            def setProgress(self, value):
                super().setProgress(value)
                if value >= 60:
                    self.cancel()

        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / 'previous.zip'
            out.write_bytes(b'previous')
            with self.assertRaises(QgsProcessingException):
                self.run_export('aggps', out, feedback=CancelAtPackaging())
            self.assertEqual(out.read_bytes(), b'previous')
            self.assertEqual(list(Path(directory).glob('.agroplan-export-*')), [])

    def test_zip_source_cannot_be_replaced_by_output(self):
        from qgis.core import QgsProcessingException, QgsVectorLayer
        geojson = {'type': 'FeatureCollection', 'features': [{
            'type': 'Feature', 'properties': {}, 'geometry': {'type': 'LineString',
                'coordinates': [[-47, -22], [-46.99, -21.99]]}}]}
        # GDAL may retain a cached VSI ZIP handle briefly on Windows.
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as directory:
            source = Path(directory) / 'source.zip'
            with zipfile.ZipFile(source, 'w') as package:
                package.writestr('source.geojson', json.dumps(geojson))
            original = source.read_bytes()
            line = QgsVectorLayer('/vsizip/' + str(source) + '/source.geojson', 'Linhas em ZIP', 'ogr')
            self.assertTrue(line.isValid())
            try:
                with self.assertRaisesRegex(QgsProcessingException, 'preservar|coincide'):
                    self.run_export('gen4', source, {'TRACKS': line, 'TRACK_NAME_FIELD': ''})
                self.assertEqual(source.read_bytes(), original)
            finally:
                line = None

    def test_multipart_tracks_are_not_dropped_in_any_format(self):
        line = self.layer('MultiLineString', [
            'MULTILINESTRING((-47 -22,-46.99 -21.99),(-47 -21.98,-46.99 -21.97))'])
        with tempfile.TemporaryDirectory() as directory:
            for kind in ('isoxml', 'gen4', 'aggps', 'cn1'):
                with self.subTest(kind=kind):
                    out = Path(directory) / (kind + '.zip')
                    self.run_export(kind, out, {'BOUNDARIES': None, 'AREA_OBSTACLES': None,
                        'POINT_OBSTACLES': None, 'TRACKS': line})
                    with zipfile.ZipFile(out) as package:
                        if kind == 'isoxml':
                            root = ET.fromstring(package.read('TASKDATA/TASKDATA.XML'))
                            self.assertEqual(len(list(root.iter('GPN'))), 2)
                        elif kind == 'gen4':
                            root = ET.fromstring(package.read('Gen4/MasterData.xml'))
                            self.assertEqual(len(list(root.iter('{urn:schemas-johndeere-com:Setup}ABLine'))), 2)
                        elif kind == 'cn1':
                            self.assertEqual(len([n for n in package.namelist() if n.endswith('.ags')]), 2)
                        else:
                            package.extractall(Path(directory) / 'aggps-parts')
                            from osgeo import ogr
                            ds = ogr.Open(str(next((Path(directory) / 'aggps-parts').rglob('swaths.shp'))))
                            try:
                                self.assertEqual(ds.GetLayer().GetFeatureCount(), 2)
                            finally:
                                ds = None

    def test_cn1_different_fields_have_distinct_persistent_identifiers(self):
        with tempfile.TemporaryDirectory() as directory:
            fields, tracks = [], []
            for name in ('Talhão A', 'Talhão B'):
                out = Path(directory) / (name + '.zip')
                self.run_export('cn1', out, {'FIELD': name})
                with zipfile.ZipFile(out) as package:
                    fls = next(n for n in package.namelist() if n.endswith('.FLS'))
                    fields.append(package.read(fls)[11:19])
                    ags = next(n for n in package.namelist() if n.endswith('.ags'))
                    tracks.append(package.read(ags)[11:19])
            self.assertNotEqual(fields[0], fields[1])
            self.assertNotEqual(tracks[0], tracks[1])

    def test_isoxml_rejects_names_beyond_32_characters(self):
        from qgis.core import QgsProcessingException
        long_line = self.layer('LineString', ['LINESTRING(-47 -22,-46.99 -21.99)'])
        feature = next(long_line.getFeatures())
        long_line.dataProvider().changeAttributeValues({feature.id(): {0: 'L' * 33}})
        with tempfile.TemporaryDirectory() as directory:
            for extra in ({'FIELD': 'F' * 33}, {'TRACKS': long_line}):
                out = Path(directory) / 'previous.zip'
                out.write_bytes(b'previous')
                with self.assertRaises(QgsProcessingException):
                    self.run_export('isoxml', out, extra)
                self.assertEqual(out.read_bytes(), b'previous')

    def test_cn1_rejects_area_obstacle_holes_instead_of_filling_them(self):
        from qgis.core import QgsProcessingException
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / 'previous.zip'
            out.write_bytes(b'previous')
            with self.assertRaises(QgsProcessingException):
                self.run_export('cn1', out, {'AREA_OBSTACLES': self.inputs()['BOUNDARIES']})
            self.assertEqual(out.read_bytes(), b'previous')

    def test_aggps_preserves_point_obstacle_names(self):
        from osgeo import ogr
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / 'points.zip'
            self.run_export('aggps', out, {'POINT_NAME_FIELD': 'label'})
            with zipfile.ZipFile(out) as package:
                package.extractall(Path(directory) / 'read')
            ds = ogr.Open(str(next((Path(directory) / 'read').rglob('PointFeature.shp'))))
            try:
                feature = ds.GetLayer().GetNextFeature()
                self.assertEqual(feature.GetField('Name'), 'Feição 1')
                feature = None
            finally:
                ds = None

    def test_isoxml_field_area_covers_union_of_all_boundary_features(self):
        with tempfile.TemporaryDirectory() as directory:
            for offset, expected_area in ((200, 20000), (50, 15000)):
                boundary = self.layer('Polygon', [
                    'POLYGON((300000 7400000,300100 7400000,300100 7400100,300000 7400100,300000 7400000))',
                    f'POLYGON(({300000+offset} 7400000,{300100+offset} 7400000,{300100+offset} 7400100,{300000+offset} 7400100,{300000+offset} 7400000))'], 'EPSG:31983')
                out = Path(directory) / (str(offset) + '.zip')
                self.run_export('isoxml', out, {'BOUNDARIES': boundary})
                with zipfile.ZipFile(out) as package:
                    root = ET.fromstring(package.read('TASKDATA/TASKDATA.XML'))
                    area = int(root.find('PFD').get('D'))
                    self.assertAlmostEqual(area, expected_area, delta=100)


if __name__ == '__main__':
    unittest.main()
