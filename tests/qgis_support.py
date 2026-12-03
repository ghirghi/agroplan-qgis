"""One real offscreen QGIS application per integration-test process."""
import os
from pathlib import Path
import sys

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
try:
    from qgis.core import QgsApplication
    HAVE_QGIS = True
except ImportError:
    HAVE_QGIS = False

QGIS_APP = None


def ensure_qgis():
    global QGIS_APP
    if not HAVE_QGIS:
        raise RuntimeError('PyQGIS não está disponível neste interpretador.')
    QGIS_APP = QgsApplication.instance()
    if QGIS_APP is None:
        QGIS_APP = QgsApplication([], False)
        QGIS_APP.initQgis()
    candidates = (
        Path(QgsApplication.pkgDataPath()) / 'python' / 'plugins',
        Path(QgsApplication.prefixPath()) / 'python' / 'plugins',
        Path(QgsApplication.prefixPath()) / 'share' / 'qgis' / 'python' / 'plugins',
    )
    for candidate in candidates:
        if candidate.is_dir() and str(candidate) not in sys.path:
            sys.path.insert(0, str(candidate))
    try:
        from processing.core.Processing import Processing
        Processing.initialize()
    except ImportError as error:
        raise RuntimeError('Runtime QGIS encontrado sem módulo Processing; configure PYTHONPATH.') from error
    return QGIS_APP
