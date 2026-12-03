# AgroPlan Topography Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: use superpowers:subagent-driven-development or superpowers:executing-plans. Ownership abaixo separa as implementações independentes.

**Goal:** Incorporar preparação topográfica completa e suavização/simplificação de linhas no AgroPlan, mantendo fluxo livre.

**Architecture:** Novos algoritmos Processing reutilizam os utilitários existentes de métricas, segurança de arquivos e execução. Provider e catálogo só integram classes prontas. Interface e formato de distribuição existentes são preservados.

**Tech Stack:** Python, QGIS >=3.40, GDAL/NumPy, GRASS e PDAL opcionais.

**Spec:** `../specs/2026-12-02-topography-design.md`.

## Global Constraints
- Ferramentas independentes; entradas externas; máscara poligonal opcional.
- Sem alteração de origens ou instalação automática de dependências.
- Português em interface/ajuda, identificadores em inglês, Qt via qgis.PyQt.
- Chamar validate_output_paths antes de gravar; listas de entrada requerem validação individual adicional.
- Métricas em SRC projetado em metros; Z definido explicitamente; respeitar seleção, NoData e cancelamento.
- Testes unittest reais no QGIS. Não tocar outputs/ nem metadados Git do repositório externo sem commits.

## Review Focus
- Redução de pontos tem contagem/seleção determinísticas e não elimina pontos críticos identificados.
- MDT com polígono mantém apoio de pontos externos e respeita ilhas/NoData.
- Suavização limita a geração de vértices antes da operação e preserva extremos/atributos.
- Rasters comparados/alinhados têm grade e unidades coerentes; pirâmides e preenchimentos operam em cópia.
- Ausência de PDAL/GRASS afeta apenas a ferramenta correspondente; catálogo permanece carregável.

## Task 1 — Pontos topográficos
Ownership: algorithms/points.py, core/point_math.py, tests/test_points_qgis.py, tests/test_point_math.py; report docs/topography-points-report.md.
Classes/IDs: ImportXyzAlgorithm(import_xyz), ValidatePointsAlgorithm(validate_points), ReducePointsAlgorithm(reduce_points), PointOutliersAlgorithm(point_outliers), PointDensityAlgorithm(point_density).
- [x] Criar testes RED com quantidades/cotas literais, duplicatas e extremos preservados.
- [x] Implementar funções e verificar GREEN no QGIS real.

## Task 2 — Processamento de raster
Ownership: algorithms/raster_tools.py, core/raster_math.py, tests/test_raster_tools_qgis.py, tests/test_raster_math.py; report docs/topography-rasters-report.md.
Classes/IDs: ResampleDtmAlgorithm(resample_dtm), SmoothDtmAlgorithm(smooth_dtm), ClipDtmAlgorithm(clip_dtm), MosaicDtmAlgorithm(mosaic_dtm), AlignDtmAlgorithm(align_dtm), FillDtmGapsAlgorithm(fill_dtm_gaps), ShiftElevationAlgorithm(shift_elevation), CompareDtmAlgorithm(compare_dtm), BuildOverviewsAlgorithm(build_overviews).
- [x] Testes RED em rasters sintéticos, NoData, origem preservada e grade-alvo conhecida.
- [x] Implementar com GDAL/NumPy e verificar GREEN.

## Task 3 — Tratamento de linhas
Ownership: algorithms/line_tools.py, core/line_math.py, tests/test_line_tools_qgis.py, tests/test_line_math.py; report docs/topography-lines-report.md.
Classes/IDs: SmoothMachineLinesAlgorithm(smooth_machine_lines), SimplifyMachineLinesAlgorithm(simplify_machine_lines).
- [x] Testes RED de extremos, contagem máxima, intervalo entre amostras, simplificação e seleção.
- [x] Implementar com geometria QGIS e verificar GREEN.

## Task 4 — MDT, amostragem, qualidade e nuvens
Ownership principal: algorithms/surfaces.py, algorithms/pointcloud.py, tests/test_surfaces_qgis.py, tests/test_pointcloud_qgis.py, testes auxiliares/fixtures.
Classes/IDs: GenerateDtmAlgorithm(generate_dtm), SampleElevationAlgorithm(sample_elevations), TerrainAccuracyAlgorithm(terrain_accuracy), PrepareHydrologyAlgorithm(prepare_hydrology), ExtractGroundPointsAlgorithm(extract_ground_points), DtmFromCloudAlgorithm(dtm_from_cloud).
- [x] Verificar APIs primárias locais; testes RED de interpolação de plano, máscara com ilha e precisão independente.
- [x] Implementar funções reutilizando QGIS/GDAL/GRASS/PDAL e verificar GREEN.

## Task 5 — Integração e revisão
Ownership principal: provider.py, catalog.py, metadata.txt, scripts/*, README.md, CHANGELOG.md, VALIDATION.md, PROGRESS.md, examples/*.
- [x] Integrar todos os algoritmos e categorias, atualizar smoke test para contagem dinâmica.
- [x] Revisão independente e correções com regressões.
- [x] Executar suíte completa com backends reais; compilar e empacotar versão 0.2.0 e fontes.
