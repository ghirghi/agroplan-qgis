"""DTM construction, independent elevation sampling and terrain diagnostics."""
import math
from pathlib import Path

import numpy as np
from osgeo import gdal
from qgis.PyQt.QtCore import QMetaType
from qgis.core import (Qgis, QgsCoordinateTransform, QgsFeature, QgsFeatureSink, QgsField, QgsFields,
                       QgsGeometry, QgsPointXY, QgsProcessingException, QgsProcessingOutputNumber,
                       QgsProcessingParameterEnum, QgsProcessingParameterExtent,
                       QgsProcessingParameterFeatureSink, QgsProcessingParameterFeatureSource,
                       QgsProcessingParameterField, QgsProcessingParameterNumber,
                       QgsProcessingParameterRasterDestination, QgsProcessingUtils,
                       QgsRectangle, QgsVariantUtils, QgsVectorLayer, QgsWkbTypes)
from .terrain import (TerrainAlgorithm, check_canceled, positive_number, require_metric_crs,
                      run_child, sample_elevation)
from .geometry import area_from_source
from .hydrology import grass_algorithm
from .safety import validate_output_paths
from .publication import transactional_outputs

MAX_CELLS = 20_000_000
MAX_VERTICES = 1_000_000
MAX_POINTS = 500_000


def height_value(feature, vertex, field):
    try:
        value = feature[field] if field else vertex.z()
        if QgsVariantUtils.isNull(value):
            raise ValueError('cota ausente')
        value = float(value)
        if not math.isfinite(value):
            raise ValueError('cota não finita')
        return value
    except (ValueError, TypeError, KeyError) as error:
        raise QgsProcessingException('Feição {}: informe uma cota válida no campo Z ou na geometria 3D.'.format(
            feature.id())) from error


def field_exists(source, name):
    if name and source.fields().indexFromName(name) < 0:
        raise QgsProcessingException('O campo de altitude não existe na camada: ' + name)


def grid_size(extent, resolution):
    if (extent.isEmpty() or not all(math.isfinite(value) for value in
            (extent.xMinimum(), extent.yMinimum(), extent.xMaximum(), extent.yMaximum()))):
        raise QgsProcessingException('A extensão precisa ter largura e altura positivas e finitas.')
    columns = math.ceil(extent.width() / resolution)
    rows = math.ceil(extent.height() / resolution)
    if columns * rows > MAX_CELLS:
        raise QgsProcessingException('A saída excederia 20 milhões de células. Aumente a resolução ou reduza a extensão.')
    return columns, rows


def optional_area(algorithm, parameters, context, feedback, crs):
    source = algorithm.parameterAsSource(parameters, 'MASK', context)
    if source is None:
        return None
    return area_from_source(source, crs, context, feedback)


def mask_layer(geometry, crs, context):
    layer = QgsVectorLayer('MultiPolygon?crs=' + crs.authid(), 'Máscara temporária', 'memory')
    if not crs.authid():
        layer.setCrs(crs)
    feature = QgsFeature()
    shape = QgsGeometry(geometry)
    shape.convertToMultiType()
    feature.setGeometry(shape)
    if not layer.dataProvider().addFeatures([feature])[0]:
        raise QgsProcessingException('Falha ao preparar a máscara de recorte.')
    layer.updateExtents()
    context.temporaryLayerStore().addMapLayer(layer)
    return layer


def extra_fields(source_fields, definitions):
    fields = QgsFields()
    used = set()
    for original in source_fields:
        field = QgsField(original)
        base = 'src_fid' if field.name().casefold() == 'fid' else field.name()
        name, index = base, 2
        while name.casefold() in used:
            name = '{}_{}'.format(base, index)
            index += 1
        field.setName(name)
        fields.append(field)
        used.add(name.casefold())
    for name, field_type in definitions:
        candidate, index = name, 2
        while candidate.casefold() in used:
            candidate = '{}_{}'.format(name, index)
            index += 1
        fields.append(QgsField(candidate, field_type))
        used.add(candidate.casefold())
    return fields


def finish_sink(sink, feedback):
    check_canceled(feedback)
    if not sink.flushBuffer():
        raise QgsProcessingException('Não foi possível concluir a gravação da saída.')


def require_usable_raster(path, feedback):
    dataset = gdal.Open(path)
    if dataset is None:
        raise QgsProcessingException('A ferramenta não produziu um raster válido.')
    if dataset.RasterXSize * dataset.RasterYSize > MAX_CELLS:
        raise QgsProcessingException('A saída excede o limite de células.')
    band = dataset.GetRasterBand(1)
    nodata = band.GetNoDataValue()
    usable = False
    for row in range(0, dataset.RasterYSize, 128):
        check_canceled(feedback)
        values = band.ReadAsArray(0, row, dataset.RasterXSize, min(128, dataset.RasterYSize - row))
        valid = np.isfinite(values)
        if nodata is not None:
            valid &= values != nodata
        if np.any(valid):
            usable = True
            break
    band = dataset = None
    if not usable:
        raise QgsProcessingException('O MDT ficou inteiramente sem dados. Confira o apoio, a classe e a extensão.')


def apply_mask_preserving_grid(source_path, area, crs, destination, context, feedback):
    mask = mask_layer(area, crs, context)
    cutline = QgsProcessingUtils.generateTempFilename('mask.geojson')
    run_child('native:savefeatures', {'INPUT': mask, 'OUTPUT': cutline}, context, feedback)
    dataset = gdal.Open(source_path)
    transform = dataset.GetGeoTransform()
    width, height = dataset.RasterXSize, dataset.RasterYSize
    bounds = (transform[0], transform[3] + height * transform[5],
              transform[0] + width * transform[1], transform[3])
    projection = dataset.GetProjection()
    dataset = None
    check_canceled(feedback)
    result = gdal.Warp(destination, source_path, format='GTiff', outputBounds=bounds,
        width=width, height=height, dstSRS=projection, cutlineDSName=cutline,
        dstNodata=-9999, outputType=gdal.GDT_Float32, resampleAlg='near',
        callback=lambda percent, message, data: 0 if feedback.isCanceled() else 1)
    if result is None:
        check_canceled(feedback)
        raise QgsProcessingException('Não foi possível aplicar a máscara do MDT.')
    result = None
    check_canceled(feedback)


class GenerateDtmAlgorithm(TerrainAlgorithm):
    algorithm_id = 'generate_dtm'
    title = 'Gerar MDT de pontos ou curvas'
    group_id = 'topography'
    group_title = 'Preparação topográfica'

    def shortHelpString(self):
        return ('Interpola pontos ou curvas com TIN linear/cúbico ou IDW. Escolha um campo de altitude '
                'ou deixe-o vazio para usar Z da geometria 3D. SRC e altitudes devem usar metros. '
                'Linhas de quebra opcionais entram no TIN; IDW usa apenas os dados principais. '
                'Máscara e extensão são opcionais. Os pontos externos à máscara continuam apoiando '
                'a interpolação; o recorte ocorre ao final, respeitando ilhas. Fora do suporte TIN '
                'pode haver NoData. Pixels pequenos não aumentam a precisão do levantamento.')

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterFeatureSource('INPUT', 'Pontos ou curvas com altitude',
            [Qgis.ProcessingSourceType.VectorPoint, Qgis.ProcessingSourceType.VectorLine]))
        self.addParameter(QgsProcessingParameterField('Z_FIELD', 'Campo Z (vazio = geometria 3D)',
            parentLayerParameterName='INPUT', optional=True))
        self.addParameter(QgsProcessingParameterEnum('METHOD', 'Interpolação',
            ['TIN linear', 'TIN cúbico', 'IDW'], defaultValue=0))
        self.addParameter(QgsProcessingParameterNumber('RESOLUTION', 'Tamanho da célula (m)',
            defaultValue=1.0, minValue=0))
        self.addParameter(QgsProcessingParameterNumber('POWER', 'Potência do IDW', defaultValue=2.0,
            minValue=.1, maxValue=10))
        self.addParameter(QgsProcessingParameterFeatureSource('BREAKLINES', 'Linhas de quebra (opcional)',
            [Qgis.ProcessingSourceType.VectorLine], optional=True))
        self.addParameter(QgsProcessingParameterField('BREAK_Z_FIELD', 'Campo Z das linhas de quebra',
            parentLayerParameterName='BREAKLINES', optional=True))
        self.addParameter(QgsProcessingParameterFeatureSource('MASK', 'Polígono de recorte (opcional)',
            [Qgis.ProcessingSourceType.VectorPolygon], optional=True))
        self.addParameter(QgsProcessingParameterExtent('EXTENT', 'Extensão (opcional)', optional=True))
        self.addParameter(QgsProcessingParameterRasterDestination('OUTPUT', 'MDT'))

    def prepare_layer(self, source, field, crs, context, feedback):
        if not source.sourceCrs().isValid():
            raise QgsProcessingException('Cada camada de apoio, incluindo linhas de quebra, precisa ter SRC válido.')
        source.setInvalidGeometryCheck(Qgis.InvalidGeometryCheck.NoCheck)
        field_exists(source, field)
        layer = QgsVectorLayer(QgsWkbTypes.displayString(source.wkbType()), 'Apoio temporário', 'memory')
        layer.setCrs(crs)
        layer.dataProvider().addAttributes(list(source.fields()))
        layer.updateFields()
        transform = QgsCoordinateTransform(source.sourceCrs(), crs, context.transformContext())
        count = vertices = 0
        for original in source.getFeatures():
            check_canceled(feedback)
            count += 1
            geometry = original.geometry()
            if geometry.isEmpty() or not geometry.isGeosValid():
                raise QgsProcessingException('Geometria vazia ou inválida na feição {}.'.format(original.id()))
            for vertex in geometry.vertices():
                vertices += 1
                if not all(math.isfinite(value) for value in (vertex.x(), vertex.y())):
                    raise QgsProcessingException('Há coordenadas não finitas na entrada.')
                height_value(original, vertex, field)
            if count > 200_000 or vertices > MAX_VERTICES:
                raise QgsProcessingException('Apoio excede 200 mil feições ou um milhão de vértices. Reduza os pontos.')
            if geometry.transform(transform) != Qgis.GeometryOperationResult.Success:
                raise QgsProcessingException('Falha ao transformar o apoio para o SRC do MDT.')
            feature = QgsFeature(layer.fields())
            feature.setAttributes(original.attributes())
            feature.setGeometry(geometry)
            if not layer.dataProvider().addFeatures([feature])[0]:
                raise QgsProcessingException('Falha ao preparar o apoio da interpolação.')
        if not count:
            raise QgsProcessingException('Não há feições de apoio selecionadas.')
        layer.updateExtents()
        context.temporaryLayerStore().addMapLayer(layer)
        return layer, vertices

    @transactional_outputs('OUTPUT', inputs=('INPUT', 'BREAKLINES', 'MASK'))
    def processAlgorithm(self, parameters, context, feedback):
        check_canceled(feedback)
        validate_output_paths(self, parameters, context, inputs=('INPUT', 'BREAKLINES', 'MASK'), outputs=('OUTPUT',))
        source = self.parameterAsSource(parameters, 'INPUT', context)
        if source is None:
            raise QgsProcessingException('Selecione uma camada de apoio.')
        require_metric_crs(source.sourceCrs(), 'O apoio')
        crs = source.sourceCrs()
        resolution = positive_number(self.parameterAsDouble(parameters, 'RESOLUTION', context), 'Resolução')
        method = self.parameterAsEnum(parameters, 'METHOD', context)
        if method not in (0, 1, 2):
            raise QgsProcessingException('Método de interpolação inválido.')
        field = self.parameterAsString(parameters, 'Z_FIELD', context)
        layer, vertices = self.prepare_layer(source, field, crs, context, feedback)
        area = optional_area(self, parameters, context, feedback, crs)
        extent_value = parameters.get('EXTENT')
        if not QgsVariantUtils.isNull(extent_value) and extent_value != '':
            extent = self.parameterAsExtent(parameters, 'EXTENT', context, crs)
        else:
            extent = area.boundingBox() if area is not None else layer.extent()
        columns, rows = grid_size(extent, resolution)
        extent = QgsRectangle(extent.xMinimum(), extent.yMaximum() - rows * resolution,
                              extent.xMinimum() + columns * resolution, extent.yMaximum())
        if method == 2 and columns * rows * vertices > 200_000_000:
            raise QgsProcessingException('O custo do IDW excede o limite. Reduza pontos, extensão ou resolução.')
        from qgis.analysis import QgsInterpolator
        value_source = QgsInterpolator.ValueSource.Attribute if field else QgsInterpolator.ValueSource.Z
        source_type = (QgsInterpolator.SourceType.Points if QgsWkbTypes.geometryType(source.wkbType()) == Qgis.GeometryType.Point
                       else QgsInterpolator.SourceType.StructureLines)
        data = ['{}::~::{}::~::{}::~::{}'.format(layer.id(), int(value_source),
                layer.fields().indexFromName(field), int(source_type))]
        breaks = self.parameterAsSource(parameters, 'BREAKLINES', context)
        if breaks is not None:
            if method == 2:
                raise QgsProcessingException('Linhas de quebra são suportadas pelos métodos TIN. Escolha TIN ou retire-as.')
            break_field = self.parameterAsString(parameters, 'BREAK_Z_FIELD', context)
            break_layer, _ = self.prepare_layer(breaks, break_field, crs, context, feedback)
            source_kind = QgsInterpolator.ValueSource.Attribute if break_field else QgsInterpolator.ValueSource.Z
            data.append('{}::~::{}::~::{}::~::{}'.format(break_layer.id(), int(source_kind),
                break_layer.fields().indexFromName(break_field), int(QgsInterpolator.SourceType.BreakLines)))
        destination = self.parameterAsOutputLayer(parameters, 'OUTPUT', context)
        raw = QgsProcessingUtils.generateTempFilename('interpolated.tif') if area is not None else destination
        options = {'INTERPOLATION_DATA': '::|::'.join(data), 'EXTENT': extent, 'PIXEL_SIZE': resolution,
                   'COLUMNS': columns, 'ROWS': rows, 'OUTPUT': raw}
        if method == 2:
            options['DISTANCE_COEFFICIENT'] = positive_number(self.parameterAsDouble(parameters, 'POWER', context), 'Potência')
            run_child('qgis:idwinterpolation', options, context, feedback)
        else:
            options['METHOD'] = method
            run_child('qgis:tininterpolation', options, context, feedback)
        if area is not None:
            apply_mask_preserving_grid(raw, area, crs, destination, context, feedback)
        check_canceled(feedback)
        if not Path(destination).is_file():
            raise QgsProcessingException('O interpolador não gerou um arquivo de terreno válido.')
        require_usable_raster(destination, feedback)
        feedback.setProgress(100)
        return {'OUTPUT': destination}


class SampleElevationAlgorithm(TerrainAlgorithm):
    algorithm_id = 'sample_elevations'
    title = 'Extrair cotas em pontos ou grade'
    group_id = 'topography'
    group_title = 'Preparação topográfica'

    def shortHelpString(self):
        return ('Amostra o MDT em pontos externos. Sem pontos, cria uma grade com espaçamento em metros, '
                'opcionalmente restrita por polígono. Mantém pontos sem cobertura com elev_m vazio e valid_z falso. '
                'A amostragem usa a célula do raster; perfis de linhas estão na ferramenta Perfil longitudinal.')

    def initAlgorithm(self, config=None):
        self.add_dem_parameter()
        self.addParameter(QgsProcessingParameterFeatureSource('POINTS', 'Pontos (opcional)',
            [Qgis.ProcessingSourceType.VectorPoint], optional=True))
        self.addParameter(QgsProcessingParameterNumber('GRID_SPACING', 'Espaçamento da grade (m)',
            defaultValue=10, minValue=0))
        self.addParameter(QgsProcessingParameterFeatureSource('MASK', 'Máscara opcional',
            [Qgis.ProcessingSourceType.VectorPolygon], optional=True))
        self.addParameter(QgsProcessingParameterFeatureSink('OUTPUT', 'Pontos com cotas',
            Qgis.ProcessingSourceType.VectorPoint))

    def observations(self, parameters, context, feedback, dem):
        source = self.parameterAsSource(parameters, 'POINTS', context)
        area = optional_area(self, parameters, context, feedback, dem.crs())
        if source is not None:
            source.setInvalidGeometryCheck(Qgis.InvalidGeometryCheck.NoCheck)
            if not source.sourceCrs().isValid():
                raise QgsProcessingException('Os pontos precisam ter SRC definido.')
            transform = QgsCoordinateTransform(source.sourceCrs(), dem.crs(), context.transformContext())
            count = 0
            for feature in source.getFeatures():
                geometry = feature.geometry()
                if geometry.isEmpty() or not geometry.isGeosValid():
                    raise QgsProcessingException('Ponto vazio ou inválido: {}.'.format(feature.id()))
                for part, vertex in enumerate(geometry.vertices(), 1):
                    check_canceled(feedback)
                    count += 1
                    if count > MAX_POINTS:
                        raise QgsProcessingException('Limite de 500 mil pontos excedido.')
                    point = transform.transform(QgsPointXY(vertex))
                    if not all(math.isfinite(value) for value in (point.x(), point.y())):
                        raise QgsProcessingException('Há coordenadas não finitas nos pontos.')
                    if area is None or area.intersects(QgsGeometry.fromPointXY(point)):
                        yield feature, part, point
        else:
            spacing = positive_number(self.parameterAsDouble(parameters, 'GRID_SPACING', context), 'Espaçamento')
            extent = dem.extent() if area is None else area.boundingBox()
            nx, ny = grid_size(extent, spacing)
            if nx * ny > MAX_POINTS:
                raise QgsProcessingException('A grade excede 500 mil pontos. Aumente o espaçamento.')
            for row in range(ny):
                for column in range(nx):
                    check_canceled(feedback)
                    point = QgsPointXY(extent.xMinimum() + (column + .5) * spacing,
                                       extent.yMaximum() - (row + .5) * spacing)
                    if area is None or area.intersects(QgsGeometry.fromPointXY(point)):
                        yield None, row * nx + column + 1, point

    def processAlgorithm(self, parameters, context, feedback):
        validate_output_paths(self, parameters, context, inputs=('DEM', 'POINTS', 'MASK'), outputs=('OUTPUT',))
        dem, band = self.read_dem(parameters, context)
        source = self.parameterAsSource(parameters, 'POINTS', context)
        fields = extra_fields(source.fields() if source is not None else QgsFields(), (
            ('source_fid', QMetaType.Type.LongLong), ('part_no', QMetaType.Type.Int),
            ('elev_m', QMetaType.Type.Double), ('valid_z', QMetaType.Type.Bool)))
        sink, destination = self.parameterAsSink(parameters, 'OUTPUT', context, fields, Qgis.WkbType.Point, dem.crs())
        if sink is None:
            raise QgsProcessingException(self.invalidSinkError(parameters, 'OUTPUT'))
        for original, part, point in self.observations(parameters, context, feedback, dem):
            value = sample_elevation(dem.dataProvider(), point, band)
            feature = QgsFeature(fields)
            feature.setGeometry(QgsGeometry.fromPointXY(point))
            feature.setAttributes((original.attributes() if original is not None else []) +
                                  [original.id() if original is not None else None, part, value, value is not None])
            if not sink.addFeature(feature, QgsFeatureSink.FastInsert):
                raise QgsProcessingException('Falha ao gravar as cotas.')
        finish_sink(sink, feedback)
        return {'OUTPUT': destination}


class TerrainAccuracyAlgorithm(TerrainAlgorithm):
    algorithm_id = 'terrain_accuracy'
    title = 'Verificar precisão do MDT'
    group_id = 'topography'
    group_title = 'Preparação topográfica'

    def shortHelpString(self):
        return ('Compara cotas de controle independentes com o MDT. Erro = MDT menos controle; '
                'viés, MAE, RMSE e máximo absoluto usam apenas pontos com cobertura válida. '
                'Pontos usados na interpolação não constituem validação independente. '
                'Escolha campo Z ou geometria 3D; altitudes e referência vertical devem ser coerentes.')

    def initAlgorithm(self, config=None):
        self.add_dem_parameter()
        self.addParameter(QgsProcessingParameterFeatureSource('POINTS', 'Pontos de controle independentes',
            [Qgis.ProcessingSourceType.VectorPoint]))
        self.addParameter(QgsProcessingParameterField('Z_FIELD', 'Campo Z (vazio = geometria 3D)',
            parentLayerParameterName='POINTS', optional=True))
        self.addParameter(QgsProcessingParameterFeatureSink('OUTPUT', 'Controles e erros'))
        self.addParameter(QgsProcessingParameterFeatureSink('SUMMARY', 'Resumo da precisão'))

    def processAlgorithm(self, parameters, context, feedback):
        validate_output_paths(self, parameters, context, inputs=('DEM', 'POINTS'), outputs=('OUTPUT', 'SUMMARY'))
        dem, band = self.read_dem(parameters, context)
        source = self.parameterAsSource(parameters, 'POINTS', context)
        if source is None or not source.sourceCrs().isValid():
            raise QgsProcessingException('Selecione pontos de controle com SRC definido.')
        source.setInvalidGeometryCheck(Qgis.InvalidGeometryCheck.NoCheck)
        field = self.parameterAsString(parameters, 'Z_FIELD', context)
        field_exists(source, field)
        fields = extra_fields(source.fields(), (('control_m', QMetaType.Type.Double),
            ('dem_m', QMetaType.Type.Double), ('error_m', QMetaType.Type.Double), ('valid_z', QMetaType.Type.Bool)))
        sink, destination = self.parameterAsSink(parameters, 'OUTPUT', context, fields, Qgis.WkbType.Point, dem.crs())
        if sink is None:
            raise QgsProcessingException(self.invalidSinkError(parameters, 'OUTPUT'))
        transform = QgsCoordinateTransform(source.sourceCrs(), dem.crs(), context.transformContext())
        errors, missing, count = [], 0, 0
        for original in source.getFeatures():
            geometry = original.geometry()
            if geometry.isEmpty() or not geometry.isGeosValid():
                raise QgsProcessingException('Controle vazio ou inválido: {}.'.format(original.id()))
            for vertex in geometry.vertices():
                check_canceled(feedback)
                count += 1
                if count > MAX_POINTS:
                    raise QgsProcessingException('Limite de 500 mil controles excedido.')
                control = height_value(original, vertex, field)
                point = transform.transform(QgsPointXY(vertex))
                value = sample_elevation(dem.dataProvider(), point, band)
                error = None if value is None else value - control
                if error is None:
                    missing += 1
                else:
                    errors.append(error)
                feature = QgsFeature(fields)
                feature.setGeometry(QgsGeometry.fromPointXY(point))
                feature.setAttributes(original.attributes() + [control, value, error, value is not None])
                if not sink.addFeature(feature, QgsFeatureSink.FastInsert):
                    raise QgsProcessingException('Falha ao gravar os erros de controle.')
        if not count:
            raise QgsProcessingException('Não há pontos de controle para avaliar.')
        finish_sink(sink, feedback)
        metrics = [len(errors), missing]
        if errors:
            metrics += [math.fsum(errors) / len(errors), math.fsum(abs(v) for v in errors) / len(errors),
                        math.sqrt(math.fsum(v * v for v in errors) / len(errors)), max(abs(v) for v in errors)]
        else:
            metrics += [None] * 4
            feedback.pushWarning('Nenhum controle tem cobertura válida no MDT.')
        fields = QgsFields()
        for name in ('n_valid', 'n_nodata', 'bias_m', 'mae_m', 'rmse_m', 'max_abs_m'):
            fields.append(QgsField(name, QMetaType.Type.Int if name.startswith('n_') else QMetaType.Type.Double))
        summary, summary_id = self.parameterAsSink(parameters, 'SUMMARY', context, fields, Qgis.WkbType.NoGeometry)
        if summary is None:
            raise QgsProcessingException(self.invalidSinkError(parameters, 'SUMMARY'))
        feature = QgsFeature(fields)
        feature.setAttributes(metrics)
        if not summary.addFeature(feature, QgsFeatureSink.FastInsert):
            raise QgsProcessingException('Falha ao gravar o resumo.')
        finish_sink(summary, feedback)
        return {'OUTPUT': destination, 'SUMMARY': summary_id}


class PrepareHydrologyAlgorithm(TerrainAlgorithm):
    algorithm_id = 'prepare_hydrology'
    title = 'Preparar cópia do MDT para hidrologia'
    group_id = 'hydrology'
    group_title = 'Hidrologia'

    def shortHelpString(self):
        return ('Usa r.fill.dir do GRASS para gerar uma cópia condicionada e a profundidade das '
                'depressões preenchidas (condicionado menos original). O terreno original é preservado. '
                'Depressões reais devem ser revisadas antes de adotar o tratamento; algumas áreas '
                'problemáticas podem persistir e são devolvidas para inspeção. Não representa '
                'retenção efetiva de chuva nem substitui as cotas originais em estudos de armazenamento.')

    def initAlgorithm(self, config=None):
        self.add_dem_parameter(band=False)
        for key, label in (('CONDITIONED', 'MDT condicionado (cópia)'), ('DEPRESSIONS', 'Profundidade alterada (m)')):
            self.addParameter(QgsProcessingParameterRasterDestination(key, label))
        for key, label in (('DIRECTION', 'Direção de fluxo (opcional)'), ('PROBLEM_AREAS', 'Áreas problemáticas (opcional)')):
            self.addParameter(QgsProcessingParameterRasterDestination(key, label, optional=True, createByDefault=False))
        self.addOutput(QgsProcessingOutputNumber('ALTERED_CELLS', 'Células alteradas'))

    @transactional_outputs('CONDITIONED', 'DEPRESSIONS', 'DIRECTION', 'PROBLEM_AREAS', inputs=('DEM',))
    def processAlgorithm(self, parameters, context, feedback):
        validate_output_paths(self, parameters, context, inputs=('DEM',),
                              outputs=('CONDITIONED', 'DEPRESSIONS', 'DIRECTION', 'PROBLEM_AREAS'))
        dem, _ = self.read_dem(parameters, context, single_band=True)
        grid_size(dem.extent(), min(dem.rasterUnitsPerPixelX(), dem.rasterUnitsPerPixelY()))
        if not math.isclose(dem.rasterUnitsPerPixelX(), dem.rasterUnitsPerPixelY(), rel_tol=1e-8):
            raise QgsProcessingException('O GRASS requer pixels quadrados nesta ferramenta.')
        conditioned = self.parameterAsOutputLayer(parameters, 'CONDITIONED', context)
        options = {'input': dem, 'format': 0, 'output': conditioned,
                   'direction': self.parameterAsOutputLayer(parameters, 'DIRECTION', context) or
                       QgsProcessingUtils.generateTempFilename('direction.tif'),
                   'areas': self.parameterAsOutputLayer(parameters, 'PROBLEM_AREAS', context) or
                       QgsProcessingUtils.generateTempFilename('problem_areas.tif'),
                   'GRASS_REGION_CELLSIZE_PARAMETER': dem.rasterUnitsPerPixelX()}
        backend = grass_algorithm('r.fill.dir', options)
        result = run_child(backend, options, context, feedback)
        destination = self.parameterAsOutputLayer(parameters, 'DEPRESSIONS', context)
        original, modified = gdal.Open(dem.source()), gdal.Open(result['output'])
        if original is None or modified is None or (original.RasterXSize, original.RasterYSize) != (
                modified.RasterXSize, modified.RasterYSize):
            raise QgsProcessingException('A grade condicionada diverge do MDT original.')
        if any(not math.isclose(left, right, abs_tol=1e-7, rel_tol=1e-10)
               for left, right in zip(original.GetGeoTransform(), modified.GetGeoTransform())):
            raise QgsProcessingException('A grade condicionada mudou de origem ou resolução; alinhe o MDT antes de usar GRASS.')
        target = gdal.GetDriverByName('GTiff').Create(destination, original.RasterXSize, original.RasterYSize,
            1, gdal.GDT_Float32, options=['COMPRESS=DEFLATE'])
        target.SetGeoTransform(original.GetGeoTransform())
        target.SetProjection(original.GetProjection())
        output_band = target.GetRasterBand(1)
        output_band.SetNoDataValue(-9999)
        count = 0
        for row in range(0, original.RasterYSize, 128):
            check_canceled(feedback)
            height = min(128, original.RasterYSize - row)
            left = original.GetRasterBand(1).ReadAsArray(0, row, original.RasterXSize, height).astype(float)
            right = modified.GetRasterBand(1).ReadAsArray(0, row, original.RasterXSize, height).astype(float)
            valid = np.isfinite(left) & np.isfinite(right)
            for dataset, values in ((original, left), (modified, right)):
                nodata = dataset.GetRasterBand(1).GetNoDataValue()
                if nodata is not None:
                    valid &= values != nodata
            difference = np.maximum(right - left, 0)
            count += int(np.count_nonzero(valid & (difference > 1e-8)))
            output_band.WriteArray(np.where(valid, difference, -9999), 0, row)
        output_band = target = original = modified = None
        check_canceled(feedback)
        outputs = {'CONDITIONED': result['output'], 'DEPRESSIONS': destination, 'ALTERED_CELLS': count}
        if parameters.get('DIRECTION'):
            outputs['DIRECTION'] = result['direction']
        if parameters.get('PROBLEM_AREAS'):
            outputs['PROBLEM_AREAS'] = result['areas']
        return outputs
