"""Neutral vector export through the native QGIS destination chooser."""
import json
from pathlib import Path
from qgis.core import (Qgis, QgsFeatureSink, QgsProcessing, QgsProcessingAlgorithm,
                       QgsProcessingException, QgsProcessingParameterEnum,
                       QgsProcessingParameterFeatureSink, QgsProcessingParameterFeatureSource,
                       QgsProcessingParameterField, QgsProcessingParameterFileDestination,
                       QgsProcessingParameterString)
from ..core.compatibility import MANUFACTURERS, export_manifest
from .safety import local_file_path, validate_output_paths


class ExportLayerAlgorithm(QgsProcessingAlgorithm):
    def name(self):
        return 'export_layer'

    def displayName(self):
        return 'Exportar camada de planejamento'

    def group(self):
        return 'Intercâmbio'

    def groupId(self):
        return 'exchange'

    def createInstance(self):
        return ExportLayerAlgorithm()

    def shortHelpString(self):
        return ('Salva qualquer camada vetorial em uma saída escolhida no QGIS, preservando '
                'geometria, campos e CRS. Use Salvar em arquivo no campo Saída e escolha '
                'GeoPackage, GeoJSON ou Shapefile. Nenhuma outra ferramenta precisa ter sido '
                'executada. Estes são dados geométricos de planejamento; a execução do desligamento '
                'em uma máquina requer conversão e validação específicas do terminal e implemento. '
                'O fabricante é registrado em um manifesto de intercâmbio opcional; selecionar '
                'HORSCH, John Deere, Case IH ou Stara não converte a geometria em um comando nativo. '
                'O identificador de linha documenta controle individual e deve corresponder à '
                'numeração física da plantadeira.')

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterFeatureSource(
            'INPUT', 'Camada vetorial', [QgsProcessing.TypeVectorAnyGeometry]))
        self.addParameter(QgsProcessingParameterEnum(
            'MANUFACTURER', 'Fabricante para o manifesto (formato vetorial neutro)',
            options=list(MANUFACTURERS), defaultValue=0))
        self.addParameter(QgsProcessingParameterString(
            'MONITOR_MODEL', 'Modelo do monitor (opcional)', optional=True))
        self.addParameter(QgsProcessingParameterString(
            'FIRMWARE', 'Firmware do monitor (opcional)', optional=True))
        self.addParameter(QgsProcessingParameterField(
            'ROW_FIELD', 'Campo identificador da linha individual (opcional)',
            parentLayerParameterName='INPUT', optional=True))
        self.addParameter(QgsProcessingParameterFeatureSink('OUTPUT', 'Camada exportada'))
        self.addParameter(QgsProcessingParameterFileDestination(
            'MANIFEST', 'Manifesto de intercâmbio (opcional)', 'JSON (*.json)', optional=True))

    def processAlgorithm(self, parameters, context, feedback):
        if feedback.isCanceled():
            raise QgsProcessingException('Exportação cancelada.')
        validate_output_paths(self, parameters, context, inputs=('INPUT',), outputs=('OUTPUT', 'MANIFEST'))
        source = self.parameterAsSource(parameters, 'INPUT', context)
        if source is None:
            raise QgsProcessingException(self.invalidSourceError(parameters, 'INPUT'))
        target = self.parameterAsEnum(parameters, 'MANUFACTURER', context)
        if not 0 <= target < len(MANUFACTURERS):
            raise QgsProcessingException('Fabricante de destino inválido.')
        row_field = self.parameterAsString(parameters, 'ROW_FIELD', context)
        if row_field and source.fields().indexFromName(row_field) < 0:
            raise QgsProcessingException('O campo identificador da linha não existe na entrada.')
        destination_path = local_file_path(self.parameterAsOutputLayer(parameters, 'OUTPUT', context))
        if row_field and destination_path and Path(destination_path).suffix.lower() == '.shp':
            prefix = row_field[:10].casefold()
            collisions = [field.name() for field in source.fields()
                          if field.name()[:10].casefold() == prefix]
            if len(row_field.encode('utf-8')) > 10 or len(collisions) > 1:
                raise QgsProcessingException(
                    'O identificador da linha seria abreviado ou renomeado no Shapefile. '
                    'Use GeoPackage/GeoJSON ou renomeie o campo para até 10 caracteres sem colisões.')
        # A neutral export copies every feature, including invalid geometry, rather than
        # silently dropping records according to a project-wide Processing setting.
        source.setInvalidGeometryCheck(Qgis.InvalidGeometryCheck.NoCheck)
        sink, destination = self.parameterAsSink(parameters, 'OUTPUT', context,
                                                source.fields(), source.wkbType(), source.sourceCrs())
        if sink is None:
            raise QgsProcessingException(self.invalidSinkError(parameters, 'OUTPUT'))
        count = source.featureCount()
        exported_count = 0
        for index, feature in enumerate(source.getFeatures()):
            if feedback.isCanceled():
                raise QgsProcessingException('Exportação cancelada; a saída pode estar incompleta.')
            if not sink.addFeature(feature, QgsFeatureSink.FastInsert):
                raise QgsProcessingException('Não foi possível gravar uma feição na saída.')
            exported_count += 1
            if count > 0:
                feedback.setProgress(100 * (index + 1) / count)
        if feedback.isCanceled():
            raise QgsProcessingException('Exportação cancelada; a saída pode estar incompleta.')
        if not sink.flushBuffer():
            raise QgsProcessingException('Não foi possível concluir a gravação da camada exportada.')
        outputs = {'OUTPUT': destination}
        manifest_path = self.parameterAsFileOutput(parameters, 'MANIFEST', context)
        if manifest_path:
            report = export_manifest(
                MANUFACTURERS[target], self.parameterAsString(parameters, 'MONITOR_MODEL', context),
                self.parameterAsString(parameters, 'FIRMWARE', context), row_field, exported_count)
            try:
                Path(manifest_path).write_text(json.dumps(report, ensure_ascii=False, indent=2),
                                               encoding='utf-8')
            except OSError as error:
                raise QgsProcessingException('Não foi possível gravar o manifesto: ' + str(error)) from error
            outputs['MANIFEST'] = manifest_path
        return outputs
