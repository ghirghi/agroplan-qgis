"""A searchable launcher, deliberately without wizard or completion state."""
from qgis.PyQt.QtCore import Qt, QUrl
from qgis.PyQt.QtGui import QDesktopServices
from qgis.PyQt.QtWidgets import (QComboBox, QDockWidget, QLabel, QLineEdit, QListWidget,
                                QListWidgetItem, QMessageBox, QPushButton, QVBoxLayout,
                                QWidget)
from qgis.core import QgsApplication
from .catalog import TOOLS, filter_tools


class AgroPlanDock(QDockWidget):
    def __init__(self, parent=None):
        super().__init__('AgroPlan', parent)
        self.setObjectName('AgroPlanToolsDock')
        self.setMinimumWidth(330)
        body = QWidget(self)
        layout = QVBoxLayout(body)
        title = QLabel('<b>Escolha a ferramenta que precisa</b>')
        title.setWordWrap(True)
        layout.addWidget(title)
        hint = QLabel('Use uma ou várias ferramentas, em qualquer ordem. '
                      'Camadas de outros projetos também podem ser usadas.')
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.search = QLineEdit()
        self.search.setPlaceholderText('Buscar: linhas, rastro, declividade, água…')
        self.search.setClearButtonEnabled(True)
        layout.addWidget(self.search)
        self.category = QComboBox()
        self.category.addItem('Todas as ferramentas', None)
        for category in dict.fromkeys(tool.category for tool in TOOLS):
            self.category.addItem(category, category)
        layout.addWidget(self.category)
        self.tools = QListWidget()
        self.tools.setWordWrap(True)
        layout.addWidget(self.tools, 1)
        self.details = QLabel()
        self.details.setWordWrap(True)
        self.details.setTextFormat(Qt.TextFormat.PlainText)
        self.details.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.details)
        self.execute = QPushButton('Abrir ferramenta')
        self.execute.setEnabled(False)
        layout.addWidget(self.execute)
        compatibility = QPushButton('Exportação e compatibilidade com máquinas')
        layout.addWidget(compatibility)
        interchange = QPushButton('Origem dos exportadores: LK-Technik')
        layout.addWidget(interchange)
        self.setWidget(body)
        self.search.textChanged.connect(self.refresh_tools)
        self.category.currentIndexChanged.connect(self.refresh_tools)
        self.tools.currentItemChanged.connect(self.show_details)
        self.tools.itemDoubleClicked.connect(self.open_selected)
        self.execute.clicked.connect(self.open_selected)
        compatibility.clicked.connect(self.show_compatibility)
        interchange.clicked.connect(lambda: QDesktopServices.openUrl(
            QUrl('https://plugins.qgis.org/plugins/lk_technik_path_planner/')))
        self.refresh_tools()

    def refresh_tools(self, *_):
        previous = self.tools.currentItem()
        selected = previous.data(Qt.ItemDataRole.UserRole) if previous else None
        self.tools.clear()
        selected_row = 0
        for index, tool in enumerate(filter_tools(self.search.text(), self.category.currentData())):
            item = QListWidgetItem(tool.title + '\n' + tool.category)
            item.setData(Qt.ItemDataRole.UserRole, tool.id)
            item.setToolTip(tool.description)
            self.tools.addItem(item)
            if tool.id == selected:
                selected_row = index
        if self.tools.count():
            self.tools.setCurrentRow(selected_row)
        else:
            self.details.setText('Nenhuma ferramenta encontrada. Tente outro termo ou categoria.')
            self.execute.setEnabled(False)

    def show_details(self, item, *_):
        self.execute.setEnabled(item is not None)
        if item is None:
            return
        tool = next(tool for tool in TOOLS if tool.id == item.data(Qt.ItemDataRole.UserRole))
        description = tool.description + '\n\nDados necessários: ' + ', '.join(tool.inputs) + '.'
        if tool.optional_provider:
            registry = QgsApplication.processingRegistry()
            if tool.optional_provider == 'PDAL':
                backend = 'pdal:filter' if tool.id == 'extract_ground_points' else 'pdal:exportrastertin'
                available = registry.algorithmById(backend) is not None
            else:
                module = ':r.lake' if tool.id == 'surface_storage' else (
                    ':r.fill.dir' if tool.id == 'prepare_hydrology' else ':r.watershed')
                available = any(registry.algorithmById(prefix + module) is not None for prefix in ('grass', 'grass7'))
            description += ('\n\n{} disponível.'.format(tool.optional_provider) if available else
                            '\n\nEsta ferramenta requer o provedor {} instalado e ativo. '
                            'As outras ferramentas continuam disponíveis.'.format(tool.optional_provider))
        self.details.setText(description)

    def open_selected(self, *_):
        item = self.tools.currentItem()
        if item is None:
            return
        import processing
        algorithm_id = 'agroplan:' + item.data(Qt.ItemDataRole.UserRole)
        if QgsApplication.processingRegistry().algorithmById(algorithm_id) is None:
            QMessageBox.warning(self, 'AgroPlan', 'Ferramenta não registrada. Reative o plugin.')
            return
        processing.execAlgorithmDialog(algorithm_id, {})

    def show_compatibility(self):
        QMessageBox.information(
            self, 'Arquivos para planejamento e para máquinas',
            'A ferramenta Exportar camada salva geometrias em GeoPackage, GeoJSON ou Shapefile.\n\n'
            'Linhas de orientação, limites e comandos de desligamento são saídas distintas. '
            'O comando de desligamento depende de monitor, firmware, ativações e plantadeira.\n\n'
            'ISOXML v3/v4, John Deere Gen4, AgGPS e CNH CN1 estão incorporados na categoria Intercâmbio. '
            'Escolha uma ferramenta diretamente; outro plugin não precisa estar instalado. '
            'Stara proprietário não está implementado. Valide a importação no terminal alvo. '
            'O AgroPlan não envia comandos diretamente às máquinas.')
