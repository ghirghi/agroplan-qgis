"""Planar machinery dimensions shared by the QGIS tools."""

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class WheelGeometry:
    center_offset: float
    corridor_width: float


def wheel_geometry(track_width: float, tire_width: float, tolerance: float) -> WheelGeometry:
    if not all(math.isfinite(value) for value in (track_width, tire_width, tolerance)):
        raise ValueError("Informe bitola, largura do pneu e tolerância finitas.")
    if track_width <= 0 or tire_width <= 0:
        raise ValueError("A bitola e a largura do pneu devem ser maiores que zero.")
    if tire_width > track_width:
        raise ValueError("A largura do pneu deve ser menor ou igual à bitola.")
    if tolerance < 0:
        raise ValueError("A tolerância deve ser maior ou igual a zero.")

    center_offset = track_width / 2
    corridor_width = tire_width + 2 * tolerance
    if center_offset == 0 or corridor_width / 2 == 0 or not math.isfinite(corridor_width):
        raise ValueError("As dimensões excedem a precisão numérica.")
    return WheelGeometry(center_offset, corridor_width)
