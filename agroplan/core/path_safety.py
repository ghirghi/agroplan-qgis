"""Protect source files and independent output files before any writer is opened."""
import os
from pathlib import Path

SHAPEFILE_SUFFIXES = {'.shp', '.shx', '.dbf', '.prj', '.cpg', '.qix', '.sbn', '.sbx'}


def file_family(value):
    if not value or str(value) in ('TEMPORARY_OUTPUT', 'memory:') or str(value).startswith('memory:'):
        return set()
    path = Path(value).expanduser().resolve()
    paths = {path}
    if path.suffix.lower() in SHAPEFILE_SUFFIXES:
        paths.update(path.with_suffix(suffix) for suffix in SHAPEFILE_SUFFIXES)
    if path.suffix.lower() in ('.gpkg', '.sqlite', '.db'):
        paths.update(Path(str(path) + suffix) for suffix in ('-wal', '-shm', '-journal'))
    if path.suffix.lower() in ('.tif', '.tiff', '.asc', '.img', '.vrt'):
        paths.update(Path(str(path) + suffix) for suffix in ('.ovr', '.aux.xml', '.msk'))
    return {os.path.normcase(str(item)) for item in paths}


def assert_distinct_paths(inputs, outputs):
    protected = [(label, file_family(value)) for label, value in inputs.items() if value]
    destinations = []
    for label, value in outputs.items():
        family = file_family(value)
        if not family:
            continue
        for other_label, other in protected + destinations:
            aliases = bool(family & other)
            if not aliases:
                for first in family:
                    for second in other:
                        try:
                            if Path(first).is_file() and Path(second).is_file() and os.path.samefile(first, second):
                                aliases = True
                                break
                        except OSError:
                            continue
                    if aliases:
                        break
            if aliases:
                raise ValueError('Os destinos devem usar arquivos separados e preservar as entradas: '
                                 '{} coincide com {}. Escolha outro arquivo.'.format(label, other_label))
        destinations.append((label, family))
