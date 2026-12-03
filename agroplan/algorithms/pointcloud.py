"""Optional PDAL adapters for already-classified ground returns."""
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from qgis.core import (Qgis, QgsApplication, QgsPointCloudLayer, QgsProcessingException,
                       QgsProcessingParameterFeatureSource, QgsProcessingParameterNumber,
                       QgsProcessingParameterPointCloudDestination, QgsProcessingParameterPointCloudLayer,
                       QgsProcessingParameterRasterDestination, QgsProcessingUtils, QgsRasterLayer, QgsGeometry)
from .terrain import TerrainAlgorithm, check_canceled, positive_number, require_metric_crs, run_child
from .surfaces import grid_size, optional_area, mask_layer, require_usable_raster
from .safety import validate_output_paths
from .publication import transactional_outputs


def require_pdal(name):
    if QgsApplication.processingRegistry().algorithmById(name) is None:
        raise QgsProcessingException('Esta ferramenta requer o provedor PDAL ativo e seus executáveis '
                                     'na instalação do QGIS. As outras ferramentas continuam disponíveis.')


def open_cloud(path):
    options = QgsPointCloudLayer.LayerOptions()
    options.skipIndexGeneration = True
    return QgsPointCloudLayer(path, 'Nuvem processada', 'pdal', options)


class CloudAlgorithm(TerrainAlgorithm):
    group_id = 'point_clouds'
    group_title = 'Nuvens de pontos'

    def add_cloud(self):
        self.addParameter(QgsProcessingParameterPointCloudLayer('INPUT', 'Nuvem LAS/LAZ classificada'))
        self.addParameter(QgsProcessingParameterNumber('CLASSIFICATION', 'Classe de solo existente',
            Qgis.ProcessingNumberParameterType.Integer, defaultValue=2, minValue=0, maxValue=255))

    def read_cloud(self, parameters, context):
        layer = self.parameterAsPointCloudLayer(parameters, 'INPUT', context)
        if layer is None or not layer.isValid():
            raise QgsProcessingException('Selecione uma nuvem LAS/LAZ válida.')
        require_metric_crs(layer.crs(), 'A nuvem')
        if not 0 < layer.pointCount() <= 30_000_000:
            raise QgsProcessingException('A nuvem está vazia ou excede 30 milhões de pontos; use um recorte.')
        classification = self.parameterAsInt(parameters, 'CLASSIFICATION', context)
        if not 0 <= classification <= 255:
            raise QgsProcessingException('A classe LAS deve estar entre 0 e 255.')
        return layer, 'Classification = {}'.format(classification)


class ExtractGroundPointsAlgorithm(CloudAlgorithm):
    algorithm_id = 'extract_ground_points'
    title = 'Extrair pontos classificados como solo (LAS/LAZ)'

    def shortHelpString(self):
        return ('Filtra uma classe LAS já existente, por padrão 2 (solo), via PDAL. '
                'Não executa uma nova classificação de vegetação/solo. Mantém a nuvem original '
                'e gera outro LAS/LAZ. SRC projetado em metros e classificação coerente são necessários.')

    def initAlgorithm(self, config=None):
        self.add_cloud()
        self.addParameter(QgsProcessingParameterPointCloudDestination('OUTPUT', 'Pontos de solo'))

    @transactional_outputs('OUTPUT', inputs=('INPUT',), extensions=('.las', '.laz'))
    def processAlgorithm(self, parameters, context, feedback):
        check_canceled(feedback)
        require_pdal('pdal:filter')
        validate_output_paths(self, parameters, context, inputs=('INPUT',), outputs=('OUTPUT',))
        layer, expression = self.read_cloud(parameters, context)
        output = self.parameterAsOutputLayer(parameters, 'OUTPUT', context)
        suffix = '.copc.laz' if output.lower().endswith('.copc.laz') else Path(output).suffix
        # PDAL LAS writers reserve '#' for per-view filename templates. A QGIS profile
        # cache avoids forwarding such characters from a caller's output/temp path.
        cache = Path(QgsApplication.qgisSettingsDirPath()) / 'agroplan-processing'
        if '#' in str(cache):
            raise QgsProcessingException('O diretório temporário do perfil QGIS contém #, reservado pelo PDAL. '
                                         'Use um perfil com caminho sem esse caractere para exportar LAS/LAZ.')
        cache.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix='ground-', dir=str(cache)) as temporary:
            raw = str(Path(temporary) / ('ground' + suffix))
            result = run_child('pdal:filter', {'INPUT': layer, 'FILTER_EXPRESSION': expression,
                                             'OUTPUT': raw}, context, feedback)
            processed = open_cloud(result['OUTPUT'])
            if not processed.isValid() or processed.pointCount() == 0:
                raise QgsProcessingException('Nenhum ponto válido foi encontrado na classe selecionada.')
            processed = None
            check_canceled(feedback)
            shutil.copyfile(result['OUTPUT'], output)
        return {'OUTPUT': output}


class DtmFromCloudAlgorithm(CloudAlgorithm):
    algorithm_id = 'dtm_from_cloud'
    title = 'Gerar MDT TIN de solo classificado (LAS/LAZ)'

    def shortHelpString(self):
        return ('Usa PDAL para interpolar TIN apenas da classe de solo selecionada. '
                'A máscara poligonal é opcional e recorta ao final, preservando o apoio de pontos '
                'externos. A extensão completa da nuvem é processada; limite de 20 milhões de células '
                'e 30 milhões de pontos. Não classifica solo automaticamente. Verifique unidades e '
                'referência vertical do levantamento; resolução de saída não equivale a precisão.')

    def initAlgorithm(self, config=None):
        self.add_cloud()
        self.addParameter(QgsProcessingParameterNumber('RESOLUTION', 'Tamanho da célula (m)',
            defaultValue=1, minValue=0))
        self.addParameter(QgsProcessingParameterFeatureSource('MASK', 'Polígono de recorte (opcional)',
            [Qgis.ProcessingSourceType.VectorPolygon], optional=True))
        self.addParameter(QgsProcessingParameterRasterDestination('OUTPUT', 'MDT de solo'))

    @transactional_outputs('OUTPUT', inputs=('INPUT', 'MASK'))
    def processAlgorithm(self, parameters, context, feedback):
        check_canceled(feedback)
        require_pdal('pdal:exportrastertin')
        validate_output_paths(self, parameters, context, inputs=('INPUT', 'MASK'), outputs=('OUTPUT',))
        layer, expression = self.read_cloud(parameters, context)
        resolution = positive_number(self.parameterAsDouble(parameters, 'RESOLUTION', context), 'Resolução')
        grid_size(layer.extent(), resolution)
        area = optional_area(self, parameters, context, feedback, layer.crs())
        if area is not None:
            area = area.intersection(QgsGeometry.fromRect(layer.extent()))
            if area.isEmpty():
                raise QgsProcessingException('A máscara não intersecta a cobertura da nuvem.')
            grid_size(area.boundingBox(), resolution)
        destination = self.parameterAsOutputLayer(parameters, 'OUTPUT', context)
        raw = QgsProcessingUtils.generateTempFilename('cloud_dtm.tif') if area is not None else destination
        result = run_child('pdal:exportrastertin', {'INPUT': layer, 'FILTER_EXPRESSION': expression,
            'RESOLUTION': resolution, 'TILE_SIZE': 1000, 'OUTPUT': raw}, context, feedback)
        if area is not None:
            run_child('gdal:cliprasterbymasklayer', {'INPUT': result['OUTPUT'],
                'MASK': mask_layer(area, layer.crs(), context), 'CROP_TO_CUTLINE': True,
                'KEEP_RESOLUTION': True, 'NODATA': -9999, 'DATA_TYPE': 6, 'OUTPUT': destination}, context, feedback)
        raster = QgsRasterLayer(destination, 'MDT')
        if not Path(destination).is_file() or not raster.isValid():
            raise QgsProcessingException('O PDAL não produziu um MDT válido; confira a classe de solo.')
        raster = None
        require_usable_raster(destination, feedback)
        return {'OUTPUT': destination}
