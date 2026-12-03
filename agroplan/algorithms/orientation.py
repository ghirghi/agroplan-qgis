"""Evaluate straight planting axes on an independent operational area."""

from math import ceil, isfinite

from qgis.PyQt.QtCore import QMetaType
from qgis.core import (
    Qgis,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsFeature,
    QgsFeatureRequest,
    QgsFeatureSink,
    QgsField,
    QgsFields,
    QgsGeometry,
    QgsPointXY,
    QgsProcessingException,
    QgsProcessingParameterFeatureSink,
    QgsProcessingParameterFeatureSource,
    QgsProcessingParameterNumber,
)

from ..core.terrain_math import ab_axes, grid_azimuths
from .safety import validate_output_paths
from .terrain import (
    DEM_HELP,
    MAX_SAMPLES,
    TerrainAlgorithm,
    check_canceled,
    positive_number,
    require_metric_crs,
    sample_profile,
)


MAX_INTERSECTIONS = 100_000


class PlantingOrientationAlgorithm(TerrainAlgorithm):
    algorithm_id = "planting_orientation"
    title = "Comparar sentidos de plantio"
    group_id = "planning"
    group_title = "Planejamento"

    def shortHelpString(self):
        return (
            "Compara azimutes de linhas retas no sentido horário a partir do norte da grade, "
            "entre o limite inicial (inclusivo) e o final (exclusivo). Une os polígonos da área "
            "e centra o conjunto de linhas em cada azimute. Cada trecho contínuo dentro do "
            "polígono conta como uma passada. A cobertura é a área ocupada por faixas da "
            "largura do espaçamento, com extremidades retas, recortadas ao polígono. "
            "Com um MDT, calcula a média ponderada pelo comprimento e o máximo da declividade "
            "longitudinal absoluta, além da proporção do comprimento com um par de cotas válidas. "
            "A resolução do raster e o intervalo de amostragem afetam os valores. "
            "Os resultados permitem comparar critérios da operação. " + DEM_HELP
            + " Reproduza um candidato em Linhas AB retas usando azimuth_deg como azimute e "
            "phase_m como fase lateral, mantendo o mesmo espaçamento e SRC da área."
        )

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterFeatureSource(
            "AREA", "Polígonos da área de plantio", [Qgis.ProcessingSourceType.VectorPolygon]
        ))
        number = Qgis.ProcessingNumberParameterType.Double
        self.addParameter(QgsProcessingParameterNumber(
            "SPACING", "Espaçamento das passadas (m)", number, minValue=0.0
        ))
        for name, label, default in (
            ("ANGLE_MIN", "Azimute inicial (°)", 0.0),
            ("ANGLE_MAX", "Azimute final (°)", 180.0),
            ("ANGLE_STEP", "Incremento angular (°)", 15.0),
        ):
            self.addParameter(QgsProcessingParameterNumber(
                name, label, number, defaultValue=default, minValue=0.0, maxValue=180.0
            ))
        self.add_dem_parameter(optional=True)
        self.addParameter(QgsProcessingParameterNumber(
            "SAMPLE_STEP", "Intervalo de amostragem no MDT (m)", number,
            defaultValue=10.0, minValue=0.0,
        ))
        self.addParameter(QgsProcessingParameterFeatureSink(
            "OUTPUT", "Tabela de sentidos de plantio", Qgis.ProcessingSourceType.Vector
        ))

    def processAlgorithm(self, parameters, context, feedback):
        check_canceled(feedback)
        validate_output_paths(self, parameters, context, inputs=("AREA", "DEM"), outputs=("OUTPUT",))
        source = self.parameterAsSource(parameters, "AREA", context)
        if source is None:
            raise QgsProcessingException("Selecione uma camada de polígonos.")
        require_metric_crs(source.sourceCrs(), "A área de plantio")
        spacing = positive_number(self.parameterAsDouble(parameters, "SPACING", context), "Espaçamento")
        angle_values = [self.parameterAsDouble(parameters, name, context)
                        for name in ("ANGLE_MIN", "ANGLE_MAX", "ANGLE_STEP")]
        try:
            angles = grid_azimuths(*angle_values)
        except ValueError as error:
            raise QgsProcessingException(str(error)) from error
        dem, band = self.read_dem(parameters, context, optional=True)
        provider, transform, step = None, None, None
        if dem is not None:
            provider = dem.dataProvider()
            step = positive_number(
                self.parameterAsDouble(parameters, "SAMPLE_STEP", context), "Intervalo de amostragem"
            )
            if dem.crs() != source.sourceCrs():
                transform = QgsCoordinateTransform(source.sourceCrs(), dem.crs(), context.transformContext())

        area = operational_polygon(source, feedback)
        area_m2 = area.area()
        origin = area.boundingBox().center()
        hull_vertices = [(vertex.x() - origin.x(), vertex.y() - origin.y())
                         for vertex in area.convexHull().vertices()]
        if not hull_vertices:
            raise QgsProcessingException("Falha ao delimitar a extensão da área de plantio.")

        rows = []
        remaining_samples, remaining_intersections = MAX_SAMPLES, MAX_INTERSECTIONS
        for index, angle in enumerate(angles):
            check_canceled(feedback)
            along, across = ab_axes(angle)
            u_min, u_max = axis_limits(hull_vertices, along)
            v_min, v_max = axis_limits(hull_vertices, across)
            ratio = (v_max - v_min) / spacing
            if ratio > remaining_intersections:
                raise QgsProcessingException(
                    "Limite de cruzamentos excedido. Aumente o espaçamento ou o incremento angular."
                )
            lanes = max(1, ceil(ratio))
            first = (v_min + v_max - (lanes - 1) * spacing) / 2
            phase = (origin.x() * across[0] + origin.y() * across[1] + first) % spacing
            # Extend the reference lines past the hull before clipping.
            margin = max(1.0, (u_max - u_min) * 0.001)
            start, end = u_min - margin, u_max + margin
            covered, total, sampled, weighted_slope, max_slope, pass_count = 0.0, 0.0, 0.0, 0.0, None, 0
            for lane in range(lanes):
                check_canceled(feedback)
                remaining_intersections = debit_intersection(remaining_intersections)
                v = first + lane * spacing
                primary = QgsGeometry.fromPolylineXY([
                    grid_point(origin, along, across, start, v),
                    grid_point(origin, along, across, end, v),
                ])
                clipped = checked_intersection(primary, area)
                for part in clipped.asGeometryCollection():
                    check_canceled(feedback)
                    if part.type() != Qgis.GeometryType.Line:
                        continue
                    length = part.length()
                    if length <= 0:
                        continue
                    if not isfinite(length):
                        raise QgsProcessingException("Há uma passada com comprimento inválido.")
                    pass_count += 1
                    total += length
                    remaining_intersections = debit_intersection(remaining_intersections)
                    swath = part.buffer(spacing / 2, 1, Qgis.EndCapStyle.Flat, Qgis.JoinStyle.Miter, 2)
                    if swath.isEmpty() or swath.lastError():
                        raise QgsProcessingException("Falha ao gerar uma faixa de cobertura.")
                    # Flat-ended bands of this grid have disjoint interiors.
                    covered += checked_intersection(swath, area).area()
                    if provider is not None:
                        previous = 0.0
                        for distance, _, _, slope in sample_profile(
                            part, provider, band, step, remaining_samples, feedback, transform
                        ):
                            remaining_samples -= 1
                            if slope is not None:
                                measured = distance - previous
                                sampled += measured
                                value = abs(slope)
                                weighted_slope += value * measured
                                max_slope = value if max_slope is None else max(max_slope, value)
                            previous = distance
            rows.append([
                angle, phase, pass_count, total, total / pass_count if pass_count else None,
                min(100.0, (covered / area_m2) * 100),
                min(100.0, (sampled / total) * 100) if provider is not None and total > 0 else None,
                weighted_slope / sampled if sampled else None,
                max_slope,
            ])
            feedback.setProgress(99 * (index + 1) / len(angles))
        check_canceled(feedback)
        if provider is not None and all(row[-1] is None for row in rows):
            feedback.pushWarning("Nenhuma passada teve duas cotas válidas consecutivas no MDT.")

        fields = QgsFields()
        for name in (
            "azimuth_deg", "phase_m", "pass_count", "total_m", "mean_pass_m", "coverage_pct",
            "sampled_pct", "mean_slope_pct", "max_slope_pct",
        ):
            field_type = QMetaType.Type.Int if name == "pass_count" else QMetaType.Type.Double
            fields.append(QgsField(name, field_type))
        sink, destination = self.parameterAsSink(
            parameters, "OUTPUT", context, fields, Qgis.WkbType.NoGeometry, QgsCoordinateReferenceSystem()
        )
        if sink is None:
            raise QgsProcessingException(self.invalidSinkError(parameters, "OUTPUT"))
        for row in rows:
            check_canceled(feedback)
            result = QgsFeature(fields)
            result.setAttributes(row)
            if not sink.addFeature(result, QgsFeatureSink.FastInsert):
                raise QgsProcessingException(self.writeFeatureError(sink, parameters, "OUTPUT"))
        check_canceled(feedback)
        if not sink.flushBuffer():
            raise QgsProcessingException(self.writeFeatureError(sink, parameters, "OUTPUT"))
        feedback.setProgress(100)
        return {"OUTPUT": destination}


def operational_polygon(source, feedback):
    polygons = []
    source.setInvalidGeometryCheck(Qgis.InvalidGeometryCheck.NoCheck)
    vertex_budget = 1_000_000
    request = QgsFeatureRequest().setNoAttributes()
    for feature in source.getFeatures(request):
        check_canceled(feedback)
        polygon = feature.geometry()
        if polygon.isEmpty() or not polygon.isGeosValid():
            raise QgsProcessingException(f"O polígono {feature.id()} está vazio ou inválido.")
        vertex_budget -= polygon.constGet().nCoordinates()
        if len(polygons) >= 50_000 or vertex_budget < 0:
            raise QgsProcessingException("A área excede 50.000 feições ou um milhão de vértices; recorte a entrada.")
        polygon.convertToStraightSegment()
        polygons.append(polygon)
    if not polygons:
        raise QgsProcessingException("Nenhum polígono para avaliar.")
    area = QgsGeometry.unaryUnion(polygons) if len(polygons) > 1 else polygons[0]
    check_canceled(feedback)
    if area.isEmpty() or area.lastError() or not isfinite(area.area()) or area.area() <= 0:
        raise QgsProcessingException("Falha ao obter uma área de plantio válida.")
    return area


def axis_limits(vertices, axis):
    values = [x * axis[0] + y * axis[1] for x, y in vertices]
    return min(values), max(values)


def grid_point(origin, along, across, u, v):
    return QgsPointXY(
        origin.x() + u * along[0] + v * across[0],
        origin.y() + u * along[1] + v * across[1],
    )


def checked_intersection(left, right):
    result = left.intersection(right)
    if result.lastError():
        raise QgsProcessingException("Falha ao recortar as passadas pela área de plantio.")
    return result


def debit_intersection(remaining):
    if remaining <= 0:
        raise QgsProcessingException(
            "Limite de cruzamentos excedido. Aumente o espaçamento ou o incremento angular."
        )
    return remaining - 1
