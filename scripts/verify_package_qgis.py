"""Smoke-test imports and registration from the installable ZIP, not source."""
import argparse
import os
from pathlib import Path
import sys
import tempfile
import zipfile

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests.qgis_support import ensure_qgis
application = ensure_qgis()
from qgis.core import QgsApplication

parser = argparse.ArgumentParser()
parser.add_argument('archive', type=Path)
args = parser.parse_args()

with tempfile.TemporaryDirectory() as directory:
    with zipfile.ZipFile(args.archive) as archive:
        assert archive.testzip() is None
        for item in archive.infolist():
            target = (Path(directory) / item.filename).resolve()
            if not target.is_relative_to(Path(directory).resolve()):
                raise RuntimeError('Caminho inválido no ZIP.')
        archive.extractall(directory)
    sys.path.insert(0, directory)
    import agroplan
    from agroplan.catalog import TOOLS
    if not Path(agroplan.__file__).resolve().is_relative_to(Path(directory).resolve()):
        raise RuntimeError('O teste carregou os fontes em vez do ZIP.')
    plugin = agroplan.classFactory(None)
    plugin.initProcessing()
    provider = QgsApplication.processingRegistry().providerById('agroplan')
    count = len(provider.algorithms())
    if {algorithm.name() for algorithm in provider.algorithms()} != {tool.id for tool in TOOLS}:
        raise RuntimeError('Quantidade inesperada de algoritmos no ZIP: ' + str(count))
    for algorithm in provider.algorithms():
        if algorithm.createInstance().name() != algorithm.name():
            raise RuntimeError('Falha ao instanciar ' + algorithm.id())
    plugin.unload()
    print('ZIP verificado: importação isolada e registro de {} algoritmos.'.format(count))
