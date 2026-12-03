# SDD ledger — plan: docs/superpowers/plans/2026-12-02-agroplan.md

- Autorização: usuário pediu desenvolvimento após avaliação, exigindo liberdade para escolher ferramentas e ordem. Prosseguir com essa arquitetura e decisões rotineiras sem novo pedido de aprovação.
- Ambiente: repositório externo sem commits e com outputs/ preexistente não rastreado. Criar projeto isolado qgis_agroplan/; não tocar outputs/ nem metadados Git.
- Ambiente: Python 3.12 disponível; QGIS e bibliotecas científicas não encontrados na instalação local inicial. Investigar runtime sem instalar componentes globais.
- Pre-flight: Tasks 2/3 compartilham apenas convenções de QgsProcessingAlgorithm e IDs públicos; ownership de arquivos separado. Task 1 integra os módulos após entrega. Task 4 empacota apenas agroplan/.
- Ruling: usar execução paralela para módulos com ownership independente — reduz tempo sem compartilhamento de arquivos editáveis — custo de interface mitigado pelo contrato explícito de classes e IDs.
- Ruling: exportar geometria neutra e integrar por dados com LK-Technik nesta entrega — terminal/firmware não foram fornecidos e nenhum comando proprietário pode ser afirmado como validado — custo: automação específica do monitor requer validação posterior.
- Task 1: catálogo e launcher implementados; testes RED por módulo ausente, depois 4 testes de catálogo GREEN. Testes de integração GUI/provider prontos, aguardando QGIS real.
- Task 4: builder observado RED antes de implementação; teste de ZIP GREEN. Licença GPL oficial incluída; exemplos sintéticos GeoJSON/ASCII e documentação de uso livre criados. Compileall sem erros nos módulos disponíveis.
- Runtime: agente prepara extração local OSGeo4W QGIS LTR, sem instalação global; a suíte padrão inicial teve 14 testes executados com sucesso e 19 skips por falta de PyQGIS. Esses skips não constituem aprovação de integração.
- Atualização do usuário: controle individual de linhas, destinos HORSCH, John Deere, Case IH e Stara. Implementar manifesto de intercâmbio por fabricante/monitor/firmware, mantendo status explícito de validação pendente e sem declarar comando nativo. Campo da linha externa preservado pela geometria.
- Runtime real: QGIS 3.44.16 LTR e GRASS 8.5.0 extraídos localmente; suites geometria/rastros e terreno/hidrologia executadas sem skips. Corrigida inicialização de testes para usar único QgsApplication; leituras de exportação verificadas via OGR evitando pool de arquivos do QGIS no Windows.
- Review: raio mínimo de curvas agora validado após recorte; demais correções de reprodutibilidade de fase e filtro de geometrias inválidas sob responsabilidade do módulo de terreno.
- Review: proteção de arquivos implementada em core/path_safety.py e algorithms/safety.py. Regressões RED confirmaram truncamento de origem pelo manifesto, colisão das duas saídas e abreviação do identificador de linha em SHP; GREEN após validação antes de abrir qualquer sink. Integrar proteção a todos os demais algoritmos.
- Review: ação explícita para abrir a página oficial LK-Technik adicionada; sem importação de API privada ou exigência desse complemento.
- Retomada após Continue: implementador principal assumiu as correções pendentes, interrompendo os agentes pendentes para evitar edição simultânea.
- Task 1: complete — provider e painel livre de ordem verificados no QGIS real, incluindo recarga.
- Task 2: complete — limites/linhas/curvas/rastros e proteção de destinos verificados; atributos preservados.
- Task 3: complete — terreno/solo/GRASS/sentidos, phase_m e validação sem descarte implícito verificados.
- Task 4: complete — builder e documentação; arquivos instalável e de fontes incluem somente conteúdo autorizado do projeto.
- Final review: todos os achados corrigidos. Regressões RED→GREEN para colisões, fase e geometrias inválidas. Migração de construtores de campo para QMetaType completada.
- Final tests: `python-qgis-ltr.bat -X faulthandler scripts/run_qgis_tests.py --require-grass` → 63 testes, sem falhas/erros/skips, exit 0. Compilação Python sem erros. Validação física dos monitores permanece fora da evidência disponível.

- ZIP final: importação do pacote extraído em diretório temporário e registro dos 13 algoritmos aprovados em processo QGIS isolado, exit 0.
