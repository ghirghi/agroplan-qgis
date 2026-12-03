"""Reproduce the GPL exporter extraction from a pinned, local LK source checkout.

Usage: python scripts/vendor_lk_export.py PATH_TO_LK_CHECKOUT
No download, plugin installation or execution of upstream code is performed.
"""
import ast
import hashlib
from pathlib import Path
import shutil
import subprocess
import sys
import textwrap

COMMIT = 'b1439f759c2524127083f7c6584f00c4fba1584d'
ROOT = Path(__file__).resolve().parents[1]
HEADER = '''# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2024-2026 Landwirtschaftskammer Niederösterreich
# Developed by Florian Köck (LK-Technik Mold).
# Adapted for AgroPlan: isolated project, Processing adapter, no upstream UI.
# See NOTICE.md for pinned source and changes; LICENSE for terms.
'''


def extract(source):
    commit = subprocess.check_output(['git', '-C', str(source), 'rev-parse', 'HEAD'], text=True).strip()
    if commit != COMMIT:
        raise SystemExit('The source checkout must be at ' + COMMIT)
    target = ROOT / 'agroplan' / 'vendor' / 'lk_export'
    target.mkdir(parents=True, exist_ok=True)
    (target.parent / '__init__.py').write_text('"""Bundled open-source components; see individual notices."""\n', encoding='utf-8', newline='\n')
    (target / '__init__.py').write_text('"""LK-Technik export serializers adapted for AgroPlan, GPL-3.0-or-later."""\n', encoding='utf-8', newline='\n')
    shutil.copyfile(source / 'LICENSE', target / 'LICENSE')
    hashes = {}
    for name in ('john_deere_gen4_export.py', 'aggps_export.py', 'cn1_export.py', 'cn1_format.py'):
        raw = (source / name).read_bytes()
        hashes[name] = hashlib.sha256(raw).hexdigest()
        text = raw.decode('utf-8-sig').replace('\r\n', '\n').replace('QgsProject.instance()', 'plugin.project')
        text = text.replace('.lk_technik_path_planner import', '.helpers import')
        text = text.replace('from lk_technik_path_planner import', 'from .helpers import')
        text = text.replace('    import cn1_format as cn1', '    from . import cn1_format as cn1')
        if name == 'john_deere_gen4_export.py':
            # Remove only the final UI notifications, preserving the serializer.
            text = text[:text.rindex('    if not exported_any:')] + '    return exported_any\n'
            text = text.replace('datetime.datetime.utcnow()', 'datetime.datetime.now(datetime.timezone.utc)')
            text = text.replace('if boundaries and name_field:', 'if not cat_name and boundaries and name_field:')
        if name == 'aggps_export.py':
            text = text.replace('p_by_id, _, _ = _bucket(pt)', 'p_by_id, _, p_name = _bucket(pt)')
            text = text.replace('p_rows.append((g, {"id": fid, "Name": field_name}))',
                                'p_rows.append((g, {"id": fid, "Name": _name_of(f, p_name) or field_name}))')
            text = text.replace('from qgis.PyQt.QtCore import QVariant', 'from qgis.PyQt.QtCore import QMetaType')
            for old, new in [('QVariant.Int', 'QMetaType.Type.Int'), ('QVariant.String', 'QMetaType.Type.QString'),
                             ('QVariant.Double', 'QMetaType.Type.Double')]:
                text = text.replace(old, new)
            text = text.replace('fields.append(QgsField(fname, ftype))',
                                "field = QgsField(fname, ftype)\n            if ftype == QMetaType.Type.QString:\n                field.setLength(254)\n            fields.append(field)")
            text = text.replace('            writer.addFeature(feat)',
                                "            if not writer.addFeature(feat):\n                raise RuntimeError('Failed to write AgGPS feature: ' + path)")
            text = text.replace('        del writer  # flush/close',
                                "        if not writer.flushBuffer():\n            raise RuntimeError('Failed to flush AgGPS: ' + path)\n        del writer  # flush/close")
            text = text.replace('        if not rows:\n            return False', '        if not rows:\n            return False')
            text = text.replace('            del writer\n            return False',
                                "            error = writer.errorMessage()\n            del writer\n            raise RuntimeError(error)")
        # No folder deletion entry point is included in the embedded exporter.
        if name == 'cn1_export.py':
            text = text[:text.index('\ndef remove_existing_cn1')]
            text = text.replace('cn1.stable_id("field", ctr_name, frm_name, fid)',
                                'cn1.stable_id("field", ctr_name, frm_name, field_label)')
            text = text.replace('"key": (ctr_name, frm_name, fid)',
                                '"key": (ctr_name, frm_name, field_label)')
        text = '\n'.join(line.rstrip() for line in text.splitlines()).rstrip() + '\n'
        (target / name).write_text(HEADER + text, encoding='utf-8', newline='\n')

    main = (source / 'lk_technik_path_planner.py').read_text(encoding='utf-8-sig')
    hashes['lk_technik_path_planner.py'] = hashlib.sha256((source / 'lk_technik_path_planner.py').read_bytes()).hexdigest()
    module = ast.parse(main)
    wanted = {'_is_nullish', '_safe', '_norm_name', '_field_map', '_pick_field', '_feat_val',
              '_metric_crs_for_layer', '_densify_geometry_for_export', '_extend_line_both_ends',
              '_extend_geometry_for_export', '_geometry_to_lines_xy', '_polygon_parts'}
    helpers = [ast.get_source_segment(main, node) for node in module.body
               if isinstance(node, ast.FunctionDef) and node.name in wanted]
    imports = '''import math
from qgis.core import (QgsProject, QgsVectorLayer, QgsFeature, QgsPointXY, QgsGeometry,
    QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsLayerTreeGroup,
    QgsUnitTypes, QgsDistanceArea)
import os
'''
    extra = '''
def _find_child_layer(group, name):
    for child in group.children():
        layer = child.layer() if hasattr(child, 'layer') else None
        if layer is not None and layer.name() == name:
            return layer
    return None

def _field_catalog_for_frm(group):
    return [(1, group.customProperty('agroplan_field_name'))]
'''
    (target / 'helpers.py').write_text(HEADER + imports + '\n\n'.join(helpers).replace(
        'QgsProject.instance()', 'QgsProject()') + '\n' + extra, encoding='utf-8', newline='\n')

    # Extract the ISOXML serialization part of _do_export, excluding every UI branch.
    start = main.index('        if not os.path.exists(out_dir + "/TASKDATA"):')
    end = main.index('        try:\n            with open(output_file_path', start)
    body = textwrap.dedent(main[start:end]).replace('QgsProject.instance()', 'project')
    body = body.replace('"ManagementSoftwareManufacturer": "LK-Technik Mold"',
                        '"ManagementSoftwareManufacturer": "AgroPlan (LK-Technik exporter)"')
    body = body.replace('"ManagementSoftwareVersion": "2.3.0"', '"ManagementSoftwareVersion": "0.3.0"')
    body = body.replace('project = project\n', '')
    area_union = '''                if boundaries:
                    merged_boundary = QgsGeometry.unaryUnion([b.geometry() for b in boundaries])
                    if merged_boundary.isEmpty() or not merged_boundary.isGeosValid():
                        raise ValueError('Could not measure union of field boundaries')
                    area_measure = QgsDistanceArea()
                    area_measure.setSourceCrs(polygon_layer.crs(), project.transformContext())
                    area_measure.setEllipsoid('WGS84')
                    field_area = area_measure.measureArea(merged_boundary)

'''
    needle = '            pfd_unique_id ='
    if body.count(needle) != 1:
        raise ValueError('Unexpected ISOXML source layout for union area adaptation')
    body = body.replace(needle, textwrap.indent(textwrap.dedent(area_union), '            ') + needle)
    iso_imports = '''import os
import xml.etree.ElementTree as ET
from qgis.core import (QgsVectorLayer, QgsLayerTreeGroup, QgsPointXY, QgsGeometry,
    QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsDistanceArea, QgsUnitTypes)
from .helpers import (_find_child_layer, _field_catalog_for_frm, _field_map, _feat_val,
    _pick_field, _is_nullish, _geometry_to_lines_xy, _polygon_parts,
    _densify_geometry_for_export, _extend_geometry_for_export)
'''
    function = '''
def export_isoxml(project, out_dir, selected, is_v3=False):
    use_segments = False
    densify_curves = False
    densify_interval_m = 1.0
    extend_curves = False
    extend_curves_m = 0.0
'''
    tail = '''    with open(output_file_path, 'w', encoding='utf-8') as output:
        output.write(pretty_xml)
    return exported_any
'''
    (target / 'isoxml_export.py').write_text(HEADER + iso_imports + function +
        textwrap.indent(body, '    ') + tail, encoding='utf-8', newline='\n')
    notice = f'''# Incorporated LK-Technik Path Planner exporters

Source: https://github.com/lktechnikmold/lk_technik_path_planner
Version: 2.3.0; commit: {COMMIT}
Copyright (C) 2024–2026 Landwirtschaftskammer Niederösterreich.
Developed by Florian Köck (LK-Technik Mold).
License: GPL-3.0-or-later, same terms as AgroPlan. Full text in LICENSE.

AgroPlan changes (2026-12-02): extract export modules and required helpers;
replace the global project with an explicit private project; replace the field
catalogue with a single in-memory field; remove UI notifications and folder
deletion; extract ISOXML serialization from the main class; label its management
software AgroPlan; check AgGPS feature writes and flushes; retain explicit field
names in Gen4; include full field names in persistent CN1 IDs to distinguish
independent exports; update Qt metatypes and UTC calls. Imported code is
also adapted to retain AgGPS point names and measure the union of all field
boundaries for ISOXML PFD area (avoiding omission or overlap double counting).
The caller validates geometries, serializes to a
temporary folder and atomically publishes ZIP files. Upstream optional line
densification/extension is not exposed; use AgroPlan line tools independently.
No upstream plugin, UI, translations, network access or installation is required.

Reproduction: python scripts/vendor_lk_export.py PATH_TO_PINNED_CHECKOUT

Original upstream file SHA-256:
'''
    notice += '\n'.join(f'- {name}: `{digest}`' for name, digest in sorted(hashes.items())) + '\n'
    (target / 'NOTICE.md').write_text(notice, encoding='utf-8', newline='\n')


if __name__ == '__main__':
    extract(Path(sys.argv[1]).resolve())
