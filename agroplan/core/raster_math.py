"""Calculations on north-up raster grids without GDAL or QGIS."""

from dataclasses import dataclass
from math import ceil, floor, isfinite


MAX_PIXELS = 25_000_000
PIXEL_TOLERANCE = 1e-7


def snap_index(value):
    nearest = round(value)
    return nearest if abs(value - nearest) <= PIXEL_TOLERANCE else value


@dataclass(frozen=True)
class RasterGrid:
    width: int
    height: int
    transform: tuple

    def __post_init__(self):
        if self.width < 1 or self.height < 1:
            raise ValueError("A grade raster deve ter colunas e linhas.")
        if self.width * self.height > MAX_PIXELS:
            raise ValueError(f"A grade excede o limite de {MAX_PIXELS:,} células.")
        if len(self.transform) != 6 or not all(isfinite(value) for value in self.transform):
            raise ValueError("A geotransformação do raster deve ser finita.")
        _, dx, rx, _, ry, dy = self.transform
        if dx <= 0 or dy >= 0 or rx != 0 or ry != 0:
            raise ValueError("Use uma grade regular sem rotação, com o norte para cima.")
        west, south, east, north = self.bounds
        if not all(isfinite(value) for value in self.bounds) or not (west < east and south < north):
            raise ValueError("A extensão da grade raster é inválida.")

    @property
    def bounds(self):
        x, dx, _, y, _, dy = self.transform
        return x, y + self.height * dy, x + self.width * dx, y

    @property
    def pixel_area(self):
        return -self.transform[1] * self.transform[5]

    def subset(self, col, row, width, height):
        x, dx, _, y, _, dy = self.transform
        return RasterGrid(width, height, (x + col * dx, dx, 0, y + row * dy, 0, dy))

    def resampled(self, resolution):
        x, dx, _, y, _, dy = self.transform
        if not isfinite(resolution) or resolution <= 0:
            raise ValueError("A resolução deve ser finita e maior que zero.")
        width, height = self.width * dx / resolution, -self.height * dy / resolution
        if not isfinite(width * height) or width > MAX_PIXELS or height > MAX_PIXELS:
            raise ValueError(f"A grade excede o limite de {MAX_PIXELS:,} células.")
        return RasterGrid(max(1, ceil(snap_index(width))), max(1, ceil(snap_index(height))),
                          (x, resolution, 0, y, 0, -resolution))

    def window(self, bounds):
        x, dx, _, y, _, dy = self.transform
        west, south, east, north = bounds
        left, bottom, right, top = self.bounds
        west, south, east, north = max(west, left), max(south, bottom), min(east, right), min(north, top)
        if not all(isfinite(value) for value in bounds) or not (west < east and south < north):
            raise ValueError("O recorte não intersecta a extensão do MDT.")
        col = min(self.width - 1, max(0, floor(snap_index((west - x) / dx))))
        row = min(self.height - 1, max(0, floor(snap_index((north - y) / dy))))
        end_col = min(self.width, max(col + 1, ceil(snap_index((east - x) / dx))))
        end_row = min(self.height, max(row + 1, ceil(snap_index((south - y) / dy))))
        return col, row, end_col - col, end_row - row

    def offset_of(self, other):
        x, dx, _, y, _, dy = self.transform
        ox, odx, _, oy, _, ody = other.transform
        if dx != odx or dy != ody:
            raise ValueError("Os rasters devem ter a mesma resolução para formar um mosaico.")
        col, row = (ox - x) / dx, (oy - y) / dy
        if not isfinite(col) or not isfinite(row) or abs(col) > MAX_PIXELS or abs(row) > MAX_PIXELS:
            raise ValueError("A extensão do mosaico excede os limites da grade.")
        offsets = snap_index(col), snap_index(row)
        if any(not isinstance(offset, int) for offset in offsets):
            raise ValueError("Alinhe os rasters à mesma grade antes de montar o mosaico.")
        return offsets


def overview_levels(width, height, limit):
    levels = []
    size = max(width, height)
    for index in range(1, limit + 1):
        factor = 2**index
        if size <= 1:
            break
        levels.append(factor)
        if factor >= size:
            break
    return levels
