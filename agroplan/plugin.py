"""QGIS lifecycle: one optional dock and one independent Processing provider."""
from pathlib import Path
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QIcon
try:
    from qgis.PyQt.QtGui import QAction
except ImportError:
    from qgis.PyQt.QtWidgets import QAction
from qgis.core import QgsApplication
from .provider import AgroPlanProvider


class AgroPlanPlugin:
    def __init__(self, iface):
        self.iface = iface
        self.provider = None
        self.action = None
        self.dock = None

    def initProcessing(self):
        if self.provider is None:
            self.provider = AgroPlanProvider()
            if not QgsApplication.processingRegistry().addProvider(self.provider):
                self.provider = None
                raise RuntimeError('Não foi possível registrar o provedor AgroPlan.')

    def initGui(self):
        self.initProcessing()
        if self.action is not None:
            return
        self.action = QAction(QIcon(str(Path(__file__).with_name('icon.svg'))),
                              'AgroPlan — ferramentas agrícolas', self.iface.mainWindow())
        self.action.triggered.connect(self.run)
        self.iface.addPluginToMenu('&AgroPlan', self.action)
        self.iface.addToolBarIcon(self.action)

    def run(self):
        if self.dock is None:
            from .dock import AgroPlanDock
            self.dock = AgroPlanDock(self.iface.mainWindow())
            self.iface.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.dock)
        self.dock.refresh_tools()
        self.dock.show()
        self.dock.raise_()

    def unload(self):
        if self.dock is not None:
            self.iface.removeDockWidget(self.dock)
            self.dock.deleteLater()
            self.dock = None
        if self.action is not None:
            self.iface.removePluginMenu('&AgroPlan', self.action)
            self.iface.removeToolBarIcon(self.action)
            self.action.deleteLater()
            self.action = None
        if self.provider is not None:
            QgsApplication.processingRegistry().removeProvider(self.provider)
            self.provider = None
