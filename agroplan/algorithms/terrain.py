"""Independent Processing tools for elevation analyses and soil water."""

from math import isfinite
from os.path import normcase, realpath

import processing
from qgis.PyQt.QtCore import QMetaType
from qgis.core import (
    Qgis,
    QgsApplication,
    QgsCoordinateTransform,
    QgsCsException,
    QgsFeature,
    QgsFeatureSink,
    QgsField,
    QgsFields,
    QgsGeometry,
    QgsPointXY,
    QgsProcessingAlgorithm,
    QgsProcessingException,
    QgsProcessingMultiStepFeedback,
    QgsProcessingOutputNumber,
    QgsProcessingParameterBand,
    QgsProcessingParameterBoolean,
    QgsProcessingParameterFeatureSink,
    QgsProcessingParameterFeatureSource,
    QgsProcessingParameterNumber,
    QgsProcessingParameterRasterDestination,
    QgsProcessingParameterRasterLayer,
    QgsProcessingParameterVectorDestination,
    QgsProviderRegistry,
    QgsVariantUtils,
)

from ..core.terrain_math import available_soil_water_mm, sample_distances, segment_slope_percent
from .safety import validate_output_paths


DEM_HELP = (
    "Use um modelo digital do terreno (MDT) em SRC projetado, com coordenadas e cotas "
    "em metros. Confira as unidades e o datum vertical do arquivo. Um MDS pode incluir "
    "copas e construções."
)
MAX_SAMPLES = 1_000_000


class TerrainAlgorithm(QgsProcessingAlgorithm):
    group_id = "terrain"
    group_title = "Terreno e solo"

    def name(self):
        return self.algorithm_id

    def displayName(self):
        return self.title

    def group(self):
        return self.group_title

    def groupId(self):
        return self.group_id

    def createInstance(self):
        return type(self)()

    def add_dem_parameter(self, *, optional=False, band=True):
        self.addParameter(QgsProcessingParameterRasterLayer("DEM", "MDT", optional=optional))
        if band:
            self.addParameter(QgsProcessingParameterBand(
                "BAND", "Banda de elevação", 1, "DEM", optional=optional
            ))

    def read_dem(self, parameters, context, *, single_band=False, optional=False):
        raster = self.parameterAsRasterLayer(parameters, "DEM", context)
        dem_value = parameters.get("DEM")
        if raster is None and optional and (QgsVariantUtils.isNull(dem_value) or dem_value == ""):
            return None, None
        if raster is None or not raster.isValid() or raster.dataProvider() is None:
            raise QgsProcessingException("Selecione um MDT válido.")
        require_metric_crs(raster.crs(), "MDT")
        vertical = raster.verticalCrs()
        if vertical.isValid() and vertical.mapUnits() != Qgis.DistanceUnit.Meters:
            raise QgsProcessingException("O SRC vertical do MDT deve usar metros.")
        if single_band:
            if raster.bandCount() != 1:
                raise QgsProcessingException("Exporte a banda de elevação como um MDT de banda única.")
            band = 1
        else:
            band = self.parameterAsInt(parameters, "BAND", context)
        if not 1 <= band <= raster.bandCount():
            raise QgsProcessingException("A banda de elevação selecionada não existe no MDT.")
        provider = raster.dataProvider()
        if provider.userNoDataValues(band) or (provider.sourceHasNoDataValue(band)
                                             and not provider.useSourceNoDataValue(band)):
            raise QgsProcessingException('As opções NoData foram alteradas apenas na camada. '
                                         'Exporte essas opções para um raster antes deste cálculo.')
        if provider.bandScale(band) != 1 or provider.bandOffset(band) != 0:
            raise QgsProcessingException(
                "Exporte um MDT com a escala e o deslocamento aplicados aos valores da banda."
            )
        return raster, band


def require_metric_crs(crs, label):
    horizontal = crs.horizontalCrs()
    if (not horizontal.isValid() or horizontal.type() != Qgis.CrsType.Projected
            or horizontal.mapUnits() != Qgis.DistanceUnit.Meters):
        raise QgsProcessingException(f"{label} deve usar um SRC projetado em metros.")


def check_canceled(feedback):
    if feedback.isCanceled():
        raise QgsProcessingException("Processamento cancelado.")


def positive_number(value, label):
    if not isfinite(value) or value <= 0:
        raise QgsProcessingException(f"{label} deve ser um número finito maior que zero.")
    return value


def validate_destinations(dem, destinations):
    source = QgsProviderRegistry.instance().decodeUri(dem.providerType(), dem.source())
    source_path = normcase(realpath(source.get("path") or dem.source()))
    outputs = {normcase(realpath(destination)) for destination in destinations}
    if source_path in outputs:
        raise QgsProcessingException("Escolha um arquivo de saída diferente do MDT de origem.")
    if len(outputs) != len(destinations):
        raise QgsProcessingException("Escolha um arquivo distinto para cada saída.")


def run_child(algorithm_id, parameters, context, feedback):
    check_canceled(feedback)
    if QgsApplication.processingRegistry().algorithmById(algorithm_id) is None:
        raise QgsProcessingException(
            f"Algoritmo {algorithm_id} indisponível. Verifique os provedores de Processamento do QGIS."
        )
    result = processing.run(
        algorithm_id, parameters, context=context, feedback=feedback, is_child_algorithm=True,
    )
    check_canceled(feedback)
    return result


def sample_elevation(provider, point, band):
    value, valid = provider.sample(point, band)
    return value if valid and isfinite(value) else None


def sample_profile(line, provider, band, step, sample_limit, feedback, transform=None):
    """Yield distance, location, elevation and signed grade for a single line part."""
    try:
        distances = sample_distances(line.length(), step, sample_limit)
        previous_distance, previous_elevation = None, None
        for distance in distances:
            check_canceled(feedback)
            location = QgsPointXY(line.interpolate(distance).asPoint())
            raster_location = transform.transform(location) if transform is not None else location
            elevation = sample_elevation(provider, raster_location, band)
            slope = (
                segment_slope_percent(previous_elevation, elevation, distance - previous_distance)
                if previous_distance is not None else None
            )
            yield distance, location, elevation, slope
            previous_distance, previous_elevation = distance, elevation
    except QgsCsException as error:
        raise QgsProcessingException("Falha ao transformar um ponto de amostragem para o MDT.") from error
    except ValueError as error:
        raise QgsProcessingException(str(error)) from error


class ContoursAlgorithm(TerrainAlgorithm):
    algorithm_id = "contours"
    title = "Curvas de nível"

    def shortHelpString(self):
        return (
            "Gera curvas de nível em intervalos constantes com GDAL. A cota em metros "
            "é gravada no campo elev_m. " + DEM_HELP
        )

    def initAlgorithm(self, config=None):
        self.add_dem_parameter()
        self.addParameter(QgsProcessingParameterNumber(
            "INTERVAL", "Equidistância (m)", Qgis.ProcessingNumberParameterType.Double,
            defaultValue=10.0, minValue=0.0,
        ))
        self.addParameter(QgsProcessingParameterVectorDestination(
            "OUTPUT", "Curvas de nível", Qgis.ProcessingSourceType.VectorLine
        ))

    def processAlgorithm(self, parameters, context, feedback):
        validate_output_paths(self, parameters, context, inputs=("DEM",), outputs=("OUTPUT",))
        dem, band = self.read_dem(parameters, context)
        interval = positive_number(self.parameterAsDouble(parameters, "INTERVAL", context), "Equidistância")
        destination = self.parameterAsOutputLayer(parameters, "OUTPUT", context)
        validate_destinations(dem, [destination])
        return run_child("gdal:contour", {
            "INPUT": dem, "BAND": band, "INTERVAL": interval,
            "FIELD_NAME": "elev_m", "OUTPUT": destination,
        }, context, feedback)


class SlopeAspectAlgorithm(TerrainAlgorithm):
    algorithm_id = "slope_aspect"
    title = "Declividade e aspecto"

    def shortHelpString(self):
        return (
            "Calcula a declividade em porcentagem ou graus e o aspecto em azimute de "
            "descida (0° no norte da grade). No aspecto, células planas recebem NoData. "
            "O GDAL mantém NoData nas bordas sem vizinhança completa. " + DEM_HELP
        )

    def initAlgorithm(self, config=None):
        self.add_dem_parameter()
        self.addParameter(QgsProcessingParameterBoolean(
            "AS_PERCENT", "Declividade em porcentagem", defaultValue=True
        ))
        self.addParameter(QgsProcessingParameterRasterDestination("SLOPE", "Declividade"))
        self.addParameter(QgsProcessingParameterRasterDestination("ASPECT", "Aspecto (°)"))

    def processAlgorithm(self, parameters, context, feedback):
        validate_output_paths(self, parameters, context, inputs=("DEM",), outputs=("SLOPE", "ASPECT"))
        dem, band = self.read_dem(parameters, context)
        percent = self.parameterAsBool(parameters, "AS_PERCENT", context)
        slope_dest = self.parameterAsOutputLayer(parameters, "SLOPE", context)
        aspect_dest = self.parameterAsOutputLayer(parameters, "ASPECT", context)
        validate_destinations(dem, [slope_dest, aspect_dest])
        steps = QgsProcessingMultiStepFeedback(2, feedback)
        slope = run_child("gdal:slope", {
            "INPUT": dem, "BAND": band, "SCALE": 1.0, "AS_PERCENT": percent,
            "OUTPUT": slope_dest,
        }, context, steps)
        steps.setCurrentStep(1)
        aspect = run_child("gdal:aspect", {
            "INPUT": dem, "BAND": band, "OUTPUT": aspect_dest,
        }, context, steps)
        return {"SLOPE": slope["OUTPUT"], "ASPECT": aspect["OUTPUT"]}


class LineProfileAlgorithm(TerrainAlgorithm):
    algorithm_id = "line_profile"
    title = "Perfil longitudinal"

    def shortHelpString(self):
        return (
            "Amostra o pixel que contém cada ponto ao longo de linhas externas ou geradas no QGIS. "
            "Reprojeta as linhas para o SRC do MDT e mede a distância planar desde o início "
            "de cada parte. Inclui ambas as extremidades. O campo slope_pct mede a variação "
            "de cota entre duas amostras consecutivas, com sinal no sentido da linha. A primeira "
            "amostra de cada parte e pares com NoData ficam sem declividade. " + DEM_HELP
        )

    def initAlgorithm(self, config=None):
        self.add_dem_parameter()
        self.addParameter(QgsProcessingParameterFeatureSource(
            "LINES", "Linhas para amostrar", [Qgis.ProcessingSourceType.VectorLine]
        ))
        self.addParameter(QgsProcessingParameterNumber(
            "STEP", "Intervalo de amostragem (m)", Qgis.ProcessingNumberParameterType.Double,
            defaultValue=10.0, minValue=0.0,
        ))
        self.addParameter(QgsProcessingParameterFeatureSink(
            "OUTPUT", "Pontos do perfil", Qgis.ProcessingSourceType.VectorPoint
        ))

    def processAlgorithm(self, parameters, context, feedback):
        validate_output_paths(self, parameters, context, inputs=("DEM", "LINES"), outputs=("OUTPUT",))
        dem, band = self.read_dem(parameters, context)
        step = positive_number(self.parameterAsDouble(parameters, "STEP", context), "Intervalo de amostragem")
        source = self.parameterAsSource(parameters, "LINES", context)
        if source is None or not source.sourceCrs().isValid():
            raise QgsProcessingException("Selecione linhas com um SRC válido.")
        source.setInvalidGeometryCheck(Qgis.InvalidGeometryCheck.NoCheck)
        transform = QgsCoordinateTransform(source.sourceCrs(), dem.crs(), context.transformContext())
        fields = QgsFields()
        for name, field_type in (
            ("line_fid", QMetaType.Type.LongLong), ("part", QMetaType.Type.Int),
            ("dist_m", QMetaType.Type.Double), ("elev_m", QMetaType.Type.Double),
            ("slope_pct", QMetaType.Type.Double),
        ):
            fields.append(QgsField(name, field_type))
        check_canceled(feedback)
        sink, destination = self.parameterAsSink(
            parameters, "OUTPUT", context, fields, Qgis.WkbType.Point, dem.crs()
        )
        if sink is None:
            raise QgsProcessingException(self.invalidSinkError(parameters, "OUTPUT"))

        remaining, valid_samples = MAX_SAMPLES, 0
        feature_count = source.featureCount()
        for index, feature in enumerate(source.getFeatures()):
            check_canceled(feedback)
            geometry = feature.geometry()
            if geometry.isEmpty() or not geometry.isGeosValid():
                raise QgsProcessingException(f"A linha {feature.id()} está vazia ou inválida.")
            try:
                if geometry.transform(transform) != Qgis.GeometryOperationResult.Success:
                    raise QgsProcessingException(f"Falha ao reprojetar a linha {feature.id()}.")
            except QgsCsException as error:
                raise QgsProcessingException(f"Falha ao reprojetar a linha {feature.id()}.") from error
            for part_number, part in enumerate(geometry.asGeometryCollection(), 1):
                for distance, point, elevation, slope in sample_profile(
                    part, dem.dataProvider(), band, step, remaining, feedback
                ):
                    observation = QgsFeature(fields)
                    observation.setGeometry(QgsGeometry.fromPointXY(point))
                    observation.setAttributes([feature.id(), part_number, distance, elevation, slope])
                    if not sink.addFeature(observation, QgsFeatureSink.FastInsert):
                        raise QgsProcessingException(self.writeFeatureError(sink, parameters, "OUTPUT"))
                    valid_samples += elevation is not None
                    remaining -= 1
            if feature_count > 0:
                feedback.setProgress(100 * (index + 1) / feature_count)
        check_canceled(feedback)
        if remaining == MAX_SAMPLES:
            raise QgsProcessingException("Nenhuma linha com comprimento positivo para amostrar.")
        if valid_samples == 0:
            feedback.pushWarning("Nenhum ponto encontrou uma cota válida no MDT.")
        if not sink.flushBuffer():
            raise QgsProcessingException(self.writeFeatureError(sink, parameters, "OUTPUT"))
        feedback.setProgress(100)
        return {"OUTPUT": destination}


class SoilWaterAlgorithm(TerrainAlgorithm):
    algorithm_id = "soil_water"
    title = "Água disponível no solo"

    def shortHelpString(self):
        return (
            "Calcula a lâmina de água disponível na zona radicular, em milímetros. "
            "A diferença entre os teores volumétricos na capacidade de campo e no ponto "
            "de murcha permanente é multiplicada pela profundidade radicular. Use valores "
            "representativos do perfil. O cálculo pressupõe um perfil homogêneo."
        )

    def initAlgorithm(self, config=None):
        for name, label in (
            ("FIELD_CAPACITY", "Capacidade de campo (% volumétrico)"),
            ("WILTING_POINT", "Ponto de murcha permanente (% volumétrico)"),
        ):
            self.addParameter(QgsProcessingParameterNumber(
                name, label, Qgis.ProcessingNumberParameterType.Double,
                minValue=0.0, maxValue=100.0,
            ))
        self.addParameter(QgsProcessingParameterNumber(
            "ROOT_DEPTH", "Profundidade radicular (m)", Qgis.ProcessingNumberParameterType.Double,
            minValue=0.0,
        ))
        self.addOutput(QgsProcessingOutputNumber("AVAILABLE_MM", "Água disponível (mm)"))

    def processAlgorithm(self, parameters, context, feedback):
        check_canceled(feedback)
        values = [self.parameterAsDouble(parameters, name, context)
                  for name in ("FIELD_CAPACITY", "WILTING_POINT", "ROOT_DEPTH")]
        try:
            water_mm = available_soil_water_mm(*values)
        except ValueError as error:
            raise QgsProcessingException(str(error)) from error
        feedback.pushInfo(f"A zona radicular tem {water_mm:.8g} mm de água disponível.")
        return {"AVAILABLE_MM": water_mm}
