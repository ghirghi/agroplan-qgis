"""Bounded planar sampling for machine lines."""

import math
from dataclasses import dataclass
from itertools import islice


@dataclass(frozen=True)
class Stations:
    length: float
    interval: float
    count: int

    def __iter__(self):
        for index in range(self.count - 1):
            yield index * self.interval
        yield self.length


def polyline_stations(length: float, interval: float, vertex_limit: int) -> Stations:
    """Plan sampling without allocating a list of stations."""
    if not math.isfinite(length) or not math.isfinite(interval) or length <= 0 or interval <= 0:
        raise ValueError("Comprimento e intervalo devem ser positivos e finitos.")
    quotient = length / interval
    if not math.isfinite(quotient) or quotient > vertex_limit:
        raise ValueError("A reamostragem excede o limite de vértices.")
    intervals = max(1, math.ceil(quotient))
    if intervals > 1 and (intervals - 1) * interval >= length:
        intervals -= 1
    if intervals * interval < length:
        intervals += 1
    if intervals + 1 > vertex_limit:
        raise ValueError("A reamostragem excede o limite de vértices.")
    return Stations(length, interval, intervals + 1)


def smoothing_vertex_bound(vertices: int, iterations: int, limit: int) -> int:
    """Preflight the maximum vertex count across Chaikin iterations."""
    if vertices > limit >> iterations:
        raise ValueError("A suavização excede o limite de vértices intermediários.")
    return vertices << iterations


def sample_vertices(points, stations: Stations):
    """Interpolate ordered stations in one pass over the polyline."""
    yield points[0]
    index = 1
    segment_start = 0.0
    segment_end = math.dist(points[0], points[1])
    for distance in islice(stations, 1, stations.count - 1):
        while segment_end < distance and index + 1 < len(points):
            segment_start = segment_end
            index += 1
            segment_end += math.dist(points[index - 1], points[index])
        if segment_end <= segment_start:
            raise ValueError("Precisão insuficiente para reamostrar a linha neste intervalo.")
        portion = min(1.0, (distance - segment_start) / (segment_end - segment_start))
        first_x, first_y = points[index - 1]
        last_x, last_y = points[index]
        yield first_x + portion * (last_x - first_x), first_y + portion * (last_y - first_y)
    yield points[-1]
