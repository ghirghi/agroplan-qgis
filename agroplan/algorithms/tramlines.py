"""Wheel corridors and clipped seed row segments."""

import math

from qgis.PyQt.QtCore import QMetaType
from qgis.core import Qgis, QgsField, QgsProcessingException, QgsSpatialIndex, QgsWkbTypes

from ..core.machines import wheel_geometry
from .safety import validate_output_paths
from .geometry import (
    BUFFER_SEGMENTS,
    LINE,
    MAX_OVERLAY_WORK,
    POLYGON,
    VECTOR_LINE,
    VECTOR_POLYGON,
    GeometryAlgorithm,
    OutputRows,
    check_canceled,
    checked_geometry,
    geometry_parts,
    metric_crs,
    offset_line,
    polygon_union,
    read_geometries,
    vertex_count,
)


class TramlineAlgorithm(GeometryAlgorithm):
    def groupId(self):
        return "tramlines"

    def group(self):
        return "Rastros e exclusões"


class TramlineCorridorsAlgorithm(TramlineAlgorithm):
    algorithm_id = "tramline_corridors"
    title = "Corredores dos rodados"

    def shortHelpString(self):
        return (
            "Gera um corredor por rodado e por parte de cada passada a partir de linhas que "
            "representam o centro do pulverizador. A bitola é a distância entre centros dos "
            "dois rodados. Cada corredor tem a largura do pneu mais duas vezes a tolerância. "
            "Esquerda e direita seguem a orientação de cada linha. Use um SRC projetado em metros. "
            "Em curvas acentuadas, a geometria resulta de offsets planares e deve ser verificada "
            "com as trajetórias reais da máquina."
        )

    def initAlgorithm(self, config=None):
        self.add_source("INPUT", "Linhas centrais das passadas do pulverizador", VECTOR_LINE)
        self.add_number("TRACK_WIDTH", "Bitola entre os centros dos rodados (m)", 3.0)
        self.add_number("TIRE_WIDTH", "Largura do pneu (m)", 0.45)
        self.add_number("TOLERANCE", "Margem lateral de cada lado do pneu (m)", 0.05)
        self.add_output("OUTPUT", "Corredores dos rodados", VECTOR_POLYGON)

    def processAlgorithm(self, parameters, context, feedback):
        check_canceled(feedback)
        validate_output_paths(self, parameters, context, inputs=("INPUT",), outputs=("OUTPUT",))
        source = self.source(parameters, "INPUT", context)
        crs = metric_crs(source)
        try:
            wheels = wheel_geometry(
                self.number(parameters, "TRACK_WIDTH", context, positive=True),
                self.number(parameters, "TIRE_WIDTH", context, positive=True),
                self.number(parameters, "TOLERANCE", context),
            )
        except ValueError as error:
            raise QgsProcessingException(str(error)) from error

        rows = OutputRows(
            ("pass_fid", QMetaType.Type.LongLong), ("part", QMetaType.Type.Int), ("side", QMetaType.Type.QString),
            ("offset_m", QMetaType.Type.Double), ("width_m", QMetaType.Type.Double),
        )
        for feature, geometry in read_geometries(source, crs, context, feedback):
            for part_index, line in enumerate(geometry_parts(geometry, LINE), start=1):
                if not line.isSimple():
                    raise QgsProcessingException(
                        f"A linha central da passada {feature.id()}, parte {part_index}, se cruza."
                    )
                for side, sign in (("esquerda", 1), ("direita", -1)):
                    check_canceled(feedback)
                    distance = sign * wheels.center_offset
                    label = f"rodado da {side} na passada {feature.id()}, parte {part_index}"
                    center = offset_line(line, distance, label)
                    corridor = checked_geometry(
                        center.buffer(
                            wheels.corridor_width / 2,
                            BUFFER_SEGMENTS,
                            Qgis.EndCapStyle.Flat,
                            Qgis.JoinStyle.Round,
                            2.0,
                        ),
                        label,
                    )
                    if (
                        corridor.isEmpty()
                        or corridor.type() != POLYGON
                        or not corridor.isGeosValid()
                        or not math.isfinite(corridor.area())
                        or corridor.area() <= 0
                        or not corridor.convertToMultiType()
                    ):
                        raise QgsProcessingException(f"A geometria do {label} é inválida.")
                    rows.add(corridor, feature.id(), part_index, side, distance, wheels.corridor_width)
        destination = self.write_output(
            parameters, "OUTPUT", context, feedback, rows, QgsWkbTypes.MultiPolygon, crs
        )
        feedback.setProgress(100)
        return {"OUTPUT": destination}


class PlantingExclusionsAlgorithm(TramlineAlgorithm):
    algorithm_id = "planting_exclusions"
    title = "Segmentos de exclusão da semeadura"

    def shortHelpString(self):
        return (
            "Recorta as linhas de semeadura aos polígonos de corredores, contando trechos "
            "sobrepostos uma vez por linha. Os segmentos preservam os atributos de semeadura "
            "e recebem o identificador da feição de origem e o comprimento em metros. "
            "Use linhas de semeadura em SRC projetado em metros. A saída geométrica apoia "
            "o planejamento do desligamento e a preparação de dados para o monitor."
        )

    def initAlgorithm(self, config=None):
        self.add_source("INPUT", "Linhas de semeadura", VECTOR_LINE)
        self.add_source("CORRIDORS", "Polígonos de corredores", VECTOR_POLYGON)
        self.add_output("OUTPUT", "Segmentos de exclusão da semeadura", VECTOR_LINE)

    def processAlgorithm(self, parameters, context, feedback):
        check_canceled(feedback)
        validate_output_paths(self, parameters, context, inputs=("INPUT", "CORRIDORS"), outputs=("OUTPUT",))
        source = self.source(parameters, "INPUT", context)
        corridors = self.source(parameters, "CORRIDORS", context)
        crs = metric_crs(source)
        index = QgsSpatialIndex()
        polygons = {}
        for feature, geometry in read_geometries(corridors, crs, context, feedback, allow_empty=True):
            feature_id = feature.id()
            if not index.addFeature(feature_id, geometry.boundingBox()):
                raise QgsProcessingException(f"Não foi possível indexar o corredor {feature_id}.")
            polygons[feature_id] = geometry, vertex_count(geometry)

        rows = OutputRows(("row_fid", QMetaType.Type.LongLong), ("length_m", QMetaType.Type.Double))
        names = {"fid", *(name.casefold() for name in rows.fields.names())}
        for source_field in source.fields():
            field = QgsField(source_field)
            name = field.name()
            if name.casefold() in names:
                name = f"src_{name}"
                suffix = 2
                while name.casefold() in names:
                    name = f"src_{field.name()}_{suffix}"
                    suffix += 1
                field.setName(name)
            names.add(name.casefold())
            rows.fields.append(field)

        work = 0
        for feature, line in read_geometries(source, crs, context, feedback, attributes=True):
            candidates = []
            line_vertices = vertex_count(line)
            for feature_id in index.intersects(line.boundingBox()):
                check_canceled(feedback)
                candidate, count = polygons[feature_id]
                work += count + line_vertices
                if work > MAX_OVERLAY_WORK:
                    raise QgsProcessingException("Há sobreposições demais. Divida as entradas em áreas menores.")
                candidates.append(candidate)
            if candidates:
                mask = polygon_union(candidates) if len(candidates) > 1 else candidates[0]
                clipped = checked_geometry(line.intersection(mask), "o recorte da linha de semeadura")
                for segment in geometry_parts(clipped, LINE):
                    check_canceled(feedback)
                    length = segment.length()
                    if length > 0:
                        rows.add(segment, feature.id(), length, *feature.attributes())

        destination = self.write_output(
            parameters, "OUTPUT", context, feedback, rows, QgsWkbTypes.LineString, crs
        )
        feedback.setProgress(100)
        return {"OUTPUT": destination}
