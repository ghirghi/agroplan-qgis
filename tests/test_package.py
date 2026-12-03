import importlib.util
import tempfile
import unittest
import zipfile
from pathlib import Path


class PackageTests(unittest.TestCase):
    def test_source_archive_contains_tests_and_examples_without_runtime(self):
        script = Path(__file__).parents[1] / 'scripts' / 'build_plugin.py'
        spec = importlib.util.spec_from_file_location('source_builder', script)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.assertTrue(callable(getattr(module, 'build_source', None)), 'Source builder missing')
        with tempfile.TemporaryDirectory() as directory:
            archive = module.build_source(Path(directory))
            with zipfile.ZipFile(archive) as package:
                names = package.namelist()
                self.assertIn('qgis_agroplan/tests/test_catalog.py', names)
                self.assertIn('qgis_agroplan/examples/talhao.geojson', names)
                self.assertIn('qgis_agroplan/README.md', names)
                self.assertFalse(any('/.runtime/' in name or '/dist/' in name or '__pycache__' in name
                                     for name in names))

    def test_build_creates_a_single_installable_plugin_folder(self):
        script = Path(__file__).parents[1] / 'scripts' / 'build_plugin.py'
        self.assertTrue(script.is_file(), 'Plugin builder has not been implemented')
        spec = importlib.util.spec_from_file_location('build_plugin', script)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory() as directory:
            archive = module.build_plugin(Path(directory))
            with zipfile.ZipFile(archive) as package:
                names = package.namelist()
                self.assertIn('agroplan/metadata.txt', names)
                self.assertIn('agroplan/__init__.py', names)
                self.assertIn('agroplan/provider.py', names)
                self.assertTrue(all(name.startswith('agroplan/') for name in names))
                self.assertFalse(any('__pycache__' in name or name.endswith('.pyc')
                                     or '/tests/' in name for name in names))
                metadata = package.read('agroplan/metadata.txt').decode('utf-8')
                self.assertIn('hasProcessingProvider=yes', metadata)


if __name__ == '__main__':
    unittest.main()
