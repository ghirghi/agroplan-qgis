"""Point selection and density calculations independent of QGIS."""

import re
from collections import Counter, defaultdict
from itertools import product
from math import ceil, floor, hypot, isfinite
from random import Random


COORDINATE = re.compile(r'[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?')
NEARBY_CELLS = tuple(product((-1, 0, 1), repeat=2))
MAX_DISTANCE_COMPARISONS = 20_000_000


def parse_coordinate(text, decimal):
    value = text.strip()
    if decimal == ',':
        if '.' in value:
            raise ValueError('use vírgula como separador decimal')
        value = value.replace(',', '.')
    if not COORDINATE.fullmatch(value) or not isfinite(float(value)):
        raise ValueError('informe um número finito com o separador decimal selecionado')
    return float(value)


def choose_sample(count, target, critical, seed):
    remaining = [index for index in range(count) if index not in critical]
    sample_count = min(len(remaining), max(0, target - len(critical)))
    return critical.union(Random(seed).sample(remaining, sample_count))


def _scaled(coordinate, size):
    scaled = coordinate / size
    if not isfinite(scaled) or abs(scaled) >= 2 ** 51:
        raise ValueError('A distância ou o tamanho da célula é pequeno demais para as coordenadas.')
    return scaled


def _cell(x, y, size):
    return floor(_scaled(x, size)), floor(_scaled(y, size))


def choose_grid(points, size, critical, elevations=None, check=lambda: None):
    cells = defaultdict(list)
    for index, (x, y) in enumerate(points):
        check()
        cells[_cell(x, y, size)].append(index)
    selected = set(critical)
    for (column, row), members in cells.items():
        check()
        if elevations is not None:
            selected.add(min(members, key=elevations.__getitem__))
            selected.add(max(members, key=elevations.__getitem__))
        else:
            def distance(index):
                x, y = points[index]
                return hypot(x / size - column - 0.5, y / size - row - 0.5)

            selected.add(min(members, key=distance))
    return selected


def choose_distance(points, distance, critical, check=lambda: None):
    cells = defaultdict(list)
    for index in sorted(critical):
        check()
        cells[_cell(*points[index], distance)].append(index)

    selected = set(critical)
    comparisons = 0
    for index, (x, y) in enumerate(points):
        check()
        if index in critical:
            continue
        column, row = _cell(x, y, distance)
        candidates = [cells.get((column + dx, row + dy), ()) for dx, dy in NEARBY_CELLS]
        comparisons += sum(map(len, candidates))
        if comparisons > MAX_DISTANCE_COMPARISONS:
            raise ValueError('A verificação de distâncias excede o limite. Use a grade ou divida a entrada.')
        if not any(hypot(x - points[other][0], y - points[other][1]) < distance
                   for cell in candidates for other in cell):
            cells[(column, row)].append(index)
            selected.add(index)
    return selected


def density_grid(points, size, bounds=None, *, max_cells, check=lambda: None):
    """Return exclusive grid bounds and counts for source coordinates within them."""
    if bounds is None:
        counts = Counter()
        for x, y in points:
            check()
            counts[_cell(x, y, size)] += 1
        left = min(column for column, _ in counts)
        bottom = min(row for _, row in counts)
        right = max(column for column, _ in counts) + 1
        top = max(row for _, row in counts) + 1
    else:
        left, bottom = _cell(*bounds[:2], size)
        right, top = (ceil(_scaled(coordinate, size)) for coordinate in bounds[2:])
        # A zero-width mask/extent intersection has no cells.
        if right <= left or top <= bottom:
            raise ValueError('A extensão não contém uma área positiva.')
        counts = Counter()

    if (right - left) * (top - bottom) > max_cells:
        raise ValueError('A grade excede o limite de células. Aumente o tamanho da célula ou reduza a extensão.')

    if bounds is not None:
        xmin, ymin, xmax, ymax = left * size, bottom * size, right * size, top * size
        for x, y in points:
            check()
            if xmin <= x <= xmax and ymin <= y <= ymax:
                column, row = _cell(x, y, size)
                counts[(max(left, min(column, right - 1)), max(bottom, min(row, top - 1)))] += 1
    return (left, bottom, right, top), counts


def _median(values):
    ordered = sorted(values)
    midpoint = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[midpoint]
    return ordered[midpoint - 1] / 2 + ordered[midpoint] / 2


def elevation_discrepancy(z, neighbors, threshold, mad_factor=None):
    center = _median(neighbors)
    residual = z - center
    if mad_factor is not None:
        mad = _median([abs(value - center) for value in neighbors])
        threshold = max(threshold, mad_factor * (1.4826 * mad))
    if not isfinite(residual) or not isfinite(threshold):
        raise ValueError('As cotas estão fora da faixa válida para o cálculo de resíduos.')
    return center, residual, threshold, abs(residual) > threshold
