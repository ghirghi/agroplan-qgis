# SDD ledger — plan: docs/superpowers/plans/2026-12-02-topography.md

- Autorização: incorporar lista de funções de preparação topográfica e acrescentar suavização com intervalo/limite de novos pontos e simplificação de linhas. A ordem de uso permanece livre.
- Ruling: espaçamento de suavização representa amostragem ao longo da curva a cada X metros, preservando extremos; último segmento pode ser menor. Limite total é uma proteção adicional, jamais aumento silencioso do intervalo solicitado.
- Ruling: extrair solo de nuvem significa filtrar classificação existente. Nova classificação automática não foi oferecida na lista aprovada e não será apresentada como implementada.
- Preflight: módulos points/raster_tools/line_tools têm ownership separado e consomem apenas auxiliares antigos. Módulo surfaces e pointcloud ficam com o integrador. Provider/catalog/metadata serão alterados apenas pelo integrador.
- Baseline v0.1.0 disponível com runtime local QGIS e GRASS e pacote preservado em dist/.
- Baseline: 63 testes reais, zero erros/falhas/skips, antes da expansão.
- Task 1: complete — cinco ferramentas de pontos, 18 testes direcionados aprovados, inclusive saídas GeoPackage e preservação da origem.
- Task 2: complete — nove ferramentas de raster, 20 testes direcionados aprovados; NoData de camada rejeitado explicitamente após revisão.
- Task 3: complete — suavização/simplificação, 17 novos testes direcionados aprovados, limites e extremos preservados em 2D.
- Task 4: complete — TIN/IDW, máscaras, cotas, precisão, hidrologia e nuvens PDAL testados com dados sintéticos conhecidos.
- Review: sete achados corrigidos com regressões RED→GREEN. Publicação transacional de rasters, dependências VRT, grade exata, FID expandido, SRC de apoio, NoData de camada e cobertura da máscara verificados.
- Ruling: parâmetros NoData existentes apenas na camada geram erro de exportação explícito, em vez de serem ignorados por GDAL — preserva a interpretação das cotas — custo: o usuário precisa materializar suas opções antes desse cálculo.
- Ruling: saídas raster novas são GeoTIFF de arquivo único, publicadas após processamento — mantém origens/destinos anteriores em cancelamentos — custo: outro formato requer exportação posterior no QGIS.
- Task 5: provider e catálogo integrados com 35 ferramentas; versão 0.2.0, exemplos e documentação atualizados.
- Final suite: `scripts/run_qgis_tests.py --require-grass --require-pdal` → 135 testes aprovados, zero erros/falhas/skips, exit 0. Log `.runtime/release02.log`.

- Pacote 0.2.0: importação isolada do ZIP e registro dos 35 algoritmos aprovados, exit 0; compilação e integridade dos arquivos aprovadas.
