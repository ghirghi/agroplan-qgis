# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2024-2026 Landwirtschaftskammer Niederösterreich
# Developed by Florian Köck (LK-Technik Mold).
# Adapted for AgroPlan: isolated project, Processing adapter, no upstream UI.
# See NOTICE.md for pinned source and changes; LICENSE for terms.
import math
from qgis.core import (QgsProject, QgsVectorLayer, QgsFeature, QgsPointXY, QgsGeometry,
    QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsLayerTreeGroup,
    QgsUnitTypes, QgsDistanceArea)
import os
def _is_nullish(v):
    if v is None:
        return True
    try:
        if isinstance(v, float) and math.isnan(v):
            return True
    except Exception:  # nosec B110
        pass
    s = str(v).strip()
    if s == "":
        return True
    if s.lower() in {"null", "none", "nan", "<null>"}:
        return True
    return False

def _safe(name: str) -> str:
    return (name or "_untitled_").replace(os.sep, "_").replace("/", "_").strip()

def _norm_name(s: str) -> str:
    return " ".join((s or "").split())

def _field_map(layer: QgsVectorLayer) -> dict:
    return {f.name().lower(): f.name() for f in layer.fields()}

def _pick_field(fmap: dict, *candidates: str):
    for c in candidates:
        n = fmap.get(c.lower())
        if n:
            return n
    return None

def _feat_val(feat: QgsFeature, fmap: dict, *candidates: str, default=None):
    fn = _pick_field(fmap, *candidates)
    if fn is None:
        return default
    try:
        return feat[fn]
    except Exception:
        return default

def _metric_crs_for_layer(layer):
    """
    Liefert ein metrisches CRS für die Verdichtung.
    Priorität:
    1) Layer-CRS, wenn metrisch
    2) Projekt-CRS, wenn metrisch
    3) fallback: EPSG:32633
    """
    try:
        if layer and layer.crs().isValid() and layer.crs().mapUnits() == Qgis.DistanceUnit.Meters:
            return layer.crs()
    except Exception:  # nosec B110
        pass

    try:
        prj_crs = QgsProject().crs()
        if prj_crs.isValid() and prj_crs.mapUnits() == Qgis.DistanceUnit.Meters:
            return prj_crs
    except Exception:  # nosec B110
        pass

    return QgsCoordinateReferenceSystem("EPSG:32633")

def _densify_geometry_for_export(geom, source_layer, interval_m):
    """
    Verdichtet eine Geometrie NUR auf einer Kopie.
    Rückgabe in WGS84-Geometrie, damit der restliche Export unverändert bleibt.
    """
    if geom is None or geom.isEmpty():
        return None

    try:
        geom_copy = QgsGeometry(geom)
    except Exception:
        geom_copy = geom.constGet().clone()
        geom_copy = QgsGeometry(geom_copy)

    metric_crs = _metric_crs_for_layer(source_layer)
    source_crs = source_layer.crs()
    wgs84 = QgsCoordinateReferenceSystem("EPSG:4326")
    project_ctx = QgsProject()

    to_metric = None
    to_wgs = None

    try:
        if source_crs.isValid() and source_crs != metric_crs:
            to_metric = QgsCoordinateTransform(source_crs, metric_crs, project_ctx)
    except Exception:
        to_metric = None

    try:
        if metric_crs.isValid() and metric_crs != wgs84:
            to_wgs = QgsCoordinateTransform(metric_crs, wgs84, project_ctx)
    except Exception:
        to_wgs = None

    if to_metric:
        try:
            geom_copy.transform(to_metric)
        except Exception:
            return None

    try:
        geom_copy = geom_copy.densifyByDistance(interval_m)
    except Exception:
        return None

    if to_wgs:
        try:
            geom_copy.transform(to_wgs)
        except Exception:
            return None
    elif source_crs.isValid() and source_crs != wgs84:
        try:
            direct_to_wgs = QgsCoordinateTransform(source_crs, wgs84, project_ctx)
            geom_copy.transform(direct_to_wgs)
        except Exception:
            return None

    return geom_copy

def _extend_line_both_ends(line_pts, extend_m):
    """
    Verlängert eine einzelne Linie an Anfang und Ende um extend_m Meter.
    Erwartet Punkte in einem metrischen CRS.
    Gibt eine neue Punktliste zurück.
    """
    if not line_pts or len(line_pts) < 2 or extend_m <= 0:
        return line_pts

    new_line = list(line_pts)

    # Anfang verlängern: Richtung aus erstem Segment ableiten
    p0 = new_line[0]
    p1 = new_line[1]
    dx0 = p1.x() - p0.x()
    dy0 = p1.y() - p0.y()
    len0 = math.hypot(dx0, dy0)

    if len0 > 0:
        ux0 = dx0 / len0
        uy0 = dy0 / len0
        new_start = QgsPointXY(
            p0.x() - ux0 * extend_m,
            p0.y() - uy0 * extend_m
        )
        new_line[0] = new_start

    # Ende verlängern: Richtung aus letztem Segment ableiten
    pn1 = new_line[-2]
    pn = new_line[-1]
    dx1 = pn.x() - pn1.x()
    dy1 = pn.y() - pn1.y()
    len1 = math.hypot(dx1, dy1)

    if len1 > 0:
        ux1 = dx1 / len1
        uy1 = dy1 / len1
        new_end = QgsPointXY(
            pn.x() + ux1 * extend_m,
            pn.y() + uy1 * extend_m
        )
        new_line[-1] = new_end

    return new_line

def _extend_geometry_for_export(geom, source_layer, extend_m):
    """
    Verlängert Liniengeometrien an Anfang und Ende um extend_m Meter.
    Arbeitet nur auf einer Kopie und gibt WGS84-Geometrie zurück.
    """
    if geom is None or geom.isEmpty() or extend_m <= 0:
        return None

    lines_src = _geometry_to_lines_xy(geom)
    if not lines_src:
        return None

    metric_crs = _metric_crs_for_layer(source_layer)
    source_crs = source_layer.crs()
    wgs84 = QgsCoordinateReferenceSystem("EPSG:4326")
    project_ctx = QgsProject()

    to_metric = None
    to_wgs = None

    try:
        if source_crs.isValid() and source_crs != metric_crs:
            to_metric = QgsCoordinateTransform(source_crs, metric_crs, project_ctx)
    except Exception:
        to_metric = None

    try:
        if metric_crs.isValid() and metric_crs != wgs84:
            to_wgs = QgsCoordinateTransform(metric_crs, wgs84, project_ctx)
    except Exception:
        to_wgs = None

    metric_lines = []
    for line in lines_src:
        metric_line = []
        for pt in line:
            p = QgsPointXY(pt.x(), pt.y())
            if to_metric:
                try:
                    p = to_metric.transform(p)
                except Exception:
                    return None
            metric_line.append(p)
        metric_lines.append(metric_line)

    extended_metric_lines = []
    for line in metric_lines:
        # nur Kurven mit mehr als 2 Stützpunkten verlängern
        if len(line) > 2:
            ext_line = _extend_line_both_ends(line, extend_m)
        else:
            ext_line = line
        extended_metric_lines.append(ext_line)

    wgs_lines = []
    for line in extended_metric_lines:
        wgs_line = []
        for pt in line:
            p = QgsPointXY(pt.x(), pt.y())
            if to_wgs:
                try:
                    p = to_wgs.transform(p)
                except Exception:
                    return None
            elif source_crs.isValid() and source_crs != wgs84 and not to_metric:
                try:
                    direct_to_wgs = QgsCoordinateTransform(source_crs, wgs84, project_ctx)
                    p = direct_to_wgs.transform(p)
                except Exception:
                    return None
            wgs_line.append(p)
        wgs_lines.append(wgs_line)

    try:
        if len(wgs_lines) == 1:
            return QgsGeometry.fromPolylineXY(wgs_lines[0])
        return QgsGeometry.fromMultiPolylineXY(wgs_lines)
    except Exception:
        return None

def _geometry_to_lines_xy(geom):
    """
    Wandelt eine Linien-Geometrie robust in eine Liste von Linien um.
    Rückgabeformat:
        [
            [QgsPointXY, QgsPointXY, ...],   # eine Linie
            [QgsPointXY, QgsPointXY, ...],   # weitere Linie
        ]
    Funktioniert für:
    - LineString
    - MultiLineString
    """
    if geom is None or geom.isEmpty():
        return []

    # zuerst versuchen: MultiLine
    try:
        lines = geom.asMultiPolyline()
        if lines:
            return lines
    except Exception:  # nosec B110
        pass

    # dann versuchen: einzelne Line
    try:
        line = geom.asPolyline()
        if line:
            return [line]
    except Exception:  # nosec B110
        pass

    return []

def _polygon_parts(geom):
    """
    Zerlegt eine (Multi-)Polygon-Geometrie in ihre Teilpolygone. Jedes Teilpolygon
    ist eine Ringliste [außenring, loch1, loch2, ...] (Listen von QgsPointXY).
    """
    if geom is None or geom.isEmpty():
        return []
    polys = geom.asMultiPolygon() if geom.isMultipart() else [geom.asPolygon()]
    return [p for p in polys if p]

def _find_child_layer(group, name):
    for child in group.children():
        layer = child.layer() if hasattr(child, 'layer') else None
        if layer is not None and layer.name() == name:
            return layer
    return None

def _field_catalog_for_frm(group):
    return [(1, group.customProperty('agroplan_field_name'))]
