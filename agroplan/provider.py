"""Register independent algorithms; external providers are checked on execution."""
from pathlib import Path
from qgis.PyQt.QtGui import QIcon
from qgis.core import QgsProcessingProvider


class AgroPlanProvider(QgsProcessingProvider):
    def id(self):
        return 'agroplan'

    def name(self):
        return 'AgroPlan'

    def longName(self):
        return 'AgroPlan — planejamento agrícola'

    def icon(self):
        return QIcon(str(Path(__file__).with_name('icon.svg')))

    def loadAlgorithms(self):
        from .algorithms.geometry import (OperationalAreaAlgorithm, StraightLinesAlgorithm,
                                          CurvedLinesAlgorithm)
        from .algorithms.tramlines import TramlineCorridorsAlgorithm, PlantingExclusionsAlgorithm
        from .algorithms.terrain import (ContoursAlgorithm, SlopeAspectAlgorithm,
                                        LineProfileAlgorithm, SoilWaterAlgorithm)
        from .algorithms.hydrology import WatershedAlgorithm, SurfaceStorageAlgorithm
        from .algorithms.orientation import PlantingOrientationAlgorithm
        from .algorithms.export import ExportLayerAlgorithm
        from .algorithms.machine_export import (ExportIsoxmlAlgorithm, ExportGen4Algorithm,
                                                ExportAggpsAlgorithm, ExportCn1Algorithm)
        from .algorithms.points import (ImportXyzAlgorithm, ValidatePointsAlgorithm, ReducePointsAlgorithm,
                                        PointOutliersAlgorithm, PointDensityAlgorithm)
        from .algorithms.raster_tools import (ResampleDtmAlgorithm, SmoothDtmAlgorithm, ClipDtmAlgorithm,
            MosaicDtmAlgorithm, AlignDtmAlgorithm, FillDtmGapsAlgorithm, ShiftElevationAlgorithm,
            CompareDtmAlgorithm, BuildOverviewsAlgorithm)
        from .algorithms.line_tools import SmoothMachineLinesAlgorithm, SimplifyMachineLinesAlgorithm
        from .algorithms.surfaces import (GenerateDtmAlgorithm, SampleElevationAlgorithm,
                                          TerrainAccuracyAlgorithm, PrepareHydrologyAlgorithm)
        from .algorithms.pointcloud import ExtractGroundPointsAlgorithm, DtmFromCloudAlgorithm
        for algorithm in (OperationalAreaAlgorithm, StraightLinesAlgorithm, CurvedLinesAlgorithm,
                          TramlineCorridorsAlgorithm, PlantingExclusionsAlgorithm,
                          ContoursAlgorithm, SlopeAspectAlgorithm, LineProfileAlgorithm,
                          SoilWaterAlgorithm, WatershedAlgorithm, SurfaceStorageAlgorithm,
                          PlantingOrientationAlgorithm, ExportLayerAlgorithm,
                          ExportIsoxmlAlgorithm, ExportGen4Algorithm, ExportAggpsAlgorithm, ExportCn1Algorithm,
                          ImportXyzAlgorithm, ValidatePointsAlgorithm, ReducePointsAlgorithm,
                          PointOutliersAlgorithm, PointDensityAlgorithm,
                          ResampleDtmAlgorithm, SmoothDtmAlgorithm, ClipDtmAlgorithm, MosaicDtmAlgorithm,
                          AlignDtmAlgorithm, FillDtmGapsAlgorithm, ShiftElevationAlgorithm,
                          CompareDtmAlgorithm, BuildOverviewsAlgorithm,
                          SmoothMachineLinesAlgorithm, SimplifyMachineLinesAlgorithm,
                          GenerateDtmAlgorithm, SampleElevationAlgorithm, TerrainAccuracyAlgorithm,
                          PrepareHydrologyAlgorithm, ExtractGroundPointsAlgorithm, DtmFromCloudAlgorithm):
            self.addAlgorithm(algorithm())
