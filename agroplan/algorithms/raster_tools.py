"""Independent tools that prepare single-band elevation rasters."""

import os
from collections import deque
from contextlib import ExitStack
from dataclasses import dataclass
from math import isfinite, isqrt
from pathlib import Path
from sys import float_info
from tempfile import TemporaryDirectory

import numpy as np
from osgeo import gdal, ogr
from qgis.core import (
    Qgis,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsCsException,
    QgsFeatureRequest,
    QgsProcessingException,
    QgsProcessingOutputNumber,
    QgsProcessingParameterEnum,
    QgsProcessingParameterExtent,
    QgsProcessingParameterFeatureSource,
    QgsProcessingParameterMultipleLayers,
    QgsProcessingParameterNumber,
    QgsProcessingParameterRasterDestination,
    QgsProcessingParameterRasterLayer,
)

from ..core.path_safety import assert_distinct_paths
from ..core.raster_math import MAX_PIXELS, RasterGrid, overview_levels
from .safety import validate_output_paths
from .terrain import TerrainAlgorithm, check_canceled, positive_number, require_metric_crs


DOUBLE = Qgis.ProcessingNumberParameterType.Double
INTEGER = Qgis.ProcessingNumberParameterType.Integer
RESAMPLING = ("near", "bilinear", "average", "min", "max", "med")
RESAMPLING_LABELS = ("Vizinho mais próximo", "Bilinear", "Média", "Mínimo", "Máximo", "Mediana")
INPUT_HELP = (
    " Use MDT de banda única em grade sem rotação, com SRC projetado e cotas em metros. "
    "A saída é um GeoTIFF de ponto flutuante com NoData."
)
MAX_FILL_PIXELS = 4_000_000
MAX_MOSAIC_INPUTS = 64
MAX_MOSAIC_INPUT_PIXELS = 4 * MAX_PIXELS
MAX_FILTER_WINDOW = 15
MAX_FILTER_WORK = 600_000_000
MAX_MASK_VERTICES = 1_000_000
BLOCK_SIZE = 512


@dataclass
class RasterInput:
    dataset: object
    grid: RasterGrid
    crs: QgsCoordinateReferenceSystem
    vertical_crs: QgsCoordinateReferenceSystem
    projection: str

    @property
    def band(self):
        return self.dataset.GetRasterBand(1)


def close_dataset(dataset):
    close = getattr(dataset, "Close", None)
    if close is not None:
        return close()
    return dataset.FlushCache()


def gdal_ok(status, message):
    if status not in (None, gdal.CE_None):
        raise QgsProcessingException(message)


def projection_with_vertical(horizontal, vertical):
    if not vertical.isValid():
        return horizontal.toWkt()
    compound, error = QgsCoordinateReferenceSystem.createCompoundCrs(horizontal, vertical)
    if not compound.isValid():
        raise QgsProcessingException(f"Falha ao preservar o SRC vertical. {error}")
    return compound.toWkt(Qgis.CrsWktVariant.Wkt2_2019)


def read_raster(layer, resources):
    if layer is None or not layer.isValid() or layer.providerType() != "gdal":
        raise QgsProcessingException("Selecione um MDT de banda única compatível com GDAL.")
    require_metric_crs(layer.crs(), "MDT")
    provider = layer.dataProvider()
    if provider.userNoDataValues(1) or (provider.sourceHasNoDataValue(1) and not provider.useSourceNoDataValue(1)):
        raise QgsProcessingException('As opções NoData foram alteradas apenas na camada. '
                                     'Exporte essas opções para um raster antes deste cálculo.')
    dataset = gdal.OpenEx(layer.source(), gdal.OF_RASTER | gdal.OF_READONLY)
    if dataset is None:
        raise QgsProcessingException("O GDAL não conseguiu abrir o MDT.")
    resources.callback(close_dataset, dataset)
    if dataset.RasterCount != 1:
        raise QgsProcessingException("Use um MDT com apenas uma banda de elevação.")
    band = dataset.GetRasterBand(1)
    if gdal.DataTypeIsComplex(band.DataType):
        raise QgsProcessingException("A banda deve conter cotas reais.")
    if band.GetScale() not in (None, 1) or band.GetOffset() not in (None, 0):
        raise QgsProcessingException("Exporte o MDT com escala e deslocamento já aplicados às cotas.")
    unit = band.GetUnitType().strip().lower()
    if unit and unit not in {"m", "metre", "metres", "meter", "meters", "metro", "metros"}:
        raise QgsProcessingException("A unidade declarada da banda de elevação deve ser metro.")
    projection = dataset.GetProjectionRef()
    dataset_crs = QgsCoordinateReferenceSystem()
    dataset_crs.createFromWkt(projection)
    horizontal = layer.crs().horizontalCrs()
    if dataset_crs.horizontalCrs() != horizontal:
        raise QgsProcessingException("Exporte o MDT com o SRC da camada gravado no arquivo.")
    vertical = dataset_crs.verticalCrs()
    layer_vertical = layer.verticalCrs()
    for vertical_system in (vertical, layer_vertical):
        if vertical_system.isValid() and vertical_system.mapUnits() != Qgis.DistanceUnit.Meters:
            raise QgsProcessingException("Use um SRC vertical em metros.")
    if layer_vertical.isValid():
        if vertical.isValid() and vertical != layer_vertical:
            raise QgsProcessingException("O SRC vertical da camada e o do arquivo devem coincidir.")
        if not vertical.isValid():
            vertical = layer_vertical
            projection = projection_with_vertical(horizontal, vertical)
    transform = dataset.GetGeoTransform(can_return_null=True)
    if transform is None:
        raise QgsProcessingException("O MDT precisa de uma geotransformação gravada.")
    return RasterInput(dataset, RasterGrid(dataset.RasterXSize, dataset.RasterYSize, transform),
                       horizontal, vertical, projection)


def require_common_vertical(first, second):
    if first.vertical_crs.isValid() and second.vertical_crs.isValid() and first.vertical_crs != second.vertical_crs:
        raise QgsProcessingException("Use MDTs no mesmo datum vertical.")


def check_gdal_dependencies(sources, destination):
    dependencies = {}
    for source in sources:
        for path in source.dataset.GetFileList() or ():
            if Path(path).is_file():
                dependencies[path] = path
    assert_distinct_paths(dependencies, {"OUTPUT": str(destination)})


def read_array(band, col, row, width, height):
    pixels = band.ReadAsArray(col, row, width, height, buf_type=gdal.GDT_Float64)
    if pixels is None:
        raise QgsProcessingException("Falha na leitura das cotas do raster.")
    mask_flags = band.GetMaskFlags()
    if not mask_flags & gdal.GMF_ALL_VALID:
        mask = band.GetMaskBand().ReadAsArray(col, row, width, height)
        if mask is None:
            raise QgsProcessingException("Falha na leitura da máscara NoData do raster.")
        pixels[mask == 0] = np.nan
    nodata = band.GetNoDataValue()
    if nodata is not None and isfinite(nodata) and not mask_flags & gdal.GMF_NODATA:
        pixels[pixels == nodata] = np.nan
    pixels[~np.isfinite(pixels)] = np.nan
    return pixels


def write_array(band, col, row, pixels):
    gdal_ok(band.WriteArray(pixels, col, row), "Falha ao gravar as cotas do raster.")


def windows(grid, size=BLOCK_SIZE):
    for row in range(0, grid.height, size):
        for col in range(0, grid.width, size):
            yield col, row, min(size, grid.width - col), min(size, grid.height - row)


def gdal_progress(feedback, base=0, span=100):
    def progress(fraction, message, data):
        if feedback.isCanceled():
            return 0
        feedback.setProgress(base + span * fraction)
        return 1
    return progress


def create_tiff(path, grid, projection):
    raster = gdal.GetDriverByName("GTiff").Create(
        str(path), grid.width, grid.height, 1, gdal.GDT_Float64,
        options=["TILED=YES", "COMPRESS=DEFLATE", "PREDICTOR=3", "BIGTIFF=IF_SAFER"],
    )
    if raster is None:
        raise QgsProcessingException("Não foi possível criar o GeoTIFF.")
    try:
        gdal_ok(raster.SetGeoTransform(grid.transform), "Falha ao gravar a grade.")
        gdal_ok(raster.SetProjection(projection), "Falha ao gravar o SRC.")
        band = raster.GetRasterBand(1)
        gdal_ok(band.SetNoDataValue(float("nan")), "Falha ao registrar NoData.")
        gdal_ok(band.SetUnitType("m"), "Falha ao registrar a unidade de elevação.")
    except Exception:
        close_dataset(raster)
        raise
    return raster


def new_raster(destination, grid, projection, feedback, write):
    check_canceled(feedback)
    # Associated files from earlier rasters may contain conflicting masks or georeferencing.
    sidecars = [Path(str(destination) + suffix) for suffix in (".ovr", ".aux.xml", ".msk")]
    sidecars.extend(destination.with_suffix(suffix) for suffix in (".tfw", ".tifw", ".wld", ".tab"))
    if any(path.exists() for path in sidecars):
        raise QgsProcessingException("Já há arquivos auxiliares neste destino. Escolha outro GeoTIFF.")
    with TemporaryDirectory(prefix="agroplan-", dir=destination.parent) as directory:
        staged = Path(directory) / "result.tif"
        raster = create_tiff(staged, grid, projection)
        try:
            result = write(raster)
            check_canceled(feedback)
            gdal_ok(raster.FlushCache(), "Falha ao finalizar o GeoTIFF.")
        finally:
            close_dataset(raster)
            raster = None
        check_canceled(feedback)
        os.replace(staged, destination)
    feedback.setProgress(100)
    return result or {}


def copy_pixels(source, grid, target, feedback, *, source_offset=(0, 0), mask=None, offset=0.0,
                progress=99, start_progress=0):
    src, dst = source.band, target.GetRasterBand(1)
    count = 0
    for col, row, width, height in windows(grid):
        check_canceled(feedback)
        pixels = read_array(src, col + source_offset[0], row + source_offset[1], width, height)
        if mask is not None:
            selected = mask.ReadAsArray(col, row, width, height)
            if selected is None:
                raise QgsProcessingException("Falha na leitura da máscara de recorte.")
            pixels[selected == 0] = np.nan
        if offset:
            with np.errstate(over="raise", invalid="raise"):
                pixels += offset
        write_array(dst, col, row, pixels)
        count += width * height
        feedback.setProgress(start_progress + (progress - start_progress) * count / (grid.width * grid.height))


def warp_raster(source, target, method, feedback):
    # Normalize masked and nonfinite samples before an interpolation kernel can use them.
    working_path = Path(target.GetDescription()).with_name("normalized.tif")
    normalized = create_tiff(working_path, source.grid, source.projection)
    try:
        copy_pixels(source, source.grid, normalized, feedback, progress=35)
        gdal_ok(normalized.FlushCache(), "Falha ao preparar o MDT para reamostragem.")
        check_canceled(feedback)
        options = gdal.WarpOptions(
            options=["-novshift"], resampleAlg=method, dstNodata=float("nan"),
            overviewLevel="NONE", copyMetadata=False, warpMemoryLimit=32,
            warpOptions=["INIT_DEST=NO_DATA"], callback=gdal_progress(feedback, 35, 64),
        )
        success = gdal.Warp(target, normalized, options=options)
        check_canceled(feedback)
        if not success:
            raise QgsProcessingException("O GDAL não conseguiu reamostrar a superfície.")
    finally:
        close_dataset(normalized)
        normalized = None


class RasterAlgorithm(TerrainAlgorithm):
    group_id = "raster_preparation"
    group_title = "Preparação de MDT"
    raster_parameters = (("DEM", "MDT"),)
    extra_input_names = ()

    def initAlgorithm(self, config=None):
        for name, label in self.raster_parameters:
            self.addParameter(QgsProcessingParameterRasterLayer(name, label))
        self.addParameter(QgsProcessingParameterRasterDestination("OUTPUT", "GeoTIFF de saída"))

    def input_layers(self, parameters, context):
        return [self.parameterAsRasterLayer(parameters, name, context) for name, _ in self.raster_parameters]

    def raster_input_names(self):
        return tuple(name for name, _ in self.raster_parameters)

    def processAlgorithm(self, parameters, context, feedback):
        check_canceled(feedback)
        validate_output_paths(self, parameters, context,
                              inputs=self.raster_input_names() + self.extra_input_names, outputs=("OUTPUT",))
        destination = self.parameterAsOutputLayer(parameters, "OUTPUT", context)
        path = Path(destination).expanduser().absolute()
        if path.suffix.lower() not in (".tif", ".tiff"):
            raise QgsProcessingException("Selecione um arquivo GeoTIFF (.tif ou .tiff) para a saída.")
        try:
            with ExitStack() as resources:
                sources = [read_raster(layer, resources) for layer in self.input_layers(parameters, context)]
                check_gdal_dependencies(sources, path)
                extra_outputs = self.compute(sources, path, parameters, context, feedback)
        except FloatingPointError as error:
            raise QgsProcessingException("O cálculo raster excede o intervalo numérico.") from error
        except (ValueError, OSError, RuntimeError) as error:
            check_canceled(feedback)
            raise QgsProcessingException(str(error)) from error
        return {"OUTPUT": destination, **extra_outputs}

    def add_number(self, name, label, kind, default, minimum, maximum=None):
        bounds = {"minValue": minimum}
        if maximum is not None:
            bounds["maxValue"] = maximum
        self.addParameter(QgsProcessingParameterNumber(name, label, kind, defaultValue=default, **bounds))

    def add_resampling(self, default):
        self.addParameter(QgsProcessingParameterEnum(
            "METHOD", "Reamostragem", options=list(RESAMPLING_LABELS), defaultValue=default
        ))

    def resampling_method(self, parameters, context):
        method = self.parameterAsEnum(parameters, "METHOD", context)
        if not 0 <= method < len(RESAMPLING):
            raise QgsProcessingException("Selecione um método de reamostragem válido.")
        return RESAMPLING[method]


class ResampleDtmAlgorithm(RasterAlgorithm):
    algorithm_id = "resample_dtm"
    title = "Reamostrar MDT"

    def initAlgorithm(self, config=None):
        super().initAlgorithm(config)
        self.add_number("RESOLUTION", "Tamanho da célula de saída (m)", DOUBLE, 5.0, 0.0)
        self.add_resampling(2)

    def shortHelpString(self):
        return ("Altera o tamanho da célula com GDAL, mantendo o canto superior esquerdo. "
                "A grade cobre toda a extensão original e pode ultrapassá-la em até uma célula."
                + INPUT_HELP)

    def compute(self, sources, destination, parameters, context, feedback):
        source, = sources
        resolution = positive_number(self.parameterAsDouble(parameters, "RESOLUTION", context), "Resolução")
        grid = source.grid.resampled(resolution)
        method = self.resampling_method(parameters, context)
        return new_raster(destination, grid, source.projection, feedback,
                          lambda target: warp_raster(source, target, method, feedback))


class AlignDtmAlgorithm(RasterAlgorithm):
    algorithm_id = "align_dtm"
    title = "Alinhar grades de MDT"
    raster_parameters = (("DEM", "MDT para alinhar"), ("REFERENCE", "MDT de referência"))

    def initAlgorithm(self, config=None):
        super().initAlgorithm(config)
        self.add_resampling(1)

    def shortHelpString(self):
        return ("Reamostra o MDT para o SRC e a grade exata da referência, incluindo origem, "
                "resolução, extensão e número de linhas e colunas. Confirme que as cotas dos "
                "dois MDTs usam o mesmo datum vertical." + INPUT_HELP)

    def compute(self, sources, destination, parameters, context, feedback):
        source, reference = sources
        require_common_vertical(source, reference)
        method = self.resampling_method(parameters, context)
        projection = projection_with_vertical(reference.crs, source.vertical_crs)
        return new_raster(destination, reference.grid, projection, feedback,
                          lambda target: warp_raster(source, target, method, feedback))


class ShiftElevationAlgorithm(RasterAlgorithm):
    algorithm_id = "shift_elevation"
    title = "Deslocar cotas do MDT"

    def initAlgorithm(self, config=None):
        super().initAlgorithm(config)
        self.add_number("OFFSET", "Deslocamento vertical (m)", DOUBLE, 0.0, -float_info.max)

    def shortHelpString(self):
        return ("Soma um deslocamento uniforme às cotas válidas. Valores negativos reduzem a cota. "
                "A operação mantém a grade e pressupõe um deslocamento constante já conhecido." + INPUT_HELP)

    def compute(self, sources, destination, parameters, context, feedback):
        source, = sources
        offset = self.parameterAsDouble(parameters, "OFFSET", context)
        if not isfinite(offset):
            raise QgsProcessingException("O deslocamento deve ser finito.")
        return new_raster(destination, source.grid, source.projection, feedback,
                          lambda target: copy_pixels(source, source.grid, target, feedback, offset=offset))

class SmoothDtmAlgorithm(RasterAlgorithm):
    algorithm_id = "smooth_dtm"
    title = "Suavizar MDT"

    def initAlgorithm(self, config=None):
        super().initAlgorithm(config)
        self.add_number("WINDOW", "Lado ímpar da janela (células)", INTEGER, 3, 3, MAX_FILTER_WINDOW)
        self.addParameter(QgsProcessingParameterEnum(
            "METHOD", "Filtro", options=["Média", "Mediana"], defaultValue=1
        ))

    def shortHelpString(self):
        return ("Suaviza as cotas com média ou mediana móvel em uma janela quadrada ímpar de "
                "3 a 15 células. Apenas vizinhos válidos participam e células NoData permanecem vazias."
                + INPUT_HELP)

    def compute(self, sources, destination, parameters, context, feedback):
        source, = sources
        size = self.parameterAsInt(parameters, "WINDOW", context)
        if size % 2 != 1 or not 3 <= size <= MAX_FILTER_WINDOW:
            raise QgsProcessingException("Informe uma janela ímpar de 3 a 15 células.")
        grid = source.grid
        cells = grid.width * grid.height
        if cells * size * size > MAX_FILTER_WORK:
            raise QgsProcessingException("Reduza a janela ou recorte o MDT para limitar o trabalho do filtro.")
        reducer = (np.nanmean, np.nanmedian)[self.parameterAsEnum(parameters, "METHOD", context)]
        radius = size // 2
        tile = min(256, isqrt(2_000_000 // (size * size)))

        def smooth(target):
            processed = 0
            src, dst = source.band, target.GetRasterBand(1)
            for col, row, width, height in windows(grid, tile):
                check_canceled(feedback)
                left, top = max(col - radius, 0), max(row - radius, 0)
                right, bottom = min(col + width + radius, grid.width), min(row + height + radius, grid.height)
                expanded = read_array(src, left, top, right - left, bottom - top)
                padded = np.pad(expanded, (
                    (top - row + radius, row + height + radius - bottom),
                    (left - col + radius, col + width + radius - right),
                ), constant_values=np.nan)
                valid = np.isfinite(padded[radius:radius + height, radius:radius + width])
                result = np.full((height, width), np.nan)
                if valid.any():
                    views = np.lib.stride_tricks.sliding_window_view(padded, (size, size))
                    with np.errstate(over="raise", invalid="raise"):
                        result[valid] = reducer(views[valid], axis=(-2, -1))
                write_array(dst, col, row, result)
                processed += width * height
                feedback.setProgress(99 * processed / cells)

        return new_raster(destination, grid, source.projection, feedback, smooth)


def polygon_dataset(source, crs, context, feedback):
    if source is None or not source.sourceCrs().isValid():
        raise QgsProcessingException("Selecione polígonos de recorte com SRC válido.")
    source.setInvalidGeometryCheck(Qgis.InvalidGeometryCheck.NoCheck)
    transform = QgsCoordinateTransform(source.sourceCrs(), crs, context.transformContext())
    driver = ogr.GetDriverByName("MEM") or ogr.GetDriverByName("Memory")
    vector = driver.CreateDataSource("")
    layer = vector.CreateLayer("mask", geom_type=ogr.wkbMultiPolygon)
    vertex_count = 0
    for feature in source.getFeatures(QgsFeatureRequest().setNoAttributes()):
        check_canceled(feedback)
        polygon = feature.geometry()
        if polygon.isEmpty() or not polygon.isGeosValid():
            raise QgsProcessingException(f"O polígono {feature.id()} está vazio ou inválido.")
        polygon.convertToStraightSegment()
        vertex_count += polygon.constGet().nCoordinates()
        if vertex_count > MAX_MASK_VERTICES:
            raise QgsProcessingException("A máscara de recorte excede o limite de vértices.")
        try:
            if polygon.transform(transform) != Qgis.GeometryOperationResult.Success:
                raise QgsProcessingException(f"Falha ao reprojetar o polígono {feature.id()}.")
        except QgsCsException as error:
            raise QgsProcessingException(f"Falha ao reprojetar o polígono {feature.id()}.") from error
        polygon.convertToMultiType()
        ogr_polygon = ogr.CreateGeometryFromWkb(bytes(polygon.asWkb()))
        if ogr_polygon is None:
            raise QgsProcessingException("Falha ao converter a geometria de recorte.")
        item = ogr.Feature(layer.GetLayerDefn())
        gdal_ok(item.SetGeometry(ogr_polygon), "Falha ao preparar a geometria de recorte.")
        gdal_ok(layer.CreateFeature(item), "Falha ao gravar a geometria de recorte.")
    if layer.GetFeatureCount() == 0:
        raise QgsProcessingException("A máscara de recorte está vazia.")
    return vector, layer


def intersect_bounds(first, second):
    return (max(first[0], second[0]), max(first[1], second[1]),
            min(first[2], second[2]), min(first[3], second[3]))


class ClipDtmAlgorithm(RasterAlgorithm):
    algorithm_id = "clip_dtm"
    title = "Recortar MDT"
    extra_input_names = ("MASK",)

    def initAlgorithm(self, config=None):
        super().initAlgorithm(config)
        self.addParameter(QgsProcessingParameterExtent("EXTENT", "Extensão de recorte", optional=True))
        self.addParameter(QgsProcessingParameterFeatureSource(
            "MASK", "Máscara poligonal", [Qgis.ProcessingSourceType.VectorPolygon], optional=True
        ))

    def shortHelpString(self):
        return ("Recorta por extensão, por polígonos ou pela interseção dos dois. A extensão de saída "
                "é ajustada às bordas das células originais. Com máscara, preserva células cujo centro "
                "está na área selecionada, respeitando as ilhas." + INPUT_HELP)

    def compute(self, sources, destination, parameters, context, feedback):
        source, = sources
        extent = self.parameterAsExtent(parameters, "EXTENT", context, source.crs)
        mask_source = self.parameterAsSource(parameters, "MASK", context)
        if extent.isEmpty() and mask_source is None:
            raise QgsProcessingException("Informe uma extensão ou uma máscara poligonal para recortar.")
        bounds = source.grid.bounds
        if not extent.isEmpty():
            bounds = intersect_bounds(bounds, (extent.xMinimum(), extent.yMinimum(),
                                               extent.xMaximum(), extent.yMaximum()))
        if mask_source is not None:
            vector, mask_layer = polygon_dataset(mask_source, source.crs, context, feedback)
            west, east, south, north = mask_layer.GetExtent()
            bounds = intersect_bounds(bounds, (west, south, east, north))
        col, row, width, height = source.grid.window(bounds)
        grid = source.grid.subset(col, row, width, height)

        def clip(target):
            mask = None
            if mask_source is not None:
                mask = gdal.GetDriverByName("MEM").Create("", width, height, 1, gdal.GDT_Byte)
                mask.SetGeoTransform(grid.transform)
                # The vector and raster are already in the MDT coordinate space.
                status = gdal.RasterizeLayer(mask, [1], mask_layer, burn_values=[1],
                                             callback=gdal_progress(feedback, span=10))
                check_canceled(feedback)
                gdal_ok(status, "Falha na rasterização da máscara de recorte.")
            copy_pixels(source, grid, target, feedback, source_offset=(col, row),
                        mask=mask.GetRasterBand(1) if mask is not None else None,
                        start_progress=10 if mask is not None else 0)

        return new_raster(destination, grid, source.projection, feedback, clip)


class MosaicDtmAlgorithm(RasterAlgorithm):
    algorithm_id = "mosaic_dtm"
    title = "Montar mosaico de MDTs"
    raster_parameters = ()

    def initAlgorithm(self, config=None):
        super().initAlgorithm(config)
        self.addParameter(QgsProcessingParameterMultipleLayers(
            "INPUTS", "MDTs na ordem de prioridade", Qgis.ProcessingSourceType.Raster
        ))

    def input_layers(self, parameters, context):
        layers = self.parameterAsLayerList(parameters, "INPUTS", context)
        if not 1 <= len(layers) <= MAX_MOSAIC_INPUTS:
            raise QgsProcessingException(f"Escolha entre 1 e {MAX_MOSAIC_INPUTS} MDTs para o mosaico.")
        return layers

    def raster_input_names(self):
        return ("INPUTS",)

    def shortHelpString(self):
        return ("Une MDTs no mesmo SRC e na mesma grade. A última cota válida na ordem das entradas "
                "tem prioridade nas sobreposições. Células sem cobertura permanecem NoData." + INPUT_HELP)

    def compute(self, sources, destination, parameters, context, feedback):
        reference = sources[0]
        vertical_reference = next((source for source in sources if source.vertical_crs.isValid()), reference)
        offsets = []
        cells = 0
        for source in sources:
            check_canceled(feedback)
            if source.crs != reference.crs:
                raise QgsProcessingException("Reprojete os MDTs para o mesmo SRC antes de montar o mosaico.")
            require_common_vertical(vertical_reference, source)
            offsets.append(reference.grid.offset_of(source.grid))
            cells += source.grid.width * source.grid.height
        if cells > MAX_MOSAIC_INPUT_PIXELS:
            raise QgsProcessingException("As entradas excedem 100 milhões de células. Recorte os MDTs.")
        left = min(col for col, _ in offsets)
        top = min(row for _, row in offsets)
        right = max(col + source.grid.width for source, (col, _) in zip(sources, offsets))
        bottom = max(row + source.grid.height for source, (_, row) in zip(sources, offsets))
        grid = reference.grid.subset(left, top, right - left, bottom - top)

        def mosaic(target):
            band = target.GetRasterBand(1)
            gdal_ok(band.Fill(float("nan")), "Falha ao inicializar o mosaico.")
            processed = 0
            for source, (x, y) in zip(sources, offsets):
                src = source.band
                for col, row, width, height in windows(source.grid):
                    check_canceled(feedback)
                    data = read_array(src, col, row, width, height)
                    valid = np.isfinite(data)
                    if valid.any():
                        sx, sy = col + x - left, row + y - top
                        previous = read_array(band, sx, sy, width, height)
                        previous[valid] = data[valid]
                        write_array(band, sx, sy, previous)
                    processed += width * height
                    feedback.setProgress(99 * processed / cells)

        return new_raster(destination, grid, vertical_reference.projection, feedback, mosaic)


class CompareDtmAlgorithm(RasterAlgorithm):
    algorithm_id = "compare_dtm"
    title = "Comparar MDTs"
    raster_parameters = (("BEFORE", "MDT anterior"), ("AFTER", "MDT posterior"))

    def initAlgorithm(self, config=None):
        super().initAlgorithm(config)
        self.addOutput(QgsProcessingOutputNumber("CUT_M3", "Corte (m³)"))
        self.addOutput(QgsProcessingOutputNumber("FILL_M3", "Aterro (m³)"))
        self.addOutput(QgsProcessingOutputNumber("VALID_PIXELS", "Células comparadas"))

    def shortHelpString(self):
        return ("Subtrai a cota anterior da posterior. Valores positivos indicam aterro e negativos "
                "indicam corte. Os volumes são magnitudes separadas, calculadas sobre células "
                "válidas em ambos os MDTs. Use grades idênticas e o mesmo datum vertical." + INPUT_HELP)

    def compute(self, sources, destination, parameters, context, feedback):
        before, after = sources
        require_common_vertical(before, after)
        grid = before.grid
        if after.crs != before.crs or after.grid != grid:
            raise QgsProcessingException("As grades e o SRC devem coincidir. Use Alinhar grades de MDT.")

        def compare(target):
            first, second, output = before.band, after.band, target.GetRasterBand(1)
            added, removed, paired, processed = 0.0, 0.0, 0, 0
            for col, row, width, height in windows(grid):
                check_canceled(feedback)
                initial = read_array(first, col, row, width, height)
                final = read_array(second, col, row, width, height)
                with np.errstate(over="raise", invalid="raise"):
                    delta = final - initial
                    valid = np.isfinite(delta)
                    added += float(delta[delta > 0].sum())
                    removed -= float(delta[delta < 0].sum())
                paired += int(valid.sum())
                write_array(output, col, row, delta)
                processed += width * height
                feedback.setProgress(99 * processed / (grid.width * grid.height))
            cut, fill = removed * grid.pixel_area, added * grid.pixel_area
            if not isfinite(cut) or not isfinite(fill):
                raise QgsProcessingException("O volume de corte ou aterro excede o intervalo numérico.")
            if not paired:
                feedback.pushWarning("Nenhuma célula tem cotas válidas nos dois MDTs.")
            feedback.pushInfo(f"Corte de {cut:.8g} m³ e aterro de {fill:.8g} m³ em {paired} células.")
            return {"CUT_M3": cut, "FILL_M3": fill, "VALID_PIXELS": paired}

        return new_raster(destination, grid, before.crs.toWkt(), feedback, compare)


class BuildOverviewsAlgorithm(RasterAlgorithm):
    algorithm_id = "build_overviews"
    title = "Criar pirâmides em cópia do MDT"

    def initAlgorithm(self, config=None):
        super().initAlgorithm(config)
        self.add_number("LEVELS", "Quantidade máxima de níveis (potências de 2)", INTEGER, 4, 1, 8)

    def shortHelpString(self):
        return ("Copia a grade e as cotas para GeoTIFF com pirâmides internas por média. "
                "Os fatores dobram a cada nível até o limite escolhido ou uma célula." + INPUT_HELP)

    def compute(self, sources, destination, parameters, context, feedback):
        source, = sources
        grid = source.grid
        limit = self.parameterAsInt(parameters, "LEVELS", context)
        if not 1 <= limit <= 8:
            raise QgsProcessingException("Escolha entre 1 e 8 níveis de pirâmide.")
        factors = overview_levels(grid.width, grid.height, limit)

        def build(target):
            copy_pixels(source, grid, target, feedback, progress=65)
            if factors:
                status = target.BuildOverviews("AVERAGE", factors, callback=gdal_progress(feedback, 65, 34))
                check_canceled(feedback)
                gdal_ok(status, "Falha ao criar as pirâmides no GeoTIFF de saída.")

        return new_raster(destination, grid, source.projection, feedback, build)


def eligible_gaps(missing, limit, feedback):
    """Return four-connected interior components with no more than limit cells."""
    height, width = missing.shape
    outstanding = missing.ravel().copy()
    result = np.zeros(outstanding.size, dtype=bool)
    visited = 0
    for start in np.flatnonzero(outstanding):
        if not outstanding[start]:
            continue
        check_canceled(feedback)
        pending = deque([int(start)])
        outstanding[start] = False
        component = []
        edge = False
        while pending:
            index = pending.popleft()
            visited += 1
            if visited % 4096 == 0:
                check_canceled(feedback)
            row, col = divmod(index, width)
            edge |= row == 0 or row == height - 1 or col == 0 or col == width - 1
            if not edge and len(component) <= limit:
                component.append(index)
            for use, neighbor in (
                (row > 0, index - width), (row < height - 1, index + width),
                (col > 0, index - 1), (col < width - 1, index + 1),
            ):
                if use and outstanding[neighbor]:
                    outstanding[neighbor] = False
                    pending.append(neighbor)
        if not edge and len(component) <= limit:
            result[component] = True
    return result.reshape(missing.shape)


class FillDtmGapsAlgorithm(RasterAlgorithm):
    algorithm_id = "fill_dtm_gaps"
    title = "Preencher falhas no MDT"

    def initAlgorithm(self, config=None):
        super().initAlgorithm(config)
        self.add_number("SEARCH_DISTANCE", "Distância máxima de busca (pixels)", INTEGER, 5, 1, 64)
        self.add_number("MAX_HOLE_PIXELS", "Tamanho máximo de cada falha (células)", INTEGER, 16, 1, 10000)

    def shortHelpString(self):
        return ("Estima cotas com GDAL a partir dos pixels válidos vizinhos. Aplica somente aos "
                "grupos NoData com conexão pelos lados, dentro do limite de tamanho e sem contato "
                "com a borda. A busca é limitada em pixels e a grade tem até quatro milhões de células."
                + INPUT_HELP)

    def compute(self, sources, destination, parameters, context, feedback):
        source, = sources
        grid = source.grid
        if grid.width * grid.height > MAX_FILL_PIXELS:
            raise QgsProcessingException("Recorte o MDT para até quatro milhões de células antes de preencher falhas.")
        distance = self.parameterAsInt(parameters, "SEARCH_DISTANCE", context)
        limit = self.parameterAsInt(parameters, "MAX_HOLE_PIXELS", context)
        if not 1 <= distance <= 64 or not 1 <= limit <= 10000:
            raise QgsProcessingException("Use distância entre 1 e 64 pixels e limite entre 1 e 10.000 células.")
        original = read_array(source.band, 0, 0, grid.width, grid.height)
        missing = ~np.isfinite(original)
        eligible = eligible_gaps(missing, limit, feedback)

        def fill(target):
            if eligible.any():
                scratch = gdal.GetDriverByName("MEM").Create("", grid.width, grid.height, 1, gdal.GDT_Float64)
                mask = gdal.GetDriverByName("MEM").Create("", grid.width, grid.height, 1, gdal.GDT_Byte)
                layer, valid = scratch.GetRasterBand(1), mask.GetRasterBand(1)
                layer.SetNoDataValue(float("nan"))
                write_array(layer, 0, 0, original)
                write_array(valid, 0, 0, (~missing).astype(np.uint8))
                status = gdal.FillNodata(layer, valid, distance, 0, callback=gdal_progress(feedback, span=95))
                check_canceled(feedback)
                gdal_ok(status, "Falha na interpolação de falhas do MDT.")
                values = read_array(layer, 0, 0, grid.width, grid.height)
                filled = eligible & np.isfinite(values)
                original[filled] = values[filled]
                feedback.pushInfo(f"Foram preenchidas {int(filled.sum())} células.")
            else:
                feedback.pushInfo("Nenhuma falha interna está dentro do limite informado.")
            write_array(target.GetRasterBand(1), 0, 0, original)

        return new_raster(destination, grid, source.projection, feedback, fill)
