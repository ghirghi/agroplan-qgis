import tempfile
import unittest
from pathlib import Path
from agroplan.core.path_safety import assert_distinct_paths


class PathSafetyTests(unittest.TestCase):
    def test_rejects_overwriting_an_input_through_normalized_path(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'input.json'
            path.write_text('original', encoding='utf-8')
            with self.assertRaises(ValueError):
                assert_distinct_paths({'INPUT': path}, {'MANIFEST': path.parent / '.' / path.name})
            self.assertEqual(path.read_text(encoding='utf-8'), 'original')

    def test_rejects_same_output_file_and_shapefile_sidecar(self):
        with self.assertRaises(ValueError):
            assert_distinct_paths({}, {'AREA': 'same.gpkg', 'HEADLAND': 'same.gpkg'})
        with self.assertRaises(ValueError):
            assert_distinct_paths({'INPUT': 'source.shp'}, {'MANIFEST': 'source.dbf'})
        with self.assertRaises(ValueError):
            assert_distinct_paths({}, {'OUTPUT': 'result.shp', 'MANIFEST': 'result.prj'})

    def test_accepts_separate_files_and_ephemeral_destinations(self):
        assert_distinct_paths({'INPUT': 'source.gpkg'},
                              {'OUTPUT': 'destination.gpkg', 'DEPTH': 'memory:', 'OTHER': None,
                               'TEMP': 'TEMPORARY_OUTPUT'})

    def test_raster_sidecars_are_protected_with_the_source(self):
        with self.assertRaises(ValueError):
            assert_distinct_paths({'INPUT': 'source.tif'}, {'OUTPUT': 'source.tif.ovr'})
