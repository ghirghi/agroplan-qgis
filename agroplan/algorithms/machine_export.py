"""Independent Processing tools using embedded GPL machinery serializers."""
import json
import math
import os
from pathlib import Path
import re
import tempfile
from types import SimpleNamespace
import zipfile

from qgis.PyQt.QtCore import QMetaType
from qgis.core import (
    Qgis, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsDistanceArea,
    QgsFeature, QgsField, QgsGeometry, QgsProcessing, QgsProcessingAlgorithm,
    QgsProcessingException, QgsProcessingParameterEnum,
    QgsProcessingParameterFeatureSource, QgsProcessingParameterField,
    QgsProcessingParameterFileDestination, QgsProcessingParameterString,
    QgsProject, QgsUnitTypes, QgsVectorLayer, QgsWkbTypes,
)

from .safety import validate_output_paths
from .terrain import check_canceled
from ..core.path_safety import assert_distinct_paths


LAYER_TYPES = (
    ('BOUNDARIES', 'Limites do talhão', QgsProcessing.TypeVectorPolygon, 'Feldgrenzen', 'MultiPolygon', 'BOUNDARY_NAME_FIELD'),
    ('TRACKS', 'Linhas de orientação', QgsProcessing.TypeVectorLine, 'Fahrspuren', 'MultiLineString', 'TRACK_NAME_FIELD'),
    ('AREA_OBSTACLES', 'Obstáculos de área', QgsProcessing.TypeVectorPolygon, 'Flaechenhindernis', 'MultiPolygon', 'AREA_NAME_FIELD'),
    ('POINT_OBSTACLES', 'Obstáculos pontuais', QgsProcessing.TypeVectorPoint, 'Punkthindernis', 'Point', 'POINT_NAME_FIELD'),
)
INPUTS = tuple(item[0] for item in LAYER_TYPES)
UPSTREAM_COMMIT = 'b1439f759c2524127083f7c6584f00c4fba1584d'
MAX_VERTICES = 1_000_000


def _checked_name(value, label):
    name = str(value or '').strip()
    if (not name or len(name) > 100 or name in ('.', '..') or name.endswith('.')
            or any(ord(c) < 32 or c in '<>:"/\\|?*' for c in name)):
        raise QgsProcessingException(label + ': use um nome de 1 a 100 caracteres sem separadores de caminho.')
    stem = name.split('.')[0].upper()
    if stem in {'CON', 'PRN', 'AUX', 'NUL', *(f'COM{i}' for i in range(1, 10)), *(f'LPT{i}' for i in range(1, 10))}:
        raise QgsProcessingException(label + ': nome reservado pelo sistema de arquivos.')
    return name


class MachineExportAlgorithm(QgsProcessingAlgorithm):
    FORMAT = ''
    TITLE = ''

    def name(self):
        return 'export_' + self.FORMAT

    def displayName(self):
        return self.TITLE

    def group(self):
        return 'Intercâmbio'

    def groupId(self):
        return 'exchange'

    def createInstance(self):
        return type(self)()

    def flags(self):
        # The bundled QGIS vector writers and private project stay on the GUI thread.
        return super().flags() | Qgis.ProcessingAlgorithmFlag.NoThreading

    def shortHelpString(self):
        return (
            'Exporta limites, linhas de orientação e obstáculos usando serializadores '
            'incorporados do LK-Technik Path Planner (GPL-3.0-or-later). Não exige esse '
            'plugin instalado nem etapas anteriores. Todas as camadas são opcionais, '
            'mas pelo menos uma feição deve ser fornecida. Todas as feições informadas '
            'pertencem ao talhão nomeado neste diálogo; não há associação ou recorte '
            'espacial automático. Use execução em lote para vários talhões. '
            'Coordenadas são transformadas para WGS84 e a seleção Processing é respeitada. '
            'Saída: ZIP com estrutura nativa e manifesto; extraia mantendo as pastas '
            'para copiar ao dispositivo conforme as instruções do monitor. '
            'CN1 aceita um limite externo conectado por talhão e converte ilhas em '
            'obstáculos; obstáculos de área com ilhas devem ser decompostos antes da '
            'exportação CN1. O formato limita nomes a 18 bytes ASCII. ISOXML limita '
            'nomes a 32 caracteres. Linhas multipartes são '
            'separadas em trajetórias. Estas são linhas de orientação, não comandos de '
            'desligamento por linha. Selecione o formato aceito pelo monitor e firmware; '
            'a marca sozinha não garante compatibilidade. Stara proprietário não está '
            'implementado; ISOXML para HORSCH requer suporte do terminal. '
            'As geometrias são exportadas em 2D. Para suavizar/densificar/simplificar, '
            'use as ferramentas independentes de linhas antes de exportar, se desejar.')

    def initAlgorithm(self, config=None):
        if self.FORMAT == 'isoxml':
            self.addParameter(QgsProcessingParameterEnum(
                'VERSION', 'Versão ISOXML aceita pelo terminal',
                options=['ISOXML v3.3', 'ISOXML v4.3'], defaultValue=1))
        for key, title, kind, _, _, name_key in LAYER_TYPES:
            self.addParameter(QgsProcessingParameterFeatureSource(key, title, [kind], optional=True))
            self.addParameter(QgsProcessingParameterField(
                name_key, 'Campo de nome — ' + title.lower(), parentLayerParameterName=key, optional=True))
        for key, title, default in (('CUSTOMER', 'Cliente / produtor', 'Cliente'),
                                     ('FARM', 'Fazenda', 'Fazenda'), ('FIELD', 'Talhão', 'Talhão')):
            self.addParameter(QgsProcessingParameterString(key, title, defaultValue=default))
        self.addParameter(QgsProcessingParameterFileDestination('OUTPUT', 'Pacote para o monitor', 'ZIP (*.zip)'))

    def _copy_inputs(self, parameters, context, feedback, project, group):
        wgs84 = QgsCoordinateReferenceSystem('EPSG:4326')
        counts, vertex_count = {}, 0
        da = QgsDistanceArea()
        da.setSourceCrs(wgs84, context.transformContext())
        da.setEllipsoid('WGS84')
        for key, title, _, internal_name, geometry_type, name_key in LAYER_TYPES:
            check_canceled(feedback)
            source = self.parameterAsSource(parameters, key, context)
            counts[key] = 0
            layer = QgsVectorLayer(geometry_type + '?crs=EPSG:4326', internal_name, 'memory')
            provider = layer.dataProvider()
            provider.addAttributes([QgsField('ID', QMetaType.Type.Int), QgsField('Name', QMetaType.Type.QString),
                                    QgsField('Flaeche', QMetaType.Type.Double), QgsField('befahrbar', QMetaType.Type.Int)])
            layer.updateFields()
            if source is not None:
                if not source.sourceCrs().isValid():
                    raise QgsProcessingException(title + ': SRC de origem ausente.')
                # Validate every selected feature, independent of project-wide skip settings.
                source.setInvalidGeometryCheck(Qgis.InvalidGeometryCheck.NoCheck)
                transform = QgsCoordinateTransform(source.sourceCrs(), wgs84, context.transformContext())
                name_field = self.parameterAsString(parameters, name_key, context)
                if name_field and source.fields().indexFromName(name_field) < 0:
                    raise QgsProcessingException(title + ': campo de nome inexistente.')
                for feature in source.getFeatures():
                    check_canceled(feedback)
                    geometry = QgsGeometry(feature.geometry())
                    if geometry.isNull() or geometry.isEmpty() or not geometry.isGeosValid():
                        raise QgsProcessingException(title + ': geometria vazia ou inválida na feição ' + str(feature.id()))
                    geometry.convertToStraightSegment()
                    try:
                        result = geometry.transform(transform)
                        if result != Qgis.GeometryOperationResult.Success:
                            raise QgsProcessingException('A transformação retornou erro.')
                    except Exception as error:
                        raise QgsProcessingException(title + ': falha na transformação para WGS84: ' + str(error)) from error
                    for point in geometry.vertices():
                        vertex_count += 1
                        if vertex_count > MAX_VERTICES:
                            raise QgsProcessingException('A exportação excede um milhão de vértices. Simplifique as linhas ou divida os dados.')
                        if not (math.isfinite(point.x()) and math.isfinite(point.y())
                                and -180 <= point.x() <= 180 and -90 <= point.y() <= 90):
                            raise QgsProcessingException(title + ': coordenada fora do domínio WGS84.')
                    if geometry.constGet().is3D():
                        geometry.get().dropZValue()
                    if geometry.constGet().isMeasure():
                        geometry.get().dropMValue()
                    if self.FORMAT == 'cn1' and key == 'AREA_OBSTACLES':
                        polygons = geometry.asMultiPolygon() if geometry.isMultipart() else [geometry.asPolygon()]
                        if any(len(polygon) > 1 for polygon in polygons):
                            raise QgsProcessingException('CN1 não representa ilhas dentro de obstáculos de área. Decomponha o polígono sem perder as ilhas ou escolha outro formato.')
                    raw_name = feature[name_field] if name_field else None
                    feature_name = str(raw_name).strip() if raw_name is not None else ''
                    if not feature_name or feature_name in ('NULL', 'None'):
                        feature_name = title + ' ' + str(counts[key] + 1)
                    if any(ord(c) < 32 for c in feature_name) or len(feature_name) > 100:
                        raise QgsProcessingException(title + ': nome da feição inválido ou maior que 100 caracteres.')
                    # Split lines and points to avoid serializers dropping multipart branches.
                    if key == 'TRACKS':
                        parts = geometry.asMultiPolyline() if geometry.isMultipart() else [geometry.asPolyline()]
                        geometries = [QgsGeometry.fromPolylineXY(points) for points in parts]
                        if any(len(points) < 2 or QgsGeometry.fromPolylineXY(points).length() == 0 for points in parts):
                            raise QgsProcessingException(title + ': linha degenerada.')
                    elif key == 'POINT_OBSTACLES':
                        parts = geometry.asMultiPoint() if geometry.isMultipart() else [geometry.asPoint()]
                        geometries = [QgsGeometry.fromPointXY(point) for point in parts]
                    else:
                        geometries = [geometry]
                    counts[key] += 1
                    for i, part in enumerate(geometries):
                        if geometry_type.startswith('Multi') and not part.isMultipart():
                            part.convertToMultiType()
                        out = QgsFeature(layer.fields())
                        suffix = ' [' + str(i + 1) + ']' if len(geometries) > 1 else ''
                        if self.FORMAT == 'isoxml' and len(feature_name + suffix) > 32:
                            raise QgsProcessingException(title + ': ISOXML aceita nomes de até 32 caracteres, incluindo o sufixo de partes.')
                        area = da.measureArea(part) if key in ('BOUNDARIES', 'AREA_OBSTACLES') else 0
                        out.setAttributes([1, feature_name + suffix, area, 0])
                        out.setGeometry(part)
                        if not provider.addFeatures([out])[0]:
                            raise QgsProcessingException(title + ': não foi possível preparar a feição.')
            layer.updateExtents()
            project.addMapLayer(layer, False)
            group.addLayer(layer)
        if not sum(counts.values()):
            raise QgsProcessingException('Informe pelo menos uma feição de limite, orientação ou obstáculo.')
        return counts

    def processAlgorithm(self, parameters, context, feedback):
        check_canceled(feedback)
        validate_output_paths(self, parameters, context, inputs=INPUTS, outputs=('OUTPUT',))
        output = Path(self.parameterAsFileOutput(parameters, 'OUTPUT', context)).resolve()
        if output.suffix.lower() != '.zip':
            raise QgsProcessingException('Escolha um arquivo de saída ZIP.')
        # A vector can reside inside the very ZIP selected as the destination.
        # Generic vector path checks treat VSI paths as virtual; protect its archive.
        for key in INPUTS:
            layer = self.parameterAsLayer(parameters, key, context)
            if layer is None:
                continue
            match = re.match(r'^/vsizip/(?:\{)?(.+?\.zip)(?:\}|/|$)',
                             layer.source().replace('\\', '/'), re.IGNORECASE)
            if match:
                try:
                    assert_distinct_paths({key: match.group(1)}, {'OUTPUT': output})
                except (ValueError, OSError) as error:
                    raise QgsProcessingException(str(error)) from error
        customer, farm, field = (_checked_name(self.parameterAsString(parameters, key, context), label)
                                 for key, label in (('CUSTOMER', 'Cliente'), ('FARM', 'Fazenda'), ('FIELD', 'Talhão')))
        if self.FORMAT == 'isoxml' and any(len(name) > 32 for name in (customer, farm, field)):
            raise QgsProcessingException('ISOXML aceita nomes de cliente, fazenda e talhão de até 32 caracteres.')
        version = self.parameterAsEnum(parameters, 'VERSION', context) if self.FORMAT == 'isoxml' else None
        if version is not None and version not in (0, 1):
            raise QgsProcessingException('Versão ISOXML inválida.')
        project = QgsProject()
        project.setTransformContext(context.transformContext())
        project.setEllipsoid('WGS84')
        project.setCrs(QgsCoordinateReferenceSystem('EPSG:4326'))
        group = project.layerTreeRoot().addGroup(customer).addGroup(farm)
        group.setCustomProperty('agroplan_field_name', field)
        temporary_zip = None
        try:
            counts = self._copy_inputs(parameters, context, feedback, project, group)
            feedback.setProgress(30)
            if self.FORMAT == 'cn1':
                bounds = [QgsGeometry(f.geometry()) for n in group.findLayers()
                          if n.layer().name() == 'Feldgrenzen' for f in n.layer().getFeatures()]
                if bounds:
                    merged = QgsGeometry.unaryUnion(bounds)
                    parts = merged.asMultiPolygon() if merged.isMultipart() else [merged.asPolygon()]
                    if len(parts) != 1:
                        raise QgsProcessingException('CN1 aceita um limite externo conectado por talhão. Exporte as partes como talhões separados ou use outro formato.')
            output.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(prefix='agroplan-export-') as stage:
                selected = {customer: {farm: {1}}}
                plugin = SimpleNamespace(project=project)
                notes = {}
                if self.FORMAT == 'isoxml':
                    from ..vendor.lk_export.isoxml_export import export_isoxml
                    ok = export_isoxml(project, stage, selected, is_v3=version == 0)
                elif self.FORMAT == 'gen4':
                    from ..vendor.lk_export.john_deere_gen4_export import export_john_deere_gen4
                    ok = export_john_deere_gen4(plugin, stage, selected)
                elif self.FORMAT == 'aggps':
                    from ..vendor.lk_export.aggps_export import export_aggps
                    ok = export_aggps(plugin, stage, selected)
                else:
                    from ..vendor.lk_export.cn1_export import export_cn1
                    notes = export_cn1(plugin, stage, selected)
                    ok = notes.get('ok')
                check_canceled(feedback)
                if not ok:
                    raise QgsProcessingException('O exportador não produziu dados para as entradas fornecidas.')
                native_files = sorted(path for path in Path(stage).rglob('*') if path.is_file())
                if not native_files or any(path.stat().st_size == 0 for path in native_files):
                    raise QgsProcessingException('O exportador produziu um pacote vazio ou incompleto.')
                notes.pop('path', None)
                for old, new in notes.get('renamed', []):
                    feedback.pushWarning('CN1 — nome adaptado: ' + old + ' → ' + new)
                manifest = {
                    'schema': 'agroplan.machine-interchange/1', 'agroplan_version': '0.3.0',
                    'format': self.FORMAT, 'isoxml_version': ('3.3' if version == 0 else '4.3') if version is not None else None,
                    'customer': customer, 'farm': farm, 'field': field, 'crs': 'EPSG:4326',
                    'feature_counts': counts, 'native_row_control': False,
                    'contents': ['field_boundaries', 'guidance_tracks', 'obstacles'],
                    'status': 'requires_terminal_validation',
                    'source': {'project': 'LK-Technik Path Planner', 'version': '2.3.0', 'commit': UPSTREAM_COMMIT,
                               'license': 'GPL-3.0-or-later'},
                    'notes': notes, 'files': [p.relative_to(stage).as_posix() for p in native_files],
                }
                descriptor, temporary_zip = tempfile.mkstemp(prefix='.agroplan-export-', suffix='.zip', dir=output.parent)
                os.close(descriptor)
                with zipfile.ZipFile(temporary_zip, 'w', compression=zipfile.ZIP_DEFLATED) as package:
                    for i, path in enumerate(native_files):
                        check_canceled(feedback)
                        package.write(path, path.relative_to(stage).as_posix())
                        feedback.setProgress(60 + 35 * (i + 1) / len(native_files))
                    package.writestr('agroplan-manifest.json', json.dumps(manifest, ensure_ascii=False, indent=2))
                with zipfile.ZipFile(temporary_zip) as package:
                    if package.testzip() is not None:
                        raise QgsProcessingException('Falha de integridade no ZIP.')
                check_canceled(feedback)
                os.replace(temporary_zip, output)
                temporary_zip = None
            feedback.setProgress(100)
            return {'OUTPUT': str(output)}
        except QgsProcessingException:
            raise
        except Exception as error:
            raise QgsProcessingException('Falha ao exportar ' + self.FORMAT + ': ' + str(error)) from error
        finally:
            if temporary_zip is not None:
                Path(temporary_zip).unlink(missing_ok=True)
            project.clear()


class ExportIsoxmlAlgorithm(MachineExportAlgorithm):
    FORMAT = 'isoxml'
    TITLE = 'Exportar ISOXML v3/v4 para monitor'


class ExportGen4Algorithm(MachineExportAlgorithm):
    FORMAT = 'gen4'
    TITLE = 'Exportar John Deere Gen4'


class ExportAggpsAlgorithm(MachineExportAlgorithm):
    FORMAT = 'aggps'
    TITLE = 'Exportar AgGPS — Trimble / Case / New Holland'


class ExportCn1Algorithm(MachineExportAlgorithm):
    FORMAT = 'cn1'
    TITLE = 'Exportar CNH CN1 — Case IH / New Holland'
