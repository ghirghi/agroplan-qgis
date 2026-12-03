# Componentes de terceiros

O AgroPlan é distribuído sob GPL-3.0-or-later. O ZIP instalável inclui o código-fonte Python, os créditos e a licença integral dos componentes incorporados.

## LK-Technik Path Planner

- Projeto: https://github.com/lktechnikmold/lk_technik_path_planner
- Versão consultada: 2.3.0.
- Commit fixado: `b1439f759c2524127083f7c6584f00c4fba1584d`.
- Copyright (C) 2024–2026 Landwirtschaftskammer Niederösterreich.
- Desenvolvido por Florian Köck (LK-Technik Mold).
- Licença: GPL-3.0-or-later. Texto integral em `agroplan/vendor/lk_export/LICENSE`.
- Módulos incorporados: exportadores Gen4, AgGPS e CN1, codificação CN1, serialização ISOXML e auxiliares geométricos necessários. O código adaptado está em `agroplan/vendor/lk_export/`.
- Alterações: acesso explícito ao projeto privado, catálogo em memória, retirada de interface/notificações/deleção de pastas, extração da serialização ISOXML e verificações de gravação AgGPS. Também foram corrigidos nomes de pontos AgGPS, nome explícito de talhão Gen4, IDs persistentes CN1 entre talhões e área ISOXML pela união dos limites. O adaptador AgroPlan acrescenta validação, reprojeção, ZIP transacional e manifesto. Os detalhes e hashes dos arquivos originais estão em `agroplan/vendor/lk_export/NOTICE.md`.
- Reprodução da extração a partir de um checkout local no commit fixado: `python scripts/vendor_lk_export.py CAMINHO_DO_CHECKOUT`. Sem download nem instalação durante o uso do plugin.

## Outro projeto examinado

[John Deere Tools / qgis-convertshpgen4-plugin](https://github.com/sirpetr/qgis-convertshpgen4-plugin), de Petr Sirucek, foi examinado como alternativa para Gen4. Não foi copiado: duplicaria o serializador escolhido e seu fluxo pressupõe preparação de Shapefile/Fiona. Não se instala nem distribui esse outro plugin.

As marcas citadas identificam formatos e terminais; a incorporação não implica endosso, certificação ou teste físico pelos fabricantes.
