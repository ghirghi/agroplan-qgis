# Incorporated LK-Technik Path Planner exporters

Source: https://github.com/lktechnikmold/lk_technik_path_planner
Version: 2.3.0; commit: b1439f759c2524127083f7c6584f00c4fba1584d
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
- aggps_export.py: `982d437891544e69eb12fb9446e7254c4b65a608a7cd23ff3b02cfbdda048883`
- cn1_export.py: `cdd28abd40f54b281a5892f585c665aff6c7150d1ae43c837b14cfdc73898546`
- cn1_format.py: `66cb76b4648cea98a023f82ca5a38aea82ec30e5e8339e14b7505cfc79c9fbb1`
- john_deere_gen4_export.py: `a1b43fa859ddc10204ceb6c8af6fde0470ec82a4f7b4cd70c13a54093168ea40`
- lk_technik_path_planner.py: `211f3012773e1844923a818d664b5a6c0b4c92619b5c6aca8a1c455fee089661`
