# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2024-2026 Landwirtschaftskammer Niederösterreich
# Developed by Florian Köck (LK-Technik Mold).
# Adapted for AgroPlan: isolated project, Processing adapter, no upstream UI.
# See NOTICE.md for pinned source and changes; LICENSE for terms.
import os
import xml.etree.ElementTree as ET
from qgis.core import (QgsVectorLayer, QgsLayerTreeGroup, QgsPointXY, QgsGeometry,
    QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsDistanceArea, QgsUnitTypes)
from .helpers import (_find_child_layer, _field_catalog_for_frm, _field_map, _feat_val,
    _pick_field, _is_nullish, _geometry_to_lines_xy, _polygon_parts,
    _densify_geometry_for_export, _extend_geometry_for_export)

def export_isoxml(project, out_dir, selected, is_v3=False):
    use_segments = False
    densify_curves = False
    densify_interval_m = 1.0
    extend_curves = False
    extend_curves_m = 0.0
    if not os.path.exists(out_dir + "/TASKDATA"):
        os.makedirs(out_dir + "/TASKDATA")

    out_dir_taskdata = out_dir + "/TASKDATA"


    output_file_path = os.path.join(out_dir_taskdata, "TASKDATA.XML")

    root_xml = ET.Element('ISO11783_TaskData', {
        "VersionMajor": "3" if is_v3 else "4",
        # v3.3-Schema: VersionMinor ist "fixed" auf "3" (ISO11783_TaskFile_V3-3.xsd).
        # v4.3-Schema erlaubt 0-3; wir schreiben ebenfalls "3" fuer volle 4.3-Konformitaet.
        "VersionMinor": "3",
        "ManagementSoftwareManufacturer": "AgroPlan (LK-Technik exporter)",
        "ManagementSoftwareVersion": "0.3.0",
        "DataTransferOrigin": "1"
    })

    ctr_idx = 1
    frm_idx = 1
    pnt_global = 1
    pln_global = 1
    ggp_global = 1
    gpn_global = 1

    CTR_WIDTH = 2
    FRM_WIDTH = 2
    FIELD_WIDTH = 6


    def _make_pfd_id(ctr_num: int, frm_num: int, field_id: int) -> str:
        return f"PFD{ctr_num:0{CTR_WIDTH}d}{frm_num:0{FRM_WIDTH}d}{field_id:0{FIELD_WIDTH}d}"

    def _fmt_coord(value) -> str:
        """PointNorth/PointEast (PNT@C/@D) normgerecht formatieren.
        ISO11783_Common_V4-3.xsd begrenzt beide Attribute auf max. 9 Nachkommastellen
        (xs:fractionDigits=9). In v3 gibt es diese Grenze zwar nicht, aber 9 Nachkommastellen
        entsprechen ohnehin < 0.1 mm Genauigkeit, daher einheitlich fuer v3 und v4 gerundet."""
        return f"{float(value):.9f}"

    def next_ggp_id():
        nonlocal ggp_global
        gid = f"GGP{ggp_global:04d}"
        ggp_global += 1
        return gid

    def next_gpn_id():
        nonlocal gpn_global
        gid = f"GPN{gpn_global:04d}"
        gpn_global += 1
        return gid


    def _iter_ctr_groups():
        root = project.layerTreeRoot()
        for node in root.children():
            if isinstance(node, QgsLayerTreeGroup):
                yield node

    def _iter_frm_groups(ctr_group: QgsLayerTreeGroup):
        for node in ctr_group.children():
            if isinstance(node, QgsLayerTreeGroup):
                yield node

    def _find_child_layer_by_name(group: QgsLayerTreeGroup, name: str) -> QgsVectorLayer:
        return _find_child_layer(group, name)

    exported_any = False

    for ctr_group in _iter_ctr_groups():
        ctr_name = ctr_group.name()
        if ctr_name not in selected:
            continue

        ctr_num = ctr_idx
        ctr_id = f"CTR{ctr_idx}"
        ctr_idx += 1

        ET.SubElement(root_xml, 'CTR', {'A': ctr_id, 'B': ctr_name})

        frm_num_within_ctr = 1

        for frm_group in _iter_frm_groups(ctr_group):
            frm_name = frm_group.name()
            if frm_name not in selected[ctr_name]:
                continue

            frm_num = frm_num_within_ctr
            frm_num_within_ctr += 1

            frm_id = f"FRM{frm_idx}"
            frm_idx += 1

            ET.SubElement(root_xml, 'FRM', {'A': frm_id, 'B': frm_name, 'I': ctr_id})

            polygon_layer = _find_child_layer_by_name(frm_group, "Feldgrenzen")
            line_layer = _find_child_layer_by_name(frm_group, "Fahrspuren")
            point_layer = _find_child_layer_by_name(frm_group, "Punkthindernis")
            fh_layer = _find_child_layer_by_name(frm_group, "Flaechenhindernis")

            if not polygon_layer:
                # ohne Feldgrenzen-Layer nur überspringen, wenn auch
                # kein Feld-Katalog (Felder.csv) vorhanden ist.
                if not _field_catalog_for_frm(frm_group):
                    continue

            #Transform to WGS84 for Export
            wgs84 = QgsCoordinateReferenceSystem("EPSG:4326")
            project_ctx = project

            def _maybe_ct(layer):
                if layer and layer.isValid() and layer.crs().isValid() and layer.crs() != wgs84:
                    return QgsCoordinateTransform(layer.crs(), wgs84, project_ctx)
                return None

            ct_poly  = _maybe_ct(polygon_layer)
            ct_line  = _maybe_ct(line_layer)
            ct_point = _maybe_ct(point_layer)
            ct_area  = _maybe_ct(fh_layer)

            def _to_wgs_xy_from_point(pt, ct):
                x = pt.x(); y = pt.y()
                if ct:
                    pxy = ct.transform(QgsPointXY(x, y))
                    return pxy.x(), pxy.y()  # lon, lat
                return x, y

            def _write_polygon_part(pln_element, polygon, ct):
                """
                Schreibt EIN Polygon (Ringliste [außenring, loch1, ...]) als
                LSG-Kinder von pln_element: genau ein LSG A=1 (Außenring),
                gefolgt von je einem LSG A=2 pro Loch (Innenring). Nach
                ISO 11783-10 darf eine PLN höchstens einen Außenring (outer
                boundary) enthalten - Multipolygone werden deshalb vom
                Aufrufer auf mehrere PLN verteilt (siehe _polygon_parts).
                """
                lsg_ext = ET.SubElement(pln_element, 'LSG', {'A': '1'})
                for pt in polygon[0]:
                    lon, lat = _to_wgs_xy_from_point(pt, ct)
                    ET.SubElement(lsg_ext, 'PNT', {'A': '2', 'C': _fmt_coord(lat), 'D': _fmt_coord(lon)})
                for hole_ring in polygon[1:]:
                    lsg_hole = ET.SubElement(pln_element, 'LSG', {'A': '2'})
                    for pt in hole_ring:
                        lon, lat = _to_wgs_xy_from_point(pt, ct)
                        ET.SubElement(lsg_hole, 'PNT', {'A': '2', 'C': _fmt_coord(lat), 'D': _fmt_coord(lon)})

            def _part_area_m2(polygon, layer):
                """Ellipsoidische Fläche (m²) eines Teilpolygons im KBS des Layers; None bei Fehler."""
                try:
                    da = QgsDistanceArea()
                    da.setSourceCrs(layer.crs(), project.transformContext())
                    ell = project.ellipsoid()
                    da.setEllipsoid(ell if ell and ell != "NONE" else "WGS84")
                    raw = da.measureArea(QgsGeometry.fromPolygonXY(polygon))
                    return float(da.convertAreaMeasurement(raw, QgsUnitTypes.AreaSquareMeters))
                except Exception:
                    return None

            def _export_lines_from_feature(
                track_feature,
                line_layer,
                densify_enabled=False,
                interval_m=1.0,
                extend_enabled=False,
                extend_m=0.0
            ):
                """
                Gibt exportierbare Linien als Liste von Polylinien in WGS84 zurück.
                Optional:
                - Verdichtung nur bei Kurven (>2 Punkte)
                - Verlängerung an Anfang und Ende nur bei Kurven (>2 Punkte)
                """
                geom = track_feature.geometry()
                if geom is None or geom.isEmpty():
                    return []

                raw_lines = _geometry_to_lines_xy(geom)
                if not raw_lines:
                    return []

                has_curve = any(len(line) > 2 for line in raw_lines)

                working_geom = geom
                working_layer = line_layer

                # 1) optional verdichten
                if densify_enabled and has_curve:
                    densified_geom = _densify_geometry_for_export(working_geom, working_layer, interval_m)
                    if densified_geom is not None and not densified_geom.isEmpty():
                        working_geom = densified_geom

                # 2) optional verlängern
                if extend_enabled and has_curve:
                    extended_geom = _extend_geometry_for_export(working_geom, working_layer, extend_m)
                    if extended_geom is not None and not extended_geom.isEmpty():
                        working_geom = extended_geom

                # working_geom liegt nach den Export-Hilfsfunktionen in WGS84,
                # wenn eine Bearbeitung aktiv war. Sonst noch nach WGS84 transformieren.
                edited = (
                    (densify_enabled and has_curve)
                    or (extend_enabled and has_curve)
                )

                if edited:
                    final_lines = _geometry_to_lines_xy(working_geom)
                    return final_lines

                # Standardweg ohne Bearbeitung: Original nach WGS84 transformieren
                result = []
                for line in raw_lines:
                    wgs_line = []
                    for pt in line:
                        lon, lat = _to_wgs_xy_from_point(pt, ct_line)
                        wgs_line.append(QgsPointXY(lon, lat))
                    if wgs_line:
                        result.append(wgs_line)
                return result

            field_ids_filter = selected[ctr_name][frm_name]

            poly_fmap = _field_map(polygon_layer) if polygon_layer else {}
            id_field   = _pick_field(poly_fmap, "ID")
            name_field = _pick_field(poly_fmap, "Name")
            area_field = _pick_field(poly_fmap, "Flaeche")

            # Export läuft über den Feld-Katalog (Felder.csv) statt über
            # die Feldgrenzen. Dadurch werden auch Felder OHNE Feldgrenze
            # exportiert; mehrere Feldgrenzen pro Feld sind möglich.
            catalog = _field_catalog_for_frm(frm_group)
            if not catalog:
                continue

            # Feldgrenzen je Feld-ID gruppieren (0..n)
            boundary_by_id = {}
            if polygon_layer is not None:
                for _bf in polygon_layer.getFeatures():
                    try:
                        _bid = int(_bf[id_field]) if id_field else int(_bf.id())
                    except Exception:  # nosec B112
                        continue
                    boundary_by_id.setdefault(_bid, []).append(_bf)

            for field_id, cat_name in catalog:
                if (field_ids_filter is not None) and (field_id not in field_ids_filter):
                    continue

                boundaries = boundary_by_id.get(field_id, [])
                # erste Feldgrenze (für Name/Fläche des Feldes); None = keine Grenze
                field_feature = boundaries[0] if boundaries else None

                # PFD-Name = Feld-(Katalog-)Name. Fläche aus der ersten Grenze.
                # Die Namen einzelner Grenzen fließen NICHT in den Feldnamen,
                # sondern in die jeweilige PLN (siehe unten).
                field_name = cat_name or str(field_id)
                field_area = 0
                if field_feature is not None and area_field:
                    try:
                        _ba = field_feature[area_field]
                        field_area = float(_ba) if not _is_nullish(_ba) else 0
                    except Exception:
                        field_area = 0

                if boundaries:
                    merged_boundary = QgsGeometry.unaryUnion([b.geometry() for b in boundaries])
                    if merged_boundary.isEmpty() or not merged_boundary.isGeosValid():
                        raise ValueError('Could not measure union of field boundaries')
                    area_measure = QgsDistanceArea()
                    area_measure.setSourceCrs(polygon_layer.crs(), project.transformContext())
                    area_measure.setEllipsoid('WGS84')
                    field_area = area_measure.measureArea(merged_boundary)

                pfd_unique_id = _make_pfd_id(ctr_num, frm_num, field_id)

                pfd_element = ET.SubElement(root_xml, 'PFD', {
                    'A': pfd_unique_id,
                    'C': str(field_name),
                    'D': str(int(field_area)),
                    'E': ctr_id,
                    'F': frm_id
                })

                #Boundary – je Feldgrenze EINE eigene PLN mit EIGENEM Namen (B).
                # Mehrere Grenzen pro Feld können so unterschiedlich heißen.
                # Felder ohne Grenze erhalten ein PFD ohne PLN.
                pln_element = None
                for bf in boundaries:
                    bname = field_name
                    if name_field:
                        _bn = bf[name_field]
                        if not _is_nullish(_bn):
                            bname = str(_bn)
                    barea = field_area
                    if area_field:
                        try:
                            _bv = bf[area_field]
                            barea = float(_bv) if not _is_nullish(_bv) else field_area
                        except Exception:
                            barea = field_area

                    # Eine PLN enthaelt hoechstens EINEN Aussenring (LSG A=1, ISO 11783-10),
                    # dazu beliebig viele Loecher (LSG A=2). Besteht die Feldgrenze aus
                    # mehreren Teilpolygonen (Multipolygon), bekommt daher jedes Teil
                    # eine eigene PLN mit demselben Namen.
                    parts = _polygon_parts(bf.geometry())
                    for part in parts:
                        pln_attrs = {'A': '1', 'B': str(bname), 'C': str(int(barea))}
                        if len(parts) > 1:
                            # Flaeche je Teil statt der Gesamtflaeche der Feldgrenze
                            part_area = _part_area_m2(part, polygon_layer)
                            if part_area is not None:
                                pln_attrs['C'] = str(int(part_area))
                        if not is_v3:
                            # PolygonId (E) gibt es erst ab v4 und muss dokumentweit eindeutig sein
                            # (xs:ID) - daher ein global fortlaufender Zaehler statt field_id, das bei
                            # mehreren Grenzen pro Feld sonst mehrfach vergeben wuerde.
                            pln_attrs['E'] = f'PLN{pln_global}'
                            pln_global += 1
                        this_pln = ET.SubElement(pfd_element, 'PLN', pln_attrs)
                        if pln_element is None:
                            pln_element = this_pln
                        _write_polygon_part(this_pln, part, ct_poly)

                #Area obstacles
                if fh_layer is not None:
                    fh_names = fh_layer.fields().names()
                    for fh_feature in fh_layer.getFeatures():
                        fh_fmap = _field_map(fh_layer)
                        raw = _feat_val(fh_feature, fh_fmap, "ID", "field_id", default=None)
                        if raw is None:
                            continue
                        try:
                            if int(raw) != int(field_id):
                                continue
                        except Exception:  # nosec B112
                            continue
                        bf_val = fh_feature['befahrbar'] if 'befahrbar' in fh_names else 0
                        # Normgerecht: statt eines Custom-Attributs (P094_Impassable, das es in
                        # keiner ISOXML-Version gibt) bekommt jedes Flaechenhindernis eine eigene
                        # PLN mit offiziellem PolygonType: "6"=Obstacle (nicht befahrbar) bzw.
                        # "7"=Flag (befahrbar, aber markierte Flaeche).
                        hind_poly_type = '6' if bf_val == 0 else '7'
                        # optionaler Name des Hindernisses -> PLN@B (PolygonDesignator, max. 32 Zeichen)
                        fh_name = _feat_val(fh_feature, fh_fmap, "Name", default=None)
                        fh_name = "" if _is_nullish(fh_name) else str(fh_name).strip()[:32]
                        # je Teilpolygon eine eigene PLN (max. ein Aussenring pro PLN)
                        for hind_part in _polygon_parts(fh_feature.geometry()):
                            hind_pln_attrs = {'A': hind_poly_type}
                            if fh_name:
                                hind_pln_attrs['B'] = fh_name
                            hind_pln_attrs['C'] = str(0)
                            if not is_v3:
                                hind_pln_attrs['E'] = f'PLN{pln_global}'
                                pln_global += 1
                            hind_pln = ET.SubElement(pfd_element, 'PLN', hind_pln_attrs)
                            _write_polygon_part(hind_pln, hind_part, ct_area)

                #Point obstacles
                if point_layer is not None:
                    p_names = point_layer.fields().names()
                    for hindernis in point_layer.getFeatures():
                        p_fmap = _field_map(point_layer)
                        raw = _feat_val(hindernis, p_fmap, "ID", "field_id", default=None)
                        if raw is None:
                            continue
                        try:
                            if int(raw) != int(field_id):
                                continue
                        except Exception:  # nosec B112
                            continue
                        bf_val = hindernis['befahrbar'] if 'befahrbar' in p_names else 1
                        if is_v3:
                            # v3 PointType kennt nur 1=Flag und 2=other, kein Obstacle-Typ (5).
                            a_val = "1" if bf_val == 1 else "2"
                        else:
                            a_val = "1" if bf_val == 1 else "5"
                        hind_name = hindernis['name'] if 'name' in p_names else (hindernis['Name'] if 'Name' in p_names else '')
                        pt_geom = hindernis.geometry().asPoint()
                        lonp, latp = _to_wgs_xy_from_point(pt_geom, ct_point)
                        pnt_attrs = {'A': a_val, 'B': hind_name, 'C': _fmt_coord(latp), 'D': _fmt_coord(lonp)}
                        if not is_v3:
                            # PointId (G) gibt es erst ab v4
                            pnt_attrs['G'] = f"PNT{pnt_global}"
                            pnt_global += 1
                        ET.SubElement(pfd_element, 'PNT', pnt_attrs)

                #Swaths
                if line_layer is not None:
                    line_names = line_layer.fields().names()
                    if is_v3:
                        for track_feature in line_layer.getFeatures():
                            line_fmap = _field_map(line_layer)
                            raw = _feat_val(track_feature, line_fmap, "ID", "field_id", default=None)
                            if raw is None:
                                continue
                            try:
                                if int(raw) != int(field_id):
                                    continue
                            except Exception:  # nosec B112
                                continue

                            track_name = track_feature['Name'] if 'Name' in line_names else ''

                            lines = _export_lines_from_feature(
                                track_feature,
                                line_layer,
                                densify_enabled=densify_curves,
                                interval_m=densify_interval_m,
                                extend_enabled=extend_curves,
                                extend_m=extend_curves_m
                            )

                            for line in lines:
                                lsg_line = ET.SubElement(pfd_element, 'LSG', {'A': '5', 'B': track_name})
                                for pt in line:
                                    # v3 kennt kein PointType 6/7/9 (Guidance Reference A/B, Guidance
                                    # Point) - diese Typen gibt es erst ab v4. In v3 ist fuer normale
                                    # Stuetzpunkte einer Linie nur "2" (other) zulaessig.
                                    ET.SubElement(lsg_line, 'PNT', {'A': '2', 'C': _fmt_coord(pt.y()), 'D': _fmt_coord(pt.x())})
                    else:
                        if use_segments:
                            line_fmap = _field_map(line_layer)              # lowercase -> echter Feldname
                            seg_attr  = _pick_field(line_fmap, "Segment")   # egal ob Segment/segment/SEGMENT/SegMent/...
                            id_attr   = _pick_field(line_fmap, "ID", "field_id")  # egal ob ID/id/Id/FIELD_ID/...
                            name_attr = _pick_field(line_fmap, "Name")      # optional, falls du Name auch robust willst
                            segments = {}
                            non_segment = []
                            for track_feature in line_layer.getFeatures():
                                if id_attr is None:
                                    continue  # ohne Zuordnungsfeld kann man nicht filtern

                                raw = track_feature[id_attr]
                                try:
                                    if int(raw) != int(field_id):
                                        continue
                                except Exception:  # nosec B112
                                    continue
                                if seg_attr is None:
                                    segments.setdefault('Kontur', []).append(track_feature)
                                else:
                                    val = track_feature[seg_attr]
                                    if _is_nullish(val):
                                        non_segment.append(track_feature)
                                    else:
                                        label = str(val).strip()
                                        segments.setdefault(label, []).append(track_feature)
                            for seg_label, feats in segments.items():
                                ggp_element = ET.SubElement(pfd_element, 'GGP', {
                                    'A': next_ggp_id(),
                                    'B': f'{seg_label}'})
                                for track_feature in feats:
                                    lines = _export_lines_from_feature(
                                        track_feature,
                                        line_layer,
                                        densify_enabled=densify_curves,
                                        interval_m=densify_interval_m,
                                        extend_enabled=extend_curves,
                                        extend_m=extend_curves_m
                                    )

                                    for line in lines:
                                        c_value = '3' if len(line) > 2 else '1'
                                        gpn_element = ET.SubElement(ggp_element, 'GPN', {
                                            'A': next_gpn_id(),
                                            'B': track_feature['Name'],
                                            'C': c_value,
                                            'E': '1',
                                            'F': '1'
                                        })

                                        inner_lsg = ET.SubElement(gpn_element, 'LSG', {'A': '5'})
                                        for i, pt in enumerate(line):
                                            a_val = '6' if i == 0 else ('7' if i == len(line)-1 else '9')
                                            ET.SubElement(inner_lsg, 'PNT', {'A': a_val, 'C': _fmt_coord(pt.y()), 'D': _fmt_coord(pt.x())})
                            for track_feature in non_segment:
                                lines = _export_lines_from_feature(
                                    track_feature,
                                    line_layer,
                                    densify_enabled=densify_curves,
                                    interval_m=densify_interval_m,
                                    extend_enabled=extend_curves,
                                    extend_m=extend_curves_m
                                )
                                track_name = track_feature['Name'] if 'Name' in line_names else ''
                                ggp_extra = ET.SubElement(pfd_element, 'GGP', {
                                    'A': next_ggp_id(),
                                    'B': track_name
                                })

                                for line in lines:
                                    c_value = '3' if len(line) > 2 else '1'
                                    gpn_extra = ET.SubElement(ggp_extra, 'GPN', {
                                        'A': next_gpn_id(),
                                        'B': track_name,
                                        'C': c_value
                                    })

                                    inner_lsg_extra = ET.SubElement(gpn_extra, 'LSG', {'A': '5'})
                                    for i, pt in enumerate(line):
                                        a_val = '6' if i == 0 else ('7' if i == len(line)-1 else '9')
                                        ET.SubElement(inner_lsg_extra, 'PNT', {'A': a_val, 'C': _fmt_coord(pt.y()), 'D': _fmt_coord(pt.x())})
                        else:
                            line_fmap = _field_map(line_layer)
                            id_attr   = _pick_field(line_fmap, "ID", "field_id")
                            seg_attr  = _pick_field(line_fmap, "Segment")
                            name_attr = _pick_field(line_fmap, "Name")

                            for track_feature in line_layer.getFeatures():
                                if id_attr is None:
                                    continue

                                try:
                                    if int(track_feature[id_attr]) != int(field_id):
                                        continue
                                except Exception:  # nosec B112
                                    continue

                                # Wenn Kontursegmente NICHT exportiert werden:
                                # Spuren mit gefülltem Segment-Feld ignorieren
                                if seg_attr is not None:
                                    seg_val = track_feature[seg_attr]
                                    if not _is_nullish(seg_val):
                                        continue

                                track_name = str(track_feature[name_attr]).strip() if name_attr else ''

                                lines = _export_lines_from_feature(
                                    track_feature,
                                    line_layer,
                                    densify_enabled=densify_curves,
                                    interval_m=densify_interval_m,
                                    extend_enabled=extend_curves,
                                    extend_m=extend_curves_m
                                )

                                if not lines:
                                    continue

                                ggp_element = ET.SubElement(pfd_element, 'GGP', {
                                    'A': next_ggp_id(),
                                    'B': track_name
                                })

                                for line in lines:
                                    c_value = '3' if len(line) > 2 else '1'
                                    gpn_element = ET.SubElement(ggp_element, 'GPN', {
                                        'A': next_gpn_id(),
                                        'B': track_name,
                                        'C': c_value
                                    })
                                    lsg_element_ = ET.SubElement(gpn_element, 'LSG', {'A': '5'})
                                    for i, pt in enumerate(line):
                                        a_val = "6" if i == 0 else ("7" if i == len(line) - 1 else "9")
                                        ET.SubElement(lsg_element_, 'PNT', {
                                            'A': a_val,
                                            'C': _fmt_coord(pt.y()),
                                            'D': _fmt_coord(pt.x())
                                        })
                exported_any = True

    try:
        ET.indent(root_xml, space="  ")
    except AttributeError:
        pass  # Python < 3.9: kein Pretty-Print, XML bleibt trotzdem gueltig
    pretty_xml = '<?xml version="1.0" ?>\n' + ET.tostring(root_xml, encoding="unicode")
    with open(output_file_path, 'w', encoding='utf-8') as output:
        output.write(pretty_xml)
    return exported_any
