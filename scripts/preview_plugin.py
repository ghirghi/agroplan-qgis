"""Render the real plugin dock beside a synthetic QGIS map, offscreen."""
import os
from pathlib import Path
import sys

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
if Path('C:/Windows/Fonts').is_dir():
    os.environ.setdefault('QT_QPA_FONTDIR', 'C:/Windows/Fonts')
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests.qgis_support import ensure_qgis
app = ensure_qgis()

import processing
from qgis.PyQt.QtCore import Qt, QTimer
from qgis.PyQt.QtGui import QColor, QFont, QFontDatabase
from qgis.PyQt.QtWidgets import QMainWindow
from qgis.core import QgsApplication, QgsFillSymbol, QgsLineSymbol, QgsProject, QgsVectorLayer
from qgis.gui import QgsMapCanvas
from agroplan.dock import AgroPlanDock
from agroplan.provider import AgroPlanProvider

for font_path in ('C:/Windows/Fonts/segoeui.ttf', 'C:/Windows/Fonts/arial.ttf'):
    if Path(font_path).is_file():
        font_id = QFontDatabase.addApplicationFont(font_path)
        if font_id >= 0:
            app.setFont(QFont(QFontDatabase.applicationFontFamilies(font_id)[0], 10))
            break

provider = AgroPlanProvider()
QgsApplication.processingRegistry().addProvider(provider)
layers = {}
for key in ('talhao', 'obstaculos', 'pulverizador', 'linhas_semeadura', 'curva_referencia'):
    layer = QgsVectorLayer(str(ROOT / 'examples' / (key + '.geojson')), key, 'ogr')
    if not layer.isValid():
        raise RuntimeError('Dado demonstrativo inválido: ' + key)
    layers[key] = layer
    QgsProject.instance().addMapLayer(layer)

corridors = processing.run('agroplan:tramline_corridors', {
    'INPUT': layers['pulverizador'], 'TRACK_WIDTH': 3, 'TIRE_WIDTH': .6,
    'TOLERANCE': .1, 'OUTPUT': 'memory:',
})['OUTPUT']
exclusions = processing.run('agroplan:planting_exclusions', {
    'INPUT': layers['linhas_semeadura'], 'CORRIDORS': corridors, 'OUTPUT': 'memory:',
})['OUTPUT']
QgsProject.instance().addMapLayer(corridors)
QgsProject.instance().addMapLayer(exclusions)
smoothed = processing.run('agroplan:smooth_machine_lines', {
    'INPUT': layers['curva_referencia'], 'ITERATIONS': 2, 'OFFSET': .25,
    'VERTEX_INTERVAL': 5, 'MAX_VERTICES': 5000, 'OUTPUT': 'memory:',
})['OUTPUT']
QgsProject.instance().addMapLayer(smoothed)
layers['talhao'].renderer().setSymbol(QgsFillSymbol.createSimple({
    'color': '#e8efdc', 'outline_color': '#39705a', 'outline_width': '.8'}))
layers['obstaculos'].renderer().setSymbol(QgsFillSymbol.createSimple({
    'color': '#c9d2bf', 'outline_color': '#677568', 'outline_width': '.4'}))
corridors.renderer().setSymbol(QgsFillSymbol.createSimple({
    'color': '#efbd74', 'outline_style': 'no'}))
for layer, color, width in ((layers['pulverizador'], '#327cbd', '.45'),
                            (layers['linhas_semeadura'], '#6c9955', '.16'),
                            (exclusions, '#c74637', '.55'),
                            (layers['curva_referencia'], '#8c9495', '.6'),
                            (smoothed, '#8b38b8', '.4')):
    layer.renderer().setSymbol(QgsLineSymbol.createSimple({'line_color': color, 'line_width': width}))

window = QMainWindow()
window.setWindowTitle('AgroPlan — demonstração de ferramentas independentes')
window.resize(1280, 820)
canvas = QgsMapCanvas()
canvas.setCanvasColor(QColor('#f7f8f4'))
canvas.setDestinationCrs(layers['talhao'].crs())
canvas.setLayers([smoothed, layers['curva_referencia'], exclusions, layers['linhas_semeadura'], layers['pulverizador'], corridors,
                  layers['obstaculos'], layers['talhao']])
extent = layers['talhao'].extent()
extent.scale(1.17)
canvas.setExtent(extent)
window.setCentralWidget(canvas)
dock = AgroPlanDock(window)
dock.category.setCurrentIndex(dock.category.findData('Tratamento de linhas'))
dock.setMinimumWidth(400)
window.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, dock)
window.statusBar().showMessage('Dados sintéticos · EPSG:31983 · verde: semeadura · laranja: rodados · vermelho: exclusões · roxo: linha suavizada')
window.show()
canvas.refresh()


def capture():
    target = ROOT / 'docs' / 'agroplan-preview.png'
    if not window.grab().save(str(target)):
        raise RuntimeError('Não foi possível gravar a prévia.')
    print(target)
    window.close()
    app.quit()


QTimer.singleShot(1500, capture)
app.exec()
