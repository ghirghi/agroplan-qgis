"""Planar smoothing and simplification for external machine lines."""

import math

from qgis.PyQt.QtCore import QMetaType
from qgis.core import QgsField, QgsGeometry, QgsPointXY, QgsProcessingException, QgsWkbTypes

from ..core.line_math import polyline_stations, sample_vertices, smoothing_vertex_bound
from .geometry import (
    LINE,
    MAX_OVERLAY_WORK,
    MAX_SOURCE_VERTICES,
    VECTOR_LINE,
    GeometryAlgorithm,
    OutputRows,
    check_canceled,
    check_radius,
    checked_geometry,
    geometry_parts,
    metric_crs,
    read_geometries,
    vertex_count,
)
from .safety import validate_output_paths


MAX_ITERATIONS = 5
MAX_TOTAL_INTERMEDIATE_VERTICES = 4 * MAX_SOURCE_VERTICES


def output_rows(source_fields):
    rows = OutputRows()
    names = {field.name().casefold() for field in source_fields}
    for source_field in source_fields:
        field = QgsField(source_field)
        # File providers can reserve "fid" as a unique primary key.
        if field.name().casefold() == "fid":
            field.setName(available_name("src_fid", names))
            names.add(field.name().casefold())
        rows.fields.append(field)
    for name in ("verts_in", "verts_out"):
        name = available_name(name, names)
        rows.fields.append(QgsField(name, QMetaType.Type.Int))
        names.add(name.casefold())
    return rows


def available_name(name, names):
    candidate = name
    suffix = 2
    while candidate.casefold() in names:
        candidate = f"{name}_{suffix}"
        suffix += 1
    return candidate


def endpoints(line):
    return QgsPointXY(line.vertexAt(0)), QgsPointXY(line.vertexAt(vertex_count(line) - 1))


class MachineLinesAlgorithm(GeometryAlgorithm):
    def groupId(self):
        return "line_tools"

    def group(self):
        return "Tratamento de linhas"

    def initAlgorithm(self, config=None):
        self.add_source("INPUT", "Linhas de máquina", VECTOR_LINE)
        self.add_controls()
        self.add_number("MAX_DEVIATION", "Desvio máximo aproximado (m, 0 para desativar)", 0.0)
        self.add_output("OUTPUT", "Linhas processadas (2D)", VECTOR_LINE)

    def processAlgorithm(self, parameters, context, feedback):
        check_canceled(feedback)
        validate_output_paths(self, parameters, context, inputs=("INPUT",), outputs=("OUTPUT",))
        source = self.source(parameters, "INPUT", context)
        crs = metric_crs(source)
        settings = self.settings(parameters, context)
        maximum_deviation = self.number(parameters, "MAX_DEVIATION", context)
        source_wkb = source.wkbType()
        multi = QgsWkbTypes.isMultiType(source_wkb)
        wkb = QgsWkbTypes.MultiLineString if multi else QgsWkbTypes.LineString
        rows = output_rows(source.fields())
        intermediate_work = deviation_work = 0
        for feature, line in read_geometries(source, crs, context, feedback, attributes=True):
            label = f"feição {feature.id()}"
            if line.type() != LINE or not line.isSimple():
                raise QgsProcessingException(f"A {label} precisa conter uma linha simples, sem autointerseções.")

            original_vertices = vertex_count(feature.geometry())
            limit = min(
                self.vertex_limit(original_vertices, settings),
                MAX_SOURCE_VERTICES - rows.vertices,
            )
            try:
                intermediate_work += self.intermediate_bound(vertex_count(line), settings)
                if intermediate_work > MAX_TOTAL_INTERMEDIATE_VERTICES:
                    raise ValueError("A operação excede o total permitido de vértices intermediários.")
                result = self.edit_line(line, settings, limit, label, feedback)
            except ValueError as error:
                raise QgsProcessingException(f"Erro na {label}. {error}") from error

            check_canceled(feedback)
            if (
                result.isEmpty()
                or not result.isSimple()
                or not result.isGeosValid()
                or not math.isfinite(result.length())
                or result.length() <= 0
            ):
                raise QgsProcessingException(f"O resultado da {label} é uma linha vazia, inválida ou com autointerseção.")

            original_parts = list(geometry_parts(line, LINE))
            result_parts = list(geometry_parts(result, LINE))
            if len(original_parts) != len(result_parts) or any(
                endpoints(original) != endpoints(edited)
                for original, edited in zip(original_parts, result_parts)
            ):
                raise QgsProcessingException(f"Não foi possível preservar os extremos e as partes da {label}.")

            edited_vertices = vertex_count(result)
            if edited_vertices > limit:
                raise QgsProcessingException(
                    f"O resultado da {label} excede o limite de {limit} vértices. "
                    "Aumente a tolerância ou divida a entrada em seleções menores."
                )
            if maximum_deviation:
                deviation_work += 4 * vertex_count(line) * edited_vertices
                if deviation_work > MAX_OVERLAY_WORK:
                    raise QgsProcessingException(
                        "A verificação de desvio excede o limite de custo. Divida a entrada em seleções menores."
                    )
                deviation = line.hausdorffDistanceDensify(result, 0.25)
                if not math.isfinite(deviation) or deviation < 0:
                    raise QgsProcessingException(f"Não foi possível estimar o desvio da {label}.")
                if deviation > maximum_deviation:
                    raise QgsProcessingException(
                        f"Desvio aproximado de {deviation:.3f} m na {label}, acima de {maximum_deviation:g} m."
                    )

            if multi:
                result.convertToMultiType()
            elif result.isMultipart():
                raise QgsProcessingException(f"O tipo da {label} tem várias partes, mas a camada declara linhas simples.")
            rows.add(result, *feature.attributes(), original_vertices, edited_vertices)

        destination = self.write_output(parameters, "OUTPUT", context, feedback, rows, wkb, crs)
        feedback.setProgress(100)
        return {"OUTPUT": destination}


class SmoothMachineLinesAlgorithm(MachineLinesAlgorithm):
    algorithm_id = "smooth_machine_lines"
    title = "Suavizar linhas de máquina"

    def shortHelpString(self):
        return (
            "Suaviza cantos com Chaikin e posiciona vértices a cada intervalo especificado ao longo "
            "da linha suavizada. O intervalo final de cada parte pode ser menor. A saída preserva "
            "os atributos e os extremos XY, inclusive o ponto de fechamento das voltas. A saída "
            "é 2D. Para obter cotas atualizadas, amostre o MDT. O raio em três pontos e o desvio "
            "de Hausdorff amostrado são aproximações. Cada linha é tratada de forma independente. "
            "Confira espaçamento entre passadas e restrições da máquina. Use um SRC projetado em metros."
        )

    def add_controls(self):
        self.add_number("ITERATIONS", "Iterações de suavização", 1, 1, MAX_ITERATIONS, integer=True)
        self.add_number("OFFSET", "Intensidade da suavização (fração Chaikin)", 0.25, 0.01, 0.49)
        self.add_number("VERTEX_INTERVAL", "Intervalo entre novos vértices (m)", 2.0)
        self.add_number("MAX_VERTICES", "Máximo de vértices por feição", 100_000, 2, MAX_SOURCE_VERTICES, integer=True)
        self.add_number("MIN_RADIUS", "Raio mínimo aproximado (m, 0 para desativar)", 0.0)

    def settings(self, parameters, context):
        iterations = self.number(parameters, "ITERATIONS", context)
        max_vertices = self.number(parameters, "MAX_VERTICES", context)
        if not iterations.is_integer() or not max_vertices.is_integer():
            raise QgsProcessingException("Informe valores inteiros para iterações e máximo de vértices.")
        return (
            int(iterations),
            self.number(parameters, "OFFSET", context),
            self.number(parameters, "VERTEX_INTERVAL", context, positive=True),
            int(max_vertices),
            self.number(parameters, "MIN_RADIUS", context),
        )

    def intermediate_bound(self, vertices, settings):
        return smoothing_vertex_bound(vertices, settings[0], MAX_SOURCE_VERTICES)

    def vertex_limit(self, original_vertices, settings):
        return settings[3]

    def edit_line(self, line, settings, remaining, label, feedback):
        iterations, offset, interval, _, minimum_radius = settings
        planned = []
        for part in geometry_parts(line, LINE):
            check_canceled(feedback)
            smoothed = checked_geometry(part.smooth(iterations, offset), f"a suavização da {label}")
            stations = polyline_stations(smoothed.length(), interval, remaining)
            if stations.count < 4:
                start, end = endpoints(part)
                if start == end:
                    raise ValueError("Reduza o intervalo para representar uma volta fechada com pelo menos quatro vértices.")
            remaining -= stations.count
            planned.append((smoothed, stations))

        sampled_parts = []
        for smoothed, stations in planned:
            points = [(point.x(), point.y()) for point in smoothed.asPolyline()]
            sampled = []
            for index, point in enumerate(sample_vertices(points, stations)):
                if index % 256 == 0:
                    check_canceled(feedback)
                vertex = QgsPointXY(*point)
                if sampled and vertex == sampled[-1]:
                    raise ValueError("O intervalo é pequeno demais para representar vértices distintos.")
                sampled.append(vertex)
            if minimum_radius:
                part = QgsGeometry.fromPolylineXY(sampled)
                check_radius(part, minimum_radius, min(interval, minimum_radius / 4), label, feedback)
            sampled_parts.append(sampled)
        if line.isMultipart():
            return QgsGeometry.fromMultiPolylineXY(sampled_parts)
        return QgsGeometry.fromPolylineXY(sampled_parts[0])


class SimplifyMachineLinesAlgorithm(MachineLinesAlgorithm):
    algorithm_id = "simplify_machine_lines"
    title = "Simplificar linhas de máquina"

    def shortHelpString(self):
        return (
            "Reduz vértices com simplificação Douglas–Peucker com preservação de topologia. "
            "A tolerância usa metros no SRC projetado da entrada. Preserva os atributos e "
            "os extremos XY de cada parte e informa as contagens antes e depois. A saída é 2D. "
            "Para obter cotas atualizadas, amostre o MDT. Se informado, o limite de desvio "
            "é comparado a uma estimativa de Hausdorff amostrada."
        )

    def add_controls(self):
        self.add_number("TOLERANCE", "Tolerância de simplificação (m)", 0.10)

    def settings(self, parameters, context):
        return self.number(parameters, "TOLERANCE", context, positive=True)

    def intermediate_bound(self, vertices, settings):
        return vertices

    def vertex_limit(self, original_vertices, settings):
        return original_vertices

    def edit_line(self, line, settings, capacity, label, feedback):
        return checked_geometry(line.simplify(settings), f"a simplificação da {label}")
