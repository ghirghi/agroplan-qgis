"""Numeric helpers for DEM sampling and soil-water calculations."""

from itertools import chain
from math import ceil, cos, isfinite, radians, sin


def available_soil_water_mm(field_capacity_percent, wilting_point_percent, root_depth_m):
    if not all(isfinite(value) for value in
               (field_capacity_percent, wilting_point_percent, root_depth_m)):
        raise ValueError("Capacidade de campo, ponto de murcha e profundidade devem ser finitos.")
    if not 0 <= wilting_point_percent <= field_capacity_percent <= 100:
        raise ValueError("Informe 0 ≤ ponto de murcha ≤ capacidade de campo ≤ 100 (% volumétrico).")
    if root_depth_m <= 0:
        raise ValueError("A profundidade radicular deve ser maior que zero.")
    water_mm = (field_capacity_percent - wilting_point_percent) * 10 * root_depth_m
    if not isfinite(water_mm):
        raise ValueError("A água disponível calculada excede o intervalo numérico.")
    return water_mm


def segment_slope_percent(z_start, z_end, distance_m):
    if not isfinite(distance_m) or distance_m <= 0:
        raise ValueError("A distância do segmento deve ser finita e maior que zero.")
    if z_start is None or z_end is None or not all(isfinite(z) for z in (z_start, z_end)):
        return None
    slope = ((z_end - z_start) / distance_m) * 100
    if not isfinite(slope):
        raise ValueError("A declividade calculada excede o intervalo numérico.")
    return slope


def grid_azimuths(start, stop, step, max_angles=360):
    if not all(isfinite(value) for value in (start, stop, step)):
        raise ValueError("Os parâmetros angulares devem ser finitos.")
    if not 0 <= start < stop <= 180 or step <= 0:
        raise ValueError("Use 0 ≤ azimute inicial < azimute final ≤ 180° e incremento positivo.")
    ratio = (stop - start) / step
    if ratio > max_angles:
        raise ValueError(f"Limite de {max_angles} azimutes excedido. Aumente o incremento angular.")
    return [start + index * step for index in range(max(1, ceil(ratio)))
            if start + index * step < stop]


def ab_axes(azimuth_degrees):
    if azimuth_degrees == 0:
        return (0, 1), (1, 0)
    if azimuth_degrees == 90:
        return (1, 0), (0, -1)
    angle = radians(azimuth_degrees)
    along = (sin(angle), cos(angle))
    across = (along[1], -along[0])
    return along, across


def sample_distances(length, step, max_samples):
    if not isfinite(length) or length <= 0 or not isfinite(step) or step <= 0:
        raise ValueError("Comprimento e intervalo de amostragem devem ser finitos e positivos.")
    ratio = length / step
    if max_samples < 2 or ratio > max_samples - 1:
        raise ValueError("Limite de amostras excedido. Aumente o intervalo de amostragem.")
    intervals = max(1, ceil(ratio))
    return chain((index * step for index in range(intervals) if index * step < length), (length,))
