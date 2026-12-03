"""Run the complete suite in a configured QGIS Python environment."""
import os
from pathlib import Path
import sys
import unittest
import argparse

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
parser = argparse.ArgumentParser(description='Executar testes reais do AgroPlan no QGIS')
parser.add_argument('--require-grass', action='store_true', help='Falhar se r.lake/r.watershed estiverem ausentes')
parser.add_argument('--require-pdal', action='store_true', help='Falhar se os backends de nuvem estiverem ausentes')
args = parser.parse_args()
root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
try:
    from tests.qgis_support import ensure_qgis
    application = ensure_qgis()
except (ImportError, RuntimeError) as error:
    print('Runtime QGIS necessário: ' + str(error), file=sys.stderr)
    raise SystemExit(2)

if args.require_grass:
    from qgis.core import QgsApplication
    registry = QgsApplication.processingRegistry()
    missing = [name for name in ('r.lake', 'r.watershed')
               if not any(registry.algorithmById(prefix + ':' + name) for prefix in ('grass', 'grass7'))]
    if missing:
        print('GRASS necessário para esta execução: ' + ', '.join(missing), file=sys.stderr)
        print('Provedores: ' + repr([(p.id(), p.isActive(), len(p.algorithms()))
                                    for p in registry.providers()]), file=sys.stderr)
        raise SystemExit(2)

if args.require_pdal:
    from qgis.core import QgsApplication
    registry = QgsApplication.processingRegistry()
    missing = [name for name in ('pdal:filter', 'pdal:exportrastertin') if registry.algorithmById(name) is None]
    if missing:
        print('PDAL necessário para esta execução: ' + ', '.join(missing), file=sys.stderr)
        raise SystemExit(2)

suite = unittest.defaultTestLoader.discover(str(root / 'tests'), top_level_dir=str(root))
result = unittest.TextTestRunner(verbosity=2).run(suite)
if result.skipped:
    print('ATENÇÃO: {} testes não foram executados; veja os motivos acima.'.format(len(result.skipped)))
raise SystemExit(0 if result.wasSuccessful() else 1)
