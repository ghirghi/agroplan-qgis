# Exportadores de máquinas — plano

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Incorporar exportadores agrícolas GPL e publicar a alteração solicitada.
**Architecture:** Serializadores extraídos do LK-Technik, adaptador PyQGIS com projeto privado e ZIP transacional, quatro ferramentas Processing independentes.
**Tech Stack:** Python, QGIS >= 3.40, GDAL/OGR, unittest; sem novas dependências instaladas.
**Spec:** docs/superpowers/specs/2026-12-02-machine-export-design.md

## Global Constraints
Sem sequência obrigatória; preservar entradas/projeto; GPL-3.0-or-later; sem afirmar homologação de comandos por linha.

## Review Focus
Coordenadas reprojetadas e anéis internos; CN1 sem perda silenciosa de partes; referências a arquivos Gen4; falha/cancelamento preservando ZIP anterior; seleção e exportação de linhas sem limite.

## Tarefas
- [x] Testar falha inicial de testes estruturais dos cinco formatos e das proteções de saída em tests/test_machine_export_qgis.py.
- [x] Extrair módulos em agroplan/vendor/lk_export com licença, commit e alterações documentadas; remover interface e acesso ao projeto global.
- [x] Implementar agroplan/algorithms/machine_export.py: quatro algoritmos e adaptador de camadas externas, ZIP e manifesto.
- [x] Registrar no provider e catálogo, atualizar versão/documentação/empacotamento.
- [x] Executar testes novos e suíte completa QGIS com GRASS/PDAL; revisar diffs, construir ZIP e verificar conteúdo.
- [ ] Commit, publicação no GitHub e comparação do Git tree remoto/local.

## Registro de execução
Baseline: 135 testes aprovados. Novas regressões observadas em falha antes das respectivas correções. Suíte final: 147 aprovados, sem falhas/erros/skips. Revisão independente concluída: nomes Gen4, IDs CN1, limites de nomes ISOXML, ilhas CN1, nomes de pontos AgGPS e união de áreas ISOXML corrigidos e cobertos por testes. Reprodução da extração idêntica. Esquemas XSD oficiais v3.3/v4.3 aprovados. Publicação solicitada explicitamente pelo usuário, sem necessidade de nova autorização.
