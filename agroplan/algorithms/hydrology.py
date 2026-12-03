"""Optional GRASS-backed hydrologic Processing tools."""

from math import isclose, isfinite
from .safety import validate_output_paths

from qgis.core import (
    Qgis,
    QgsApplication,
    QgsCoordinateTransform,
    QgsCsException,
    QgsProcessingException,
    QgsProcessingMultiStepFeedback,
    QgsProcessingOutputNumber,
    QgsProcessingParameterNumber,
    QgsProcessingParameterPoint,
    QgsProcessingParameterRasterDestination,
    QgsRasterLayer,
)

from .terrain import (
    DEM_HELP,
    TerrainAlgorithm,
    check_canceled,
    positive_number,
    run_child,
    sample_elevation,
    validate_destinations,
)


def grass_algorithm(module, required_parameters):
    registry = QgsApplication.processingRegistry()
    for provider in ("grass", "grass7"):
        algorithm = registry.algorithmById(f"{provider}:{module}")
        if algorithm is None:
            continue
        names = {definition.name() for definition in algorithm.parameterDefinitions()}
        if set(required_parameters) <= names:
            return algorithm.id()
    raise QgsProcessingException(
        f"{module} indisponível ou incompatível no provedor GRASS GIS. "
        "Verifique se o GRASS está instalado e se seu provedor está ativo em Processamento."
    )


class HydrologyAlgorithm(TerrainAlgorithm):
    group_id = "hydrology"
    group_title = "Hidrologia"

    def read_grass_dem(self, parameters, context):
        dem, _ = self.read_dem(parameters, context, single_band=True)
        x_size = positive_number(dem.rasterUnitsPerPixelX(), "Tamanho do pixel X")
        y_size = positive_number(dem.rasterUnitsPerPixelY(), "Tamanho do pixel Y")
        # The QGIS GRASS provider sets its region using a single cell-size value.
        if not isclose(x_size, y_size, rel_tol=1e-8):
            raise QgsProcessingException("Use um MDT de pixels quadrados para preservar a resolução no GRASS.")
        return dem


class WatershedAlgorithm(HydrologyAlgorithm):
    algorithm_id = "watershed"
    title = "Fluxo e bacias de drenagem"
    outputs = (
        ("DIRECTION", "drainage", "Direção de drenagem"),
        ("ACCUMULATION", "accumulation", "Acúmulo de fluxo (células)"),
        ("STREAMS", "stream", "Rede de drenagem"),
        ("BASINS", "basin", "Bacias de drenagem"),
    )

    def shortHelpString(self):
        return (
            "Usa r.watershed do GRASS GIS com direção de fluxo múltipla. Forneça uma extensão "
            "que contenha a área contribuinte, sem recortar o MDT ao limite do talhão. "
            "O limiar é a área mínima de uma bacia externa em número de células. Acumulações "
            "negativas sinalizam possível subestimação do fluxo pelas bordas. O MDT deve ter uma "
            "banda e pixels quadrados. " + DEM_HELP
        )

    def initAlgorithm(self, config=None):
        self.add_dem_parameter(band=False)
        self.addParameter(QgsProcessingParameterNumber(
            "THRESHOLD", "Área mínima da bacia externa (células)", defaultValue=1000, minValue=1
        ))
        for name, _, title in self.outputs:
            self.addParameter(QgsProcessingParameterRasterDestination(
                name, title, optional=True, createByDefault=True
            ))

    def processAlgorithm(self, parameters, context, feedback):
        check_canceled(feedback)
        validate_output_paths(self, parameters, context, inputs=("DEM",),
                              outputs=tuple(name for name, _, _ in self.outputs))
        dem = self.read_grass_dem(parameters, context)
        threshold = self.parameterAsInt(parameters, "THRESHOLD", context)
        if not 1 <= threshold <= dem.width() * dem.height():
            raise QgsProcessingException("O limiar deve estar entre 1 e o número de células do MDT.")
        requested = {}
        for name, backend_name, _ in self.outputs:
            destination = self.parameterAsOutputLayer(parameters, name, context)
            if destination:
                requested[name] = (backend_name, destination)
        if not requested:
            raise QgsProcessingException("Escolha pelo menos um raster de saída.")
        validate_destinations(dem, [destination for _, destination in requested.values()])

        backend_parameters = {"elevation": dem, "threshold": threshold}
        backend_parameters.update(dict(requested.values()))
        backend_id = grass_algorithm("r.watershed", backend_parameters)
        result = run_child(backend_id, backend_parameters, context, feedback)
        outputs = {}
        for name, (backend_name, _) in requested.items():
            path = result.get(backend_name)
            if not path or not QgsRasterLayer(path, name).isValid():
                raise QgsProcessingException(f"O GRASS não gerou o raster {name}. Consulte o registro de processamento.")
            outputs[name] = path
        return outputs


class SurfaceStorageAlgorithm(HydrologyAlgorithm):
    algorithm_id = "surface_storage"
    title = "Armazenamento superficial"

    def shortHelpString(self):
        return (
            "Usa r.lake do GRASS GIS para preencher células abaixo da cota informada "
            "e conectadas ao ponto inicial. O raster contém a lâmina em metros. O volume "
            "geométrico soma a lâmina positiva vezes a área de cada célula. Informe uma cota "
            "no mesmo datum do MDT, de banda única e pixels quadrados. Os resultados representam "
            "um cenário de nível fixo e dependem da extensão e da resolução do MDT. "
            "Infiltração, dinâmica de chuva e água disponível no solo exigem dados próprios. "
            + DEM_HELP
        )

    def initAlgorithm(self, config=None):
        self.add_dem_parameter(band=False)
        self.addParameter(QgsProcessingParameterPoint("POINT", "Ponto inicial do preenchimento"))
        self.addParameter(QgsProcessingParameterNumber(
            "WATER_LEVEL", "Cota da superfície da água (m)", Qgis.ProcessingNumberParameterType.Double
        ))
        self.addParameter(QgsProcessingParameterRasterDestination("DEPTH", "Lâmina de água (m)"))
        self.addOutput(QgsProcessingOutputNumber("VOLUME_M3", "Volume geométrico (m³)"))
        self.addOutput(QgsProcessingOutputNumber("WET_AREA_M2", "Área preenchida (m²)"))

    def processAlgorithm(self, parameters, context, feedback):
        check_canceled(feedback)
        validate_output_paths(self, parameters, context, inputs=("DEM",), outputs=("DEPTH",))
        dem = self.read_grass_dem(parameters, context)
        level = self.parameterAsDouble(parameters, "WATER_LEVEL", context)
        if not isfinite(level):
            raise QgsProcessingException("A cota da superfície da água deve ser finita.")
        point = self.parameterAsPoint(parameters, "POINT", context)
        point_crs = self.parameterAsPointCrs(parameters, "POINT", context)
        if point.isEmpty() or not all(isfinite(coordinate) for coordinate in (point.x(), point.y())):
            raise QgsProcessingException("Informe um ponto inicial com coordenadas válidas.")
        if point_crs.isValid() and point_crs != dem.crs():
            transform = QgsCoordinateTransform(point_crs, dem.crs(), context.transformContext())
            try:
                point = transform.transform(point)
            except QgsCsException as error:
                raise QgsProcessingException("Falha ao reprojetar o ponto inicial para o SRC do MDT.") from error
        seed_elevation = sample_elevation(dem.dataProvider(), point, 1)
        if seed_elevation is None or seed_elevation >= level:
            raise QgsProcessingException("Escolha um ponto com cota válida no MDT e abaixo do nível da água.")

        destination = self.parameterAsOutputLayer(parameters, "DEPTH", context)
        validate_destinations(dem, [destination])
        backend_parameters = {
            "elevation": dem, "water_level": level,
            "coordinates": f"{point.x():.17g},{point.y():.17g}", "lake": destination,
        }
        backend_id = grass_algorithm("r.lake", backend_parameters)
        steps = QgsProcessingMultiStepFeedback(2, feedback)
        lake = run_child(backend_id, backend_parameters, context, steps)
        depth_path = lake.get("lake")
        depth = QgsRasterLayer(depth_path or "", "Lâmina de água")
        if not depth.isValid():
            raise QgsProcessingException("O GRASS não gerou o raster de lâmina. Consulte o registro de processamento.")
        steps.setCurrentStep(1)
        volume = run_child("native:rastersurfacevolume", {
            "INPUT": depth, "BAND": 1, "LEVEL": 0.0, "METHOD": 0,
        }, context, steps)
        if not all(isfinite(volume[key]) for key in ("VOLUME", "AREA")):
            raise QgsProcessingException("O cálculo de armazenamento excede o intervalo numérico.")
        feedback.pushInfo(
            f"Volume geométrico de {volume['VOLUME']:.8g} m³ em {volume['AREA']:.8g} m²."
        )
        return {"DEPTH": depth_path, "VOLUME_M3": volume["VOLUME"], "WET_AREA_M2": volume["AREA"]}
