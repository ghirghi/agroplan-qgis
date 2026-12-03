"""Processing adapters for preflight file collision validation."""
from pathlib import Path
from qgis.PyQt.QtCore import QUrl
from qgis.core import (QgsDataSourceUri, QgsProcessingException,
                       QgsProcessingParameterFile, QgsProcessingParameterFileDestination,
                       QgsProcessingParameterMultipleLayers, QgsProviderRegistry)
from ..core.path_safety import assert_distinct_paths


def local_file_path(uri, provider='ogr'):
    if not uri or uri in ('TEMPORARY_OUTPUT', 'memory:') or uri.startswith('memory:'):
        return None
    url = QUrl(uri)
    if url.isLocalFile():
        return url.toLocalFile()
    if uri.startswith(('postgres:', 'postgresql:', 'mssql:', 'http:', 'https:', '/vsi')):
        return None
    decoded = QgsProviderRegistry.instance().decodeUri(provider, uri)
    path = decoded.get('path') or decoded.get('database') or decoded.get('dbname')
    if not path:
        database = QgsDataSourceUri(uri.removeprefix('ogr:')).database()
        if database and Path(database).is_file():
            path = database
    if not path:
        # A simple OGR/GDAL destination may include a layer selector after the pipe.
        path = uri.split('|', 1)[0]
        if '=' in path or path.startswith(('memory:', 'ogr:')):
            return None
    return str(path)


def validate_output_paths(algorithm, parameters, context, *, inputs=(), outputs=()):
    origins = {}
    destinations = {}
    for name in inputs:
        definition = algorithm.parameterDefinition(name)
        if definition is None:
            continue
        if isinstance(definition, QgsProcessingParameterFile):
            uri = algorithm.parameterAsFile(parameters, name, context)
            origins[name] = local_file_path(uri) if uri else None
            continue
        if isinstance(definition, QgsProcessingParameterMultipleLayers):
            for index, layer in enumerate(algorithm.parameterAsLayerList(parameters, name, context)):
                origins['{}[{}]'.format(name, index)] = local_file_path(layer.source(), layer.providerType())
            continue
        layer = algorithm.parameterAsLayer(parameters, name, context)
        if layer is not None:
            origins[name] = local_file_path(layer.source(), layer.providerType())
            if layer.providerType() == 'gdal':
                from osgeo import gdal
                dataset = gdal.OpenEx(layer.source(), gdal.OF_RASTER | gdal.OF_READONLY)
                if dataset is not None:
                    dependencies = dataset.GetFileList() or ()
                    if len(dependencies) > 10_000:
                        raise QgsProcessingException('O raster possui mais de dez mil dependências; reduza a entrada.')
                    for index, path in enumerate(dependencies):
                        origins['{}:arquivo{}'.format(name, index)] = local_file_path(path)
                    close = getattr(dataset, 'Close', None)
                    if close is not None:
                        close()
                    dataset = None
    for name in outputs:
        definition = algorithm.parameterDefinition(name)
        if definition is None:
            continue
        if isinstance(definition, QgsProcessingParameterFileDestination):
            value = algorithm.parameterAsFileOutput(parameters, name, context)
        else:
            value = algorithm.parameterAsOutputLayer(parameters, name, context)
        destinations[name] = local_file_path(value) if value else None
    try:
        assert_distinct_paths(origins, destinations)
    except (ValueError, OSError) as error:
        raise QgsProcessingException(str(error)) from error
