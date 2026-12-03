"""Independent Processing tools for surveyed topographic points."""

import csv
from collections import Counter
from decimal import Decimal
from math import ceil, hypot, isfinite
from pathlib import Path

from qgis.PyQt.QtCore import QMetaType
from qgis.core import (
    Qgis, QgsFeature, QgsFeatureRequest, QgsFeatureSink, QgsField, QgsFields, QgsGeometry,
    QgsPoint, QgsPointXY, QgsProcessingException, QgsProcessingParameterBoolean,
    QgsProcessingParameterCrs, QgsProcessingParameterEnum, QgsProcessingParameterExtent,
    QgsProcessingParameterField, QgsProcessingParameterFile, QgsProcessingParameterString,
    QgsRectangle, QgsSpatialIndex, QgsVariantUtils, QgsWkbTypes,
)

from ..core.point_math import (
    choose_distance, choose_grid, choose_sample, density_grid, elevation_discrepancy, parse_coordinate,
)
from .geometry import (
    GeometryAlgorithm, MAX_OVERLAY_WORK, MAX_SOURCE_VERTICES, POLYGON, VECTOR_POLYGON,
    area_from_source, check_canceled, checked_geometry, geometry_parts, metric_crs, vertex_count,
)
from .safety import validate_output_paths


MAX_POINTS = 250_000
MAX_CELLS = 100_000
MAX_FILE_BYTES = 128 * 1024 ** 2
MAX_NEIGHBORS = 64
MAX_NEIGHBOR_CANDIDATES = 20_000_000
VECTOR_POINT = Qgis.ProcessingSourceType.VectorPoint
TABLE = Qgis.ProcessingSourceType.Vector
DELIMITERS = (',', ';', '\t', None)


def _fields(source_fields, *definitions):
    """Append output fields, keeping any case-insensitively matching source names."""
    fields = QgsFields(source_fields)
    occupied = {name.casefold() for name in source_fields.names()}
    for name, data_type in definitions:
        candidate, suffix = name, 2
        while candidate.casefold() in occupied:
            candidate = f'{name}_{suffix}'
            suffix += 1
        fields.append(QgsField(candidate, data_type))
        occupied.add(candidate.casefold())
    return fields


def _row(fields, attributes, geometry=None):
    feature = QgsFeature(fields)
    feature.setAttributes(attributes)
    if geometry is not None:
        feature.setGeometry(geometry)
    return feature


def _observations(source, feedback):
    if source.featureCount() > MAX_POINTS:
        raise QgsProcessingException('A entrada excede 250.000 pontos. Use uma seleção ou divida os dados.')
    source.setInvalidGeometryCheck(Qgis.InvalidGeometryCheck.NoCheck)
    request = QgsFeatureRequest().setInvalidGeometryCheck(Qgis.InvalidGeometryCheck.NoCheck)
    count = 0
    for count, feature in enumerate(source.getFeatures(request), start=1):
        check_canceled(feedback)
        if count > MAX_POINTS:
            raise QgsProcessingException('A entrada excede 250.000 pontos. Use uma seleção ou divida os dados.')
        geometry = feature.geometry()
        point = geometry.constGet()
        yield feature, point if isinstance(point, QgsPoint) else None
    check_canceled(feedback)
    if not count:
        raise QgsProcessingException('A camada ou seleção não contém pontos.')


def _xy(point):
    if point is not None and isfinite(point.x()) and isfinite(point.y()):
        return point.x(), point.y()
    return None


def _elevation(feature, point, field):
    if field >= 0:
        value = feature[field]
        if QgsVariantUtils.isNull(value):
            return None
        try:
            value = float(value)
        except (TypeError, ValueError, OverflowError):
            return None
    elif point is not None and point.is3D():
        value = point.z()
    else:
        return None
    return value if isfinite(value) else None


def _critical(value, feature_id):
    if QgsVariantUtils.isNull(value):
        return False
    if isinstance(value, (int, float)) and isfinite(value):
        return bool(value)
    if isinstance(value, str):
        text = value.strip().casefold()
        if text in ('1', 'sim', 'true'):
            return True
        if text in ('0', '', 'não', 'nao', 'false'):
            return False
    raise QgsProcessingException(
        f'Feição {feature_id} tem marcação crítica inválida. Use booleano, número ou texto sim/não.'
    )


class PointAlgorithm(GeometryAlgorithm):
    def groupId(self):
        return 'topography_points'

    def group(self):
        return 'Pontos topográficos'

    def add_points(self, *, elevation=True):
        self.add_source('INPUT', 'Camada de pontos', VECTOR_POINT)
        if elevation:
            self.addParameter(QgsProcessingParameterField(
                'Z_FIELD', 'Campo de cota em metros (vazio para Z da geometria)',
                parentLayerParameterName='INPUT', type=QgsProcessingParameterField.Numeric, optional=True,
            ))

    def point_source(self, parameters, context):
        source = self.source(parameters, 'INPUT', context)
        if QgsWkbTypes.flatType(source.wkbType()) != QgsWkbTypes.Point:
            raise QgsProcessingException('Use pontos simples. Converta as multipartes em partes simples antes de continuar.')
        if not source.sourceCrs().isValid():
            raise QgsProcessingException('Defina um SRC válido na camada de pontos.')
        return source

    def field_index(self, parameters, context, source, key, *, numeric=False):
        name = self.parameterAsString(parameters, key, context)
        if not name:
            return -1
        fields = source.fields()
        index = fields.indexFromName(name)
        if index < 0 or (numeric and not fields[index].isNumeric()):
            label = self.parameterDefinition(key).description()
            raise QgsProcessingException(f'Selecione um campo válido em «{label}».')
        return index

    def option(self, parameters, key, context):
        value = self.parameterAsEnum(parameters, key, context)
        definition = self.parameterDefinition(key)
        if not 0 <= value < len(definition.options()):
            raise QgsProcessingException(f'Selecione uma opção válida em «{definition.description()}».')
        return value

    def integer(self, parameters, key, context):
        value = self.number(parameters, key, context)
        if not value.is_integer():
            raise QgsProcessingException(f'Informe um número inteiro em «{self.parameterDefinition(key).description()}».')
        return int(value)

    def write_features(self, parameters, key, context, feedback, fields, wkb_type, crs, features):
        check_canceled(feedback)
        sink, destination = self.parameterAsSink(parameters, key, context, fields, wkb_type, crs)
        label = self.parameterDefinition(key).description()
        if sink is None:
            raise QgsProcessingException(f'Não foi possível criar a saída «{label}».')
        for feature in features:
            check_canceled(feedback)
            if not sink.addFeature(feature, QgsFeatureSink.FastInsert):
                raise QgsProcessingException(f'Falha ao gravar a saída «{label}».')
        if not sink.flushBuffer():
            raise QgsProcessingException(f'Falha ao concluir a gravação de «{label}».')
        check_canceled(feedback)
        return destination


def _coordinate_columns(selectors, header, count):
    indices = []
    for coordinate, name in zip('XYZ', selectors):
        matches = [index for index, label in enumerate(header) if label.strip().casefold() == name.casefold()]
        if len(matches) == 1:
            indices.append(matches[0])
            continue
        if not matches and name.isascii() and name.isdecimal() and len(name) <= 9:
            index = int(name) - 1
            if 0 <= index < count:
                indices.append(index)
                continue
        raise ValueError(f'coluna {coordinate} «{name}» ausente ou ambígua; informe um nome único ou índice de 1 a {count}')
    if len(set(indices)) != 3:
        raise ValueError('selecione três colunas diferentes para X, Y e Z')
    return indices


def _read_xyz(path, selectors, delimiter, decimal, has_header, feedback):
    points = []
    line = 1
    try:
        if path.stat().st_size > MAX_FILE_BYTES:
            raise QgsProcessingException('O arquivo excede 128 MiB. Divida-o em arquivos menores.')
        with path.open(encoding='utf-8-sig', newline='') as file:
            if delimiter is None:
                rows = enumerate((record.split() for record in file), start=1)
            else:
                reader = csv.reader(file, delimiter=delimiter, strict=True)
                rows = ((reader.line_num, record) for record in reader)
            indices = None
            for line, row in rows:
                check_canceled(feedback)
                if not row or (len(row) == 1 and not row[0].strip()):
                    continue
                if indices is None:
                    column_count = len(row)
                    indices = _coordinate_columns(selectors, row if has_header else (), column_count)
                    if has_header:
                        continue
                if len(row) != column_count:
                    raise ValueError(f'esperadas {column_count} colunas, encontradas {len(row)}; confira o separador')
                if len(points) == MAX_POINTS:
                    raise ValueError('a entrada excede 250.000 pontos; divida o arquivo')
                coordinates = []
                for coordinate, index in zip('XYZ', indices):
                    try:
                        coordinates.append(parse_coordinate(row[index], decimal))
                    except ValueError as error:
                        raise ValueError(f'coluna {coordinate} ({index + 1}): {error}') from error
                points.append((*coordinates, line))
    except UnicodeError as error:
        raise QgsProcessingException('Salve o arquivo de coordenadas em UTF-8 e tente novamente.') from error
    except OSError as error:
        raise QgsProcessingException('Não foi possível abrir o arquivo de coordenadas. Confira o caminho.') from error
    except csv.Error as error:
        raise QgsProcessingException(f'Erro na linha {reader.line_num}: confira as aspas e o separador.') from error
    except ValueError as error:
        raise QgsProcessingException(f'Erro na linha {line}: {error}.') from error
    if not points:
        raise QgsProcessingException('O arquivo não contém linhas de coordenadas.')
    return points


class ImportXyzAlgorithm(PointAlgorithm):
    algorithm_id = 'import_xyz'
    title = 'Importar pontos CSV, TXT ou XYZ'

    def shortHelpString(self):
        return (
            'Importa coordenadas de um arquivo UTF-8 e cria pontos 3D no SRC informado, sem reprojeção. '
            'Selecione o separador e marque se há cabeçalho. Identifique as colunas pelo nome no '
            'cabeçalho ou pela posição (1 para a primeira coluna). Informe cotas em metros. '
            'Cada registro da saída inclui X, Y, Z e a linha de origem.'
        )

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterFile(
            'INPUT', 'Arquivo de coordenadas', fileFilter='Coordenadas (*.csv *.txt *.xyz);;Todos os arquivos (*)',
        ))
        self.addParameter(QgsProcessingParameterBoolean('HEADER', 'Primeira linha com nomes de coluna', True))
        self.addParameter(QgsProcessingParameterEnum(
            'DELIMITER', 'Separador de colunas', ['Vírgula', 'Ponto e vírgula', 'Tabulação', 'Espaços'], defaultValue=0,
        ))
        self.addParameter(QgsProcessingParameterEnum('DECIMAL', 'Separador decimal', ['Ponto', 'Vírgula'], defaultValue=0))
        for index, coordinate in enumerate('XYZ', start=1):
            self.addParameter(QgsProcessingParameterString(
                f'{coordinate}_COLUMN', f'Coluna {coordinate} (nome ou posição a partir de 1)', str(index),
            ))
        self.addParameter(QgsProcessingParameterCrs('CRS', 'SRC das coordenadas do arquivo'))
        self.add_output('OUTPUT', 'Pontos 3D importados', VECTOR_POINT)

    def processAlgorithm(self, parameters, context, feedback):
        check_canceled(feedback)
        validate_output_paths(self, parameters, context, inputs=('INPUT',), outputs=('OUTPUT',))
        crs = self.parameterAsCrs(parameters, 'CRS', context)
        if not crs.isValid():
            raise QgsProcessingException('Informe o SRC das coordenadas do arquivo.')
        delimiter = DELIMITERS[self.option(parameters, 'DELIMITER', context)]
        decimal = '.,'[self.option(parameters, 'DECIMAL', context)]
        if delimiter == decimal:
            raise QgsProcessingException('Para decimal com vírgula, escolha outro separador de colunas.')
        path = Path(self.parameterAsFile(parameters, 'INPUT', context))
        selectors = [self.parameterAsString(parameters, f'{axis}_COLUMN', context).strip() for axis in 'XYZ']
        has_header = self.parameterAsBool(parameters, 'HEADER', context)
        points = _read_xyz(path, selectors, delimiter, decimal, has_header, feedback)
        fields = _fields(QgsFields(), ('x', QMetaType.Type.Double), ('y', QMetaType.Type.Double),
                         ('z', QMetaType.Type.Double), ('linha', QMetaType.Type.LongLong))
        features = (_row(fields, [x, y, z, line], QgsGeometry(QgsPoint(x, y, z))) for x, y, z, line in points)
        return {'OUTPUT': self.write_features(parameters, 'OUTPUT', context, feedback, fields,
                                              QgsWkbTypes.PointZ, crs, features)}


class ValidatePointsAlgorithm(PointAlgorithm):
    algorithm_id = 'validate_points'
    title = 'Validar pontos topográficos'

    def shortHelpString(self):
        return (
            'Copia atributos e geometrias e sinaliza XY inválido, cota ausente ou não finita e duplicatas XY exatas. '
            'Sinaliza todos os pontos de cada grupo de duplicatas, inclusive quando as cotas são diferentes. '
            'A tabela registra uma ocorrência por feição e tipo. Use src_fid para associá-la aos pontos conferidos.'
        )

    def initAlgorithm(self, config=None):
        self.add_points()
        self.add_output('OUTPUT', 'Pontos com indicadores de qualidade', VECTOR_POINT)
        self.add_output('ISSUES', 'Tabela de ocorrências', TABLE)

    def processAlgorithm(self, parameters, context, feedback):
        check_canceled(feedback)
        validate_output_paths(self, parameters, context, inputs=('INPUT',), outputs=('OUTPUT', 'ISSUES'))
        source = self.point_source(parameters, context)
        z_field = self.field_index(parameters, context, source, 'Z_FIELD', numeric=True)
        rows, counts = [], Counter()
        for feature, point in _observations(source, feedback):
            xy = _xy(point)
            if xy is not None:
                counts[xy] += 1
            rows.append((feature, xy, _elevation(feature, point, z_field) is None))

        fields = _fields(source.fields(), ('qc_xy', QMetaType.Type.Bool), ('qc_z', QMetaType.Type.Bool),
                         ('qc_dup', QMetaType.Type.Bool), ('qc_ok', QMetaType.Type.Bool),
                         ('src_fid', QMetaType.Type.LongLong))
        issues = _fields(QgsFields(), ('src_fid', QMetaType.Type.LongLong), ('codigo', QMetaType.Type.QString),
                         ('descricao', QMetaType.Type.QString))

        def flagged_points():
            for feature, xy, bad_z in rows:
                flags = [xy is None, bad_z, counts[xy] > 1]
                yield _row(fields, feature.attributes() + flags + [not any(flags), feature.id()], feature.geometry())

        def issue_rows():
            for feature, xy, bad_z in rows:
                check_canceled(feedback)
                if xy is None:
                    yield _row(issues, [feature.id(), 'XY_INVALIDO', 'Coordenadas XY ausentes ou não finitas.'])
                if bad_z:
                    yield _row(issues, [feature.id(), 'Z_INVALIDO', 'Cota ausente ou não finita.'])
                if counts[xy] > 1:
                    yield _row(issues, [feature.id(), 'XY_DUPLICADO', 'Outro ponto ocupa a mesma posição XY.'])

        crs = source.sourceCrs()
        return {
            'OUTPUT': self.write_features(parameters, 'OUTPUT', context, feedback,
                                          fields, source.wkbType(), crs, flagged_points()),
            'ISSUES': self.write_features(parameters, 'ISSUES', context, feedback,
                                          issues, QgsWkbTypes.NoGeometry, crs, issue_rows()),
        }


class ReducePointsAlgorithm(PointAlgorithm):
    algorithm_id = 'reduce_points'
    title = 'Reduzir pontos topográficos'

    def shortHelpString(self):
        return (
            'Preserva a geometria e os atributos dos pontos escolhidos. O campo crítico aceita booleanos, '
            'números (zero mantém desmarcado) ou os textos sim/não, true/false e 1/0. Pontos críticos '
            'permanecem mesmo quando excedem a cota ou estão próximos entre si. Na grade, selecione '
            'o ponto mais perto do centro de cada célula ou os extremos de cota. Na distância mínima, '
            'os demais pontos são considerados pela ordem dos identificadores da origem. Percentual '
            'arredonda para cima. Percentual e quantidade usam a semente para uma seleção repetível.'
        )

    def initAlgorithm(self, config=None):
        self.add_points()
        self.addParameter(QgsProcessingParameterEnum(
            'METHOD', 'Método de redução', ['Grade', 'Distância mínima', 'Percentual', 'Quantidade'], defaultValue=0,
        ))
        self.add_number('DISTANCE', 'Tamanho da célula ou distância mínima (m)', 5.0)
        self.addParameter(QgsProcessingParameterBoolean('GRID_EXTREMES', 'Manter os extremos de cota em cada célula', False))
        self.add_number('PERCENT', 'Percentual desejado (%)', 50.0, maximum=100.0)
        self.add_number('COUNT', 'Quantidade desejada', 1000, minimum=1, maximum=MAX_POINTS, integer=True)
        self.add_number('SEED', 'Semente da seleção aleatória', 0, maximum=2 ** 31 - 1, integer=True)
        self.addParameter(QgsProcessingParameterField(
            'KEEP_FIELD', 'Campo que identifica pontos críticos', parentLayerParameterName='INPUT', optional=True,
        ))
        self.add_output('OUTPUT', 'Pontos reduzidos', VECTOR_POINT)

    def processAlgorithm(self, parameters, context, feedback):
        check_canceled(feedback)
        validate_output_paths(self, parameters, context, inputs=('INPUT',), outputs=('OUTPUT',))
        source = self.point_source(parameters, context)
        method = self.option(parameters, 'METHOD', context)
        distance = None
        if method < 2:
            metric_crs(source)
            distance = self.number(parameters, 'DISTANCE', context, positive=True)
        percentage = self.number(parameters, 'PERCENT', context, positive=True) if method == 2 else None
        count = self.integer(parameters, 'COUNT', context) if method == 3 else None
        seed = self.integer(parameters, 'SEED', context) if method >= 2 else None
        extremes = method == 0 and self.parameterAsBool(parameters, 'GRID_EXTREMES', context)
        z_field = self.field_index(parameters, context, source, 'Z_FIELD', numeric=True) if extremes else -1
        keep_field = self.field_index(parameters, context, source, 'KEEP_FIELD')
        rows = []
        for feature, point in _observations(source, feedback):
            xy = _xy(point)
            if xy is None:
                raise QgsProcessingException(f'Feição {feature.id()} tem XY inválido. Execute a validação de pontos.')
            z = _elevation(feature, point, z_field) if extremes else None
            if extremes and z is None:
                raise QgsProcessingException(f'Feição {feature.id()} tem cota inválida. Confira o campo ou o Z geométrico.')
            keep = keep_field >= 0 and _critical(feature[keep_field], feature.id())
            rows.append((feature, xy, z, keep))
        rows.sort(key=lambda row: row[0].id())
        critical = {index for index, row in enumerate(rows) if row[3]}

        def check():
            check_canceled(feedback)

        try:
            if method == 0:
                elevations = [row[2] for row in rows] if extremes else None
                chosen = choose_grid([row[1] for row in rows], distance, critical, elevations, check)
            elif method == 1:
                chosen = choose_distance([row[1] for row in rows], distance, critical, check)
            else:
                target = ceil(len(rows) * Decimal(str(percentage)) / 100) if method == 2 else count
                chosen = choose_sample(len(rows), target, critical, seed)
        except ValueError as error:
            raise QgsProcessingException(str(error)) from error

        feedback.pushInfo(f'{len(chosen)} de {len(rows)} pontos mantidos ({len(critical)} críticos).')
        fields = source.fields()
        features = (_row(fields, rows[index][0].attributes(), rows[index][0].geometry()) for index in sorted(chosen))
        return {'OUTPUT': self.write_features(parameters, 'OUTPUT', context, feedback,
                                              fields, source.wkbType(), source.sourceCrs(), features)}


class PointOutliersAlgorithm(PointAlgorithm):
    algorithm_id = 'point_outliers'
    title = 'Sinalizar cotas discrepantes'

    def shortHelpString(self):
        return (
            'Compara cada cota em metros com a mediana dos vizinhos mais próximos dentro do raio informado. '
            'O método MAD usa o maior valor entre o limite em metros e a MAD multiplicada por 1,4826 e '
            'pelo fator. O resultado conserva todos os pontos. Feições sem vizinhos suficientes recebem '
            'o estado SEM_VIZINHOS. A ferramenta exige coordenadas e cotas válidas.'
        )

    def initAlgorithm(self, config=None):
        self.add_points()
        self.add_number('RADIUS', 'Raio de busca (m)', 25.0)
        self.add_number('NEIGHBORS', 'Máximo de vizinhos por ponto', 8, minimum=1, maximum=MAX_NEIGHBORS, integer=True)
        self.add_number('MIN_NEIGHBORS', 'Mínimo de vizinhos para avaliar um ponto', 3,
                        minimum=1, maximum=MAX_NEIGHBORS, integer=True)
        self.addParameter(QgsProcessingParameterEnum(
            'METHOD', 'Método de sinalização', ['Limite do resíduo em metros', 'Desvio absoluto mediano (MAD)'],
            defaultValue=0,
        ))
        self.add_number('THRESHOLD', 'Limite mínimo para o resíduo (m)', 0.5)
        self.add_number('MAD_FACTOR', 'Fator para a MAD', 3.0, maximum=1000)
        self.add_output('OUTPUT', 'Pontos com indicadores de discrepância', VECTOR_POINT)

    def processAlgorithm(self, parameters, context, feedback):
        check_canceled(feedback)
        validate_output_paths(self, parameters, context, inputs=('INPUT',), outputs=('OUTPUT',))
        source = self.point_source(parameters, context)
        crs = metric_crs(source)
        radius = self.number(parameters, 'RADIUS', context, positive=True)
        neighbors = self.integer(parameters, 'NEIGHBORS', context)
        minimum = self.integer(parameters, 'MIN_NEIGHBORS', context)
        if minimum > neighbors:
            raise QgsProcessingException('O mínimo de vizinhos não pode exceder o máximo.')
        threshold = self.number(parameters, 'THRESHOLD', context)
        method = self.option(parameters, 'METHOD', context)
        mad_factor = self.number(parameters, 'MAD_FACTOR', context, positive=True) if method == 1 else None
        z_field = self.field_index(parameters, context, source, 'Z_FIELD', numeric=True)
        index = QgsSpatialIndex()
        points = {}
        for feature, point in _observations(source, feedback):
            xy = _xy(point)
            z = _elevation(feature, point, z_field)
            if xy is None or z is None:
                raise QgsProcessingException(f'Feição {feature.id()} tem coordenada ou cota inválida. Execute a validação.')
            if not index.addFeature(feature):
                raise QgsProcessingException(f'Não foi possível indexar a feição {feature.id()}.')
            points[feature.id()] = (feature, xy, z)

        fields = _fields(source.fields(), ('z_viz', QMetaType.Type.Int), ('z_med', QMetaType.Type.Double),
                         ('z_resid', QMetaType.Type.Double), ('z_lim', QMetaType.Type.Double),
                         ('z_status', QMetaType.Type.QString))
        rows = []
        work = 0
        for feature_id, (feature, (x, y), z) in points.items():
            check_canceled(feedback)
            candidates = index.nearestNeighbor(QgsPointXY(x, y), neighbors + 1, radius)
            work += len(candidates)
            if work > MAX_NEIGHBOR_CANDIDATES:
                raise QgsProcessingException('A busca excede o limite de vizinhos. Reduza o raio ou divida a entrada.')
            nearest = []
            for candidate in candidates:
                if candidate != feature_id:
                    _, (other_x, other_y), _ = points[candidate]
                    distance = hypot(x - other_x, y - other_y)
                    if distance <= radius:
                        nearest.append((distance, candidate))
            nearest.sort()
            elevations = [points[other][2] for _, other in nearest[:neighbors]]
            if len(elevations) < minimum:
                values = [len(elevations), None, None, None, 'SEM_VIZINHOS']
            else:
                try:
                    median, residual, cutoff, flagged = elevation_discrepancy(z, elevations, threshold, mad_factor)
                except ValueError as error:
                    raise QgsProcessingException(f'Feição {feature_id}: {error}') from error
                values = [len(elevations), median, residual, cutoff, 'DISCREPANTE' if flagged else 'OK']
            rows.append(_row(fields, feature.attributes() + values, feature.geometry()))

        return {'OUTPUT': self.write_features(parameters, 'OUTPUT', context, feedback,
                                              fields, source.wkbType(), crs, rows)}


class PointDensityAlgorithm(PointAlgorithm):
    algorithm_id = 'point_density'
    title = 'Mapear densidade de pontos'

    def shortHelpString(self):
        return (
            'Gera uma grade em metros ancorada na origem do SRC, incluindo células sem pontos. '
            'A extensão opcional é ajustada para fora até os limites das células. Por padrão, usa a '
            'extensão dos pontos ou da máscara. A máscara opcional recorta as células e considera '
            'somente os pontos no seu interior. A densidade divide a contagem pela área útil da célula, '
            'em metros quadrados. Pontos em bordas internas da grade vão para a célula ao norte ou a leste.'
        )

    def initAlgorithm(self, config=None):
        self.add_points(elevation=False)
        self.add_source('MASK', 'Máscara poligonal de cobertura', VECTOR_POLYGON, optional=True)
        self.addParameter(QgsProcessingParameterExtent('EXTENT', 'Extensão opcional da grade', optional=True))
        self.add_number('CELL_SIZE', 'Tamanho da célula (m)', 10.0)
        self.add_output('OUTPUT', 'Grade com contagem e densidade', VECTOR_POLYGON)

    def processAlgorithm(self, parameters, context, feedback):
        check_canceled(feedback)
        validate_output_paths(self, parameters, context, inputs=('INPUT', 'MASK'), outputs=('OUTPUT',))
        source = self.point_source(parameters, context)
        crs = metric_crs(source)
        size = self.number(parameters, 'CELL_SIZE', context, positive=True)
        mask = self.source(parameters, 'MASK', context)
        area = area_from_source(mask, crs, context, feedback) if mask is not None else None
        extent = self.parameterAsExtent(parameters, 'EXTENT', context, crs)
        if parameters.get('EXTENT') and (extent.isEmpty() or not extent.isFinite()):
            raise QgsProcessingException('Informe uma extensão válida, com largura e altura positivas.')
        if area is not None:
            bounds = area.boundingBox()
            extent = bounds if extent.isEmpty() else extent.intersect(bounds)
            if extent.isEmpty():
                raise QgsProcessingException('A máscara não cruza a extensão informada.')
        bounds = None if extent.isEmpty() else (
            extent.xMinimum(), extent.yMinimum(), extent.xMaximum(), extent.yMaximum(),
        )

        engine = None
        if area is not None:
            engine = QgsGeometry.createGeometryEngine(area.constGet())
            engine.prepareGeometry()
        points = []
        for feature, point in _observations(source, feedback):
            xy = _xy(point)
            if xy is None:
                raise QgsProcessingException(f'Feição {feature.id()} tem XY inválido. Execute a validação de pontos.')
            if engine is None or engine.contains(point):
                points.append(xy)

        try:
            (left, bottom, right, top), counts = density_grid(
                points, size, bounds, max_cells=MAX_CELLS, check=lambda: check_canceled(feedback),
            )
        except ValueError as error:
            raise QgsProcessingException(str(error)) from error
        if area is not None and (right - left) * (top - bottom) * vertex_count(area) > MAX_OVERLAY_WORK:
            raise QgsProcessingException('O recorte da grade excede o limite de trabalho. Aumente a célula ou simplifique a máscara.')

        fields = _fields(QgsFields(), ('coluna', QMetaType.Type.LongLong), ('linha', QMetaType.Type.LongLong),
                         ('n_pontos', QMetaType.Type.Int), ('area_m2', QMetaType.Type.Double),
                         ('pts_m2', QMetaType.Type.Double))
        rows = []
        vertices = 0
        for row in range(bottom, top):
            for column in range(left, right):
                check_canceled(feedback)
                cell = QgsGeometry.fromRect(QgsRectangle(
                    column * size, row * size, (column + 1) * size, (row + 1) * size,
                ))
                if engine is not None:
                    if not engine.intersects(cell.constGet()):
                        continue
                    clipped = checked_geometry(cell.intersection(area), 'o recorte da célula')
                    parts = list(geometry_parts(clipped, POLYGON))
                    if not parts:
                        continue
                    cell = parts[0] if len(parts) == 1 else QgsGeometry.collectGeometry(parts)
                surface = cell.area()
                count = counts[column, row]
                if not isfinite(surface) or surface <= 0 or not isfinite(count / surface):
                    raise QgsProcessingException('A área da célula não é adequada ao cálculo. Confira o tamanho informado.')
                cell.convertToMultiType()
                vertices += vertex_count(cell)
                if vertices > MAX_SOURCE_VERTICES:
                    raise QgsProcessingException('A grade excede o limite de vértices. Reduza a extensão ou simplifique a máscara.')
                rows.append(_row(fields, [column, row, count, surface, count / surface], cell))

        if not rows:
            raise QgsProcessingException('A extensão e a máscara não produziram células com área positiva.')
        return {'OUTPUT': self.write_features(parameters, 'OUTPUT', context, feedback,
                                              fields, QgsWkbTypes.MultiPolygon, crs, rows)}
