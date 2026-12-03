"""Metric geometry algorithms for agricultural planning."""

import math
from bisect import bisect_right
from .safety import validate_output_paths

from qgis.PyQt.QtCore import QMetaType
from qgis.core import (
    Qgis,
    QgsCoordinateTransform,
    QgsCsException,
    QgsFeature,
    QgsFeatureRequest,
    QgsFeatureSink,
    QgsField,
    QgsFields,
    QgsGeometry,
    QgsPointXY,
    QgsProcessingAlgorithm,
    QgsProcessingException,
    QgsProcessingParameterFeatureSink,
    QgsProcessingParameterFeatureSource,
    QgsProcessingParameterNumber,
    QgsWkbTypes,
)


MAX_SOURCE_FEATURES = 50_000
MAX_SOURCE_VERTICES = 1_000_000
MAX_OUTPUT_FEATURES = 150_000
MAX_OVERLAY_WORK = 40_000_000
MAX_PASSES = 20_000
MAX_OFFSET_COUNT = 200
MAX_DISTANCE = 1_000_000_000
BUFFER_SEGMENTS = 12

LINE = Qgis.GeometryType.Line
POLYGON = Qgis.GeometryType.Polygon
VECTOR_LINE = Qgis.ProcessingSourceType.VectorLine
VECTOR_POLYGON = Qgis.ProcessingSourceType.VectorPolygon


def check_canceled(feedback):
    if feedback.isCanceled():
        raise QgsProcessingException("Operação cancelada.")


def metric_crs(source):
    crs = source.sourceCrs()
    if (
        not crs.isValid()
        or crs.type() not in (Qgis.CrsType.Projected, Qgis.CrsType.DerivedProjected)
        or crs.mapUnits() != Qgis.DistanceUnit.Meters
    ):
        raise QgsProcessingException(
            "Use um SRC projetado em metros na camada que define o SRC de cálculo."
        )
    return crs


def vertex_count(geometry):
    return geometry.constGet().nCoordinates()


def read_geometries(source, crs, context, feedback, *, allow_empty=False, attributes=False):
    """Yield source features and validated geometry copies in the calculation CRS."""
    source_crs = source.sourceCrs()
    if not source_crs.isValid():
        raise QgsProcessingException(f"A camada {source.sourceName()} precisa de um SRC válido.")
    transform = None
    if source_crs != crs:
        transform = QgsCoordinateTransform(source_crs, crs, context.transformContext())

    # Validate here even when the project setting would silently skip bad features.
    source.setInvalidGeometryCheck(Qgis.InvalidGeometryCheck.NoCheck)
    request = QgsFeatureRequest()
    if not attributes:
        request.setNoAttributes()
    count = vertices = 0
    for count, feature in enumerate(source.getFeatures(request), start=1):
        check_canceled(feedback)
        if count > MAX_SOURCE_FEATURES:
            raise QgsProcessingException("A camada excede 50.000 feições. Use um recorte ou seleção.")
        label = f"Feição {feature.id()} de {source.sourceName()}"
        geometry = feature.geometry()
        if geometry.isEmpty():
            raise QgsProcessingException(f"{label} está vazia.")
        if vertices + vertex_count(geometry) > MAX_SOURCE_VERTICES:
            raise QgsProcessingException("A camada excede o limite de vértices. Simplifique ou recorte a entrada.")

        geometry.convertToStraightSegment()
        geometry.get().dropZValue()
        geometry.get().dropMValue()
        if transform:
            try:
                result = geometry.transform(transform)
            except QgsCsException as error:
                raise QgsProcessingException(f"Falha ao reprojetar {label.lower()}.") from error
            if result != Qgis.GeometryOperationResult.Success:
                raise QgsProcessingException(f"Falha ao reprojetar {label.lower()}.")

        vertices += vertex_count(geometry)
        if vertices > MAX_SOURCE_VERTICES:
            raise QgsProcessingException("A camada excede o limite de vértices. Simplifique ou recorte a entrada.")
        if any(not math.isfinite(point.x()) or not math.isfinite(point.y()) for point in geometry.vertices()):
            raise QgsProcessingException(f"{label} contém coordenadas inválidas.")
        if not geometry.isGeosValid():
            raise QgsProcessingException(f"{label} tem geometria inválida. Corrija a entrada no QGIS.")
        if geometry.type() == LINE and (not math.isfinite(geometry.length()) or geometry.length() <= 0):
            raise QgsProcessingException(f"{label} precisa ter comprimento positivo e finito.")
        if geometry.type() == POLYGON and (not math.isfinite(geometry.area()) or geometry.area() <= 0):
            raise QgsProcessingException(f"{label} precisa ter área positiva e finita.")
        yield feature, geometry

    check_canceled(feedback)
    if count == 0 and not allow_empty:
        raise QgsProcessingException(f"A camada {source.sourceName()} não contém feições de entrada.")


def geometry_parts(geometry, geometry_type):
    if geometry.isEmpty():
        return
    if geometry.isMultipart() or QgsWkbTypes.flatType(geometry.wkbType()) == QgsWkbTypes.GeometryCollection:
        for part in geometry.asGeometryCollection():
            yield from geometry_parts(part, geometry_type)
    elif geometry.type() == geometry_type:
        yield geometry


def checked_geometry(geometry, operation):
    if geometry.isNull() or geometry.lastError():
        raise QgsProcessingException(f"Falha ao calcular {operation}. Verifique as geometrias de entrada.")
    return geometry


def polygon_union(geometries):
    return checked_geometry(QgsGeometry.unaryUnion(geometries), "a união de polígonos")


def area_from_source(source, crs, context, feedback):
    geometries = [
        geometry for _, geometry in read_geometries(source, crs, context, feedback)
    ]
    area = polygon_union(geometries)
    check_canceled(feedback)
    if area.isEmpty() or area.type() != POLYGON:
        raise QgsProcessingException("A entrada precisa conter uma área poligonal.")
    return area


def offset_line(line, distance, label):
    offset = line
    if distance:
        offset = checked_geometry(
            line.offsetCurve(distance, BUFFER_SEGMENTS, Qgis.JoinStyle.Round, 2.0), label
        )
    if (
        offset.isEmpty()
        or offset.type() != LINE
        or offset.isMultipart()
        or not math.isfinite(offset.length())
        or offset.length() <= 0
        or not offset.isSimple()
        or not offset.isGeosValid()
    ):
        raise QgsProcessingException(f"{label} gerou uma linha descontínua ou inválida.")
    return offset


class OutputRows:
    """Bound and stage features until all geometry calculations succeed."""

    def __init__(self, *fields):
        self.fields = QgsFields()
        for name, data_type in fields:
            self.fields.append(QgsField(name, data_type))
        self.features = []
        self.vertices = 0

    def add(self, geometry, *attributes):
        self.vertices += vertex_count(geometry)
        if len(self.features) >= MAX_OUTPUT_FEATURES or self.vertices > MAX_SOURCE_VERTICES:
            raise QgsProcessingException(
                "A saída excede o limite de feições ou vértices. Divida a área ou reduza o número de passadas."
            )
        feature = QgsFeature(self.fields)
        feature.setGeometry(geometry)
        feature.setAttributes(list(attributes))
        self.features.append(feature)


class GeometryAlgorithm(QgsProcessingAlgorithm):
    def createInstance(self):
        return type(self)()

    def name(self):
        return self.algorithm_id

    def displayName(self):
        return self.title

    def groupId(self):
        return "geometry"

    def group(self):
        return "Geometria e linhas"

    def add_source(self, key, label, geometry_type, optional=False):
        self.addParameter(
            QgsProcessingParameterFeatureSource(key, label, [geometry_type], optional=optional)
        )

    def add_number(self, key, label, default, minimum=0.0, maximum=MAX_DISTANCE, *, integer=False):
        data_type = (
            QgsProcessingParameterNumber.Integer if integer else QgsProcessingParameterNumber.Double
        )
        self.addParameter(
            QgsProcessingParameterNumber(key, label, data_type, default, False, minimum, maximum)
        )

    def add_output(self, key, label, geometry_type):
        self.addParameter(QgsProcessingParameterFeatureSink(key, label, geometry_type))

    def source(self, parameters, key, context):
        source = self.parameterAsSource(parameters, key, context)
        optional = self.parameterDefinition(key).flags() & Qgis.ProcessingParameterFlag.Optional
        if source is None and (not optional or parameters.get(key)):
            label = self.parameterDefinition(key).description()
            raise QgsProcessingException(f"Selecione uma camada válida em «{label}».")
        return source

    def number(self, parameters, key, context, *, positive=False):
        definition = self.parameterDefinition(key)
        value = self.parameterAsDouble(parameters, key, context)
        if (
            not math.isfinite(value)
            or not definition.minimum() <= value <= definition.maximum()
            or (positive and value <= 0)
        ):
            raise QgsProcessingException(f"Informe um valor válido para «{definition.description()}».")
        return value

    def write_output(self, parameters, key, context, feedback, rows, wkb_type, crs):
        check_canceled(feedback)
        sink, destination = self.parameterAsSink(parameters, key, context, rows.fields, wkb_type, crs)
        if sink is None:
            raise QgsProcessingException(f"Não foi possível criar a saída «{self.parameterDefinition(key).description()}».")
        for feature in rows.features:
            check_canceled(feedback)
            if not sink.addFeature(feature, QgsFeatureSink.FastInsert):
                raise QgsProcessingException(f"Falha ao gravar a saída «{self.parameterDefinition(key).description()}».")
        if not sink.flushBuffer():
            raise QgsProcessingException(f"Falha ao concluir a gravação de «{self.parameterDefinition(key).description()}».")
        check_canceled(feedback)
        return destination


class OperationalAreaAlgorithm(GeometryAlgorithm):
    algorithm_id = "operational_area"
    title = "Área operacional e cabeceira"

    def shortHelpString(self):
        return (
            "Une os polígonos de entrada, recua o perímetro e desconta obstáculos. A cabeceira "
            "é uma faixa interna junto ao contorno disponível, inclusive ao redor das ilhas. "
            "A área operacional é a porção disponível para passadas após reservar a cabeceira. "
            "Os limites externo e interno representam o perímetro e os anéis da área disponível "
            "após afastamentos. Obstáculos pontuais e lineares precisam de afastamento positivo. "
            "Use um SRC projetado em metros no talhão."
        )

    def initAlgorithm(self, config=None):
        self.add_source("INPUT", "Talhões", VECTOR_POLYGON)
        self.add_source(
            "OBSTACLES", "Obstáculos opcionais", Qgis.ProcessingSourceType.VectorAnyGeometry, optional=True
        )
        self.add_number("EDGE_CLEARANCE", "Afastamento dos limites (m)", 0.0)
        self.add_number("OBSTACLE_CLEARANCE", "Afastamento dos obstáculos (m)", 0.0)
        self.add_number("HEADLAND_WIDTH", "Largura da cabeceira (m)", 0.0)
        self.add_output("OPERATIONAL_AREA", "Área operacional", VECTOR_POLYGON)
        self.add_output("HEADLAND", "Cabeceira", VECTOR_POLYGON)
        self.add_output("EXTERNAL_BOUNDARY", "Limite externo", VECTOR_LINE)
        self.add_output("INTERNAL_BOUNDARY", "Limite interno", VECTOR_LINE)

    def processAlgorithm(self, parameters, context, feedback):
        check_canceled(feedback)
        validate_output_paths(self, parameters, context, inputs=("INPUT", "OBSTACLES"),
                              outputs=("OPERATIONAL_AREA", "HEADLAND", "EXTERNAL_BOUNDARY", "INTERNAL_BOUNDARY"))
        source = self.source(parameters, "INPUT", context)
        obstacles = self.source(parameters, "OBSTACLES", context)
        crs = metric_crs(source)
        edge = self.number(parameters, "EDGE_CLEARANCE", context)
        clearance = self.number(parameters, "OBSTACLE_CLEARANCE", context)
        headland_width = self.number(parameters, "HEADLAND_WIDTH", context)
        available = area_from_source(source, crs, context, feedback)
        if edge:
            available = checked_geometry(available.buffer(-edge, BUFFER_SEGMENTS), "o afastamento dos limites")
        if available.isEmpty():
            raise QgsProcessingException("O afastamento dos limites consumiu toda a área.")

        if obstacles is not None:
            masks = []
            mask_vertices = 0
            for feature, obstacle in read_geometries(
                obstacles, crs, context, feedback, allow_empty=True
            ):
                feature_id = feature.id()
                if clearance:
                    obstacle = checked_geometry(
                        obstacle.buffer(clearance, BUFFER_SEGMENTS), f"o afastamento do obstáculo {feature_id}"
                    )
                if obstacle.type() != POLYGON or obstacle.isEmpty():
                    raise QgsProcessingException(f"Use um afastamento positivo para o obstáculo {feature_id}.")
                if obstacle.boundingBox().intersects(available.boundingBox()):
                    mask_vertices += vertex_count(obstacle)
                    if mask_vertices > MAX_SOURCE_VERTICES:
                        raise QgsProcessingException("A margem dos obstáculos excede o limite de vértices.")
                    masks.append(obstacle)
            if masks:
                available = checked_geometry(available.difference(polygon_union(masks)), "a área sem obstáculos")
        if available.isEmpty():
            raise QgsProcessingException("Os obstáculos e seus afastamentos consumiram toda a área.")

        plantable = available
        headland = QgsGeometry()
        if headland_width:
            plantable = checked_geometry(available.buffer(-headland_width, BUFFER_SEGMENTS), "a área operacional")
            if plantable.isEmpty():
                raise QgsProcessingException("A largura da cabeceira consumiu toda a área operacional.")
            headland = checked_geometry(available.difference(plantable), "a cabeceira")

        plantable_rows = OutputRows(("area_m2", QMetaType.Type.Double))
        headland_rows = OutputRows(("area_m2", QMetaType.Type.Double))
        external_rows = OutputRows(("length_m", QMetaType.Type.Double))
        internal_rows = OutputRows(("length_m", QMetaType.Type.Double))
        for part in geometry_parts(plantable, POLYGON):
            check_canceled(feedback)
            plantable_rows.add(part, part.area())
        for part in geometry_parts(headland, POLYGON):
            check_canceled(feedback)
            headland_rows.add(part, part.area())
        for part in geometry_parts(available, POLYGON):
            shell, *holes = part.asPolygon()
            shell_line = QgsGeometry.fromPolylineXY(shell)
            external_rows.add(shell_line, shell_line.length())
            for hole in holes:
                check_canceled(feedback)
                hole_line = QgsGeometry.fromPolylineXY(hole)
                internal_rows.add(hole_line, hole_line.length())

        outputs = (
            ("OPERATIONAL_AREA", plantable_rows, QgsWkbTypes.Polygon),
            ("HEADLAND", headland_rows, QgsWkbTypes.Polygon),
            ("EXTERNAL_BOUNDARY", external_rows, QgsWkbTypes.LineString),
            ("INTERNAL_BOUNDARY", internal_rows, QgsWkbTypes.LineString),
        )
        result = {
            key: self.write_output(parameters, key, context, feedback, rows, wkb_type, crs)
            for key, rows, wkb_type in outputs
        }
        feedback.setProgress(100)
        return result


def straight_candidates(area, azimuth, spacing, phase):
    radians = math.radians(azimuth % 360)
    east, north = math.sin(radians), math.cos(radians)
    if abs(east) < 1e-15:
        east = 0.0
    if abs(north) < 1e-15:
        north = 0.0

    bounds = area.boundingBox()
    corners = (
        (x, y)
        for x in (bounds.xMinimum(), bounds.xMaximum())
        for y in (bounds.yMinimum(), bounds.yMaximum())
    )
    positions = [(x * east + y * north, x * north - y * east) for x, y in corners]
    along, across = zip(*positions)
    minimum, maximum = ((value - phase) / spacing for value in (min(across), max(across)))
    if not all(math.isfinite(value) and abs(value) < 2**52 for value in (minimum, maximum)):
        raise QgsProcessingException("O espaçamento ou a fase excede a precisão permitida para a extensão.")

    first = math.ceil(math.nextafter(minimum, -math.inf))
    last = math.floor(math.nextafter(maximum, math.inf))
    count = max(0, last - first + 1)
    if count > MAX_PASSES or count * vertex_count(area) > MAX_OVERLAY_WORK:
        raise QgsProcessingException("Há passadas ou vértices demais. Aumente o espaçamento ou recorte a área.")

    padding = max(1.0, 1e-12 * max(abs(value) for value in along))
    start, end = min(along) - padding, max(along) + padding
    for index in range(first, last + 1):
        lateral = phase + index * spacing
        points = [
            QgsPointXY(east * distance + north * lateral, north * distance - east * lateral)
            for distance in (start, end)
        ]
        yield index, QgsGeometry.fromPolylineXY(points)


class StraightLinesAlgorithm(GeometryAlgorithm):
    algorithm_id = "straight_lines"
    title = "Linhas AB retas"

    def shortHelpString(self):
        return (
            "Gera passadas paralelas e recorta pelo polígono fornecido, respeitando ilhas e partes. "
            "O azimute é medido em sentido horário a partir do norte da grade. O espaçamento "
            "e a fase usam a origem XY do SRC, com deslocamento positivo para a direita "
            "do sentido escolhido. Segmentos de uma mesma passada compartilham pass_idx. "
            "Use um SRC projetado em metros."
        )

    def initAlgorithm(self, config=None):
        self.add_source("INPUT", "Área para passadas", VECTOR_POLYGON)
        self.add_number("AZIMUTH", "Azimute a partir do norte da grade (°)", 0.0, maximum=360.0)
        self.add_number("SPACING", "Espaçamento entre passadas (m)", 3.0)
        self.add_number("PHASE", "Fase lateral a partir da origem do SRC (m)", 0.0, minimum=-MAX_DISTANCE)
        self.add_output("OUTPUT", "Linhas AB retas", VECTOR_LINE)

    def processAlgorithm(self, parameters, context, feedback):
        check_canceled(feedback)
        validate_output_paths(self, parameters, context, inputs=("INPUT",), outputs=("OUTPUT",))
        source = self.source(parameters, "INPUT", context)
        crs = metric_crs(source)
        azimuth = self.number(parameters, "AZIMUTH", context)
        spacing = self.number(parameters, "SPACING", context, positive=True)
        phase = self.number(parameters, "PHASE", context)
        area = area_from_source(source, crs, context, feedback)
        rows = OutputRows(("pass_idx", QMetaType.Type.LongLong), ("length_m", QMetaType.Type.Double))
        for index, line in straight_candidates(area, azimuth, spacing, phase):
            check_canceled(feedback)
            clipped = checked_geometry(line.intersection(area), "o recorte da passada")
            for part in geometry_parts(clipped, LINE):
                length = part.length()
                if length > 0:
                    rows.add(part, index, length)
        destination = self.write_output(parameters, "OUTPUT", context, feedback, rows, QgsWkbTypes.LineString, crs)
        feedback.setProgress(100)
        return {"OUTPUT": destination}


def points_at_distance(points, distances, distance):
    index = min(bisect_right(distances, distance), len(points) - 1)
    fraction = (distance - distances[index - 1]) / (distances[index] - distances[index - 1])
    x1, y1 = points[index - 1]
    x2, y2 = points[index]
    return x1 + (x2 - x1) * fraction, y1 + (y2 - y1) * fraction


def check_radius(line, minimum, interval, label, feedback):
    if not minimum:
        return
    first, *vertices = line.asPolyline()
    points = [(first.x(), first.y())]
    distances = [0.0]
    for point in vertices:
        x, y = points[-1]
        distance = distances[-1] + math.hypot(point.x() - x, point.y() - y)
        if distance > distances[-1]:
            points.append((point.x(), point.y()))
            distances.append(distance)

    total = distances[-1]
    closed = points[0] == points[-1]
    for index in range(0 if closed else 1, len(points) - 1):
        if index % 256 == 0:
            check_canceled(feedback)
        station = distances[index]
        x, y = points[index]
        if closed:
            step = min(interval, total / 4)
            before, after = (station - step) % total, (station + step) % total
        else:
            step = min(interval, station, total - station)
            before, after = station - step, station + step
        ax, ay = points_at_distance(points, distances, before)
        bx, by = points_at_distance(points, distances, after)
        ux, uy, vx, vy = ax - x, ay - y, bx - x, by - y
        first_length, last_length = math.hypot(ux, uy), math.hypot(vx, vy)
        if not first_length or not last_length:
            raise QgsProcessingException(f"Precisão insuficiente para estimar o raio em {label}.")
        sine = abs((ux / first_length) * (vy / last_length) - (uy / first_length) * (vx / last_length))
        if sine:
            radius = math.hypot(ax - bx, ay - by) / (2 * sine)
            if radius < minimum * (1 - 1e-8):
                raise QgsProcessingException(
                    f"Raio aproximado de {radius:.2f} m abaixo do mínimo de {minimum:g} m em {label}."
                )


class CurvedLinesAlgorithm(GeometryAlgorithm):
    algorithm_id = "curved_lines"
    title = "Linhas curvas paralelas"

    def shortHelpString(self):
        return (
            "Gera offsets dos dois lados da linha de referência. Pass_idx 0 indica a referência, "
            "valores positivos ficam à esquerda de seu sentido. A área opcional recorta as linhas "
            "e define o SRC de cálculo. Sem área, use uma referência em SRC projetado em metros. "
            "A verificação de raio usa três pontos dos trechos de saída, com intervalo de até "
            "um quarto do raio mínimo e limitado ao espaçamento. A densidade de vértices e a "
            "segmentação das curvas afetam a estimativa. Informe raio mínimo 0 para desativá-la."
        )

    def initAlgorithm(self, config=None):
        self.add_source("INPUT", "Linhas de referência", VECTOR_LINE)
        self.add_source("AREA", "Área opcional de recorte", VECTOR_POLYGON, optional=True)
        self.add_number("SPACING", "Espaçamento entre passadas (m)", 3.0)
        self.add_number("OFFSET_COUNT", "Quantidade de offsets de cada lado", 3, maximum=MAX_OFFSET_COUNT, integer=True)
        self.add_number("MIN_RADIUS", "Raio mínimo aproximado (m)", 0.0)
        self.add_output("OUTPUT", "Linhas curvas paralelas", VECTOR_LINE)

    def processAlgorithm(self, parameters, context, feedback):
        check_canceled(feedback)
        validate_output_paths(self, parameters, context, inputs=("INPUT", "AREA"), outputs=("OUTPUT",))
        source = self.source(parameters, "INPUT", context)
        mask = self.source(parameters, "AREA", context)
        crs = metric_crs(mask if mask is not None else source)
        spacing = self.number(parameters, "SPACING", context, positive=True)
        count = self.number(parameters, "OFFSET_COUNT", context)
        if not count.is_integer():
            raise QgsProcessingException("Informe uma quantidade inteira de offsets.")
        count = int(count)
        minimum_radius = self.number(parameters, "MIN_RADIUS", context)
        interval = min(spacing, minimum_radius / 4)
        area = area_from_source(mask, crs, context, feedback) if mask is not None else None
        area_vertices = vertex_count(area) if area is not None else 0
        candidates = work = 0
        rows = OutputRows(
            ("ref_fid", QMetaType.Type.LongLong), ("ref_part", QMetaType.Type.Int), ("pass_idx", QMetaType.Type.Int),
            ("offset_m", QMetaType.Type.Double), ("length_m", QMetaType.Type.Double),
        )
        for feature, geometry in read_geometries(source, crs, context, feedback):
            feature_id = feature.id()
            for part_index, reference in enumerate(geometry_parts(geometry, LINE), start=1):
                candidates += 2 * count + 1
                work += (2 * count + 1) * (vertex_count(reference) + area_vertices)
                if candidates > MAX_PASSES or work > MAX_OVERLAY_WORK:
                    raise QgsProcessingException("Há offsets ou vértices demais. Recorte as entradas ou reduza a quantidade.")
                for index in range(-count, count + 1):
                    check_canceled(feedback)
                    distance = index * spacing
                    label = f"passada {index} da referência {feature_id}, parte {part_index}"
                    line = offset_line(reference, distance, label)
                    if area is not None:
                        line = checked_geometry(line.intersection(area), "o recorte da linha curva")
                    for part in geometry_parts(line, LINE):
                        length = part.length()
                        if length > 0:
                            check_radius(part, minimum_radius, interval, label, feedback)
                            rows.add(part, feature_id, part_index, index, distance, length)
        destination = self.write_output(parameters, "OUTPUT", context, feedback, rows, QgsWkbTypes.LineString, crs)
        feedback.setProgress(100)
        return {"OUTPUT": destination}
