# AgroPlan — plugin QGIS de planejamento agrícola

## Intenção e autorização
Implementar a proposta pesquisada na conversa, com a alteração explícita do usuário: nenhuma sequência obrigatória, nenhum requisito de executar todas as ferramentas. O usuário autorizou o desenvolvimento. As decisões abaixo são propostas técnicas do implementador.

## Arquitetura
Plugin Python/PyQGIS, QGIS >= 3.40, imports Qt via qgis.PyQt. Um painel pesquisável de ferramentas independentes abre os diálogos nativos de Processing. O mesmo provider disponibiliza algoritmos para execução individual, modelos e lotes. Nenhum estado de conclusão de etapas habilita ferramentas. Camadas externas são entradas válidas.

Geometrias e raster são calculados pelo núcleo QGIS/GDAL. GRASS é uma dependência opcional detectada em tempo de execução para hidrologia. Ferramentas que não usam GRASS continuam funcionando sem ele. Sem instalação de dependências em tempo de uso, serviços externos, IA ou controle direto CAN/ISOBUS.

## Capacidades da entrega
- Área operacional, limites externos/internos e cabeceira a partir de polígono, obstáculos e afastamentos.
- Linhas AB retas por azimute, espaçamento e deslocamento inicial global; referências curvas por offsets com verificação de geometria e raio mínimo.
- Corredores dos dois rodados do pulverizador e segmentos de desligamento por interseção com linhas de semeadura. O usuário pode fornecer linhas de semeadura e trajetórias de pulverizador externas. Bitola, pneu e tolerância são parâmetros explícitos. Saída geométrica para planejamento, sem alegar compatibilidade universal de comando por monitor.
- Altimetria por curvas de nível; declividade percentual/graus e aspecto; perfil longitudinal de linhas sobre MDT.
- Avaliação de sentidos de plantio retos por cobertura, quantidade/comprimento de passadas e declividade amostrada, sem recomendar limites agronômicos universais.
- Direção/acúmulo/rede de fluxo e bacias via GRASS r.watershed disponível no registro; armazenamento superficial por r.lake e volume geométrico, com entradas independentes.
- Cálculo independente de água disponível no solo por capacidade de campo, ponto de murcha e profundidade radicular, explicitamente distinto de armazenamento superficial.
- Exportação neutra usando salvar camada QGIS, formatos GPKG/GeoJSON/SHP; ligação opcional ao LK-Technik via ação de abertura, sem importação de módulos internos e sem prometer formato de desligamento por fabricante.

## Dados e validações
Operações de distância exigem CRS projetado em metros; todas as entradas vetoriais devem ser compatibilizadas por transformação explícita quando necessário. Geometrias vazias/inválidas, números não finitos, larguras negativas, tolerâncias e limites de custo devem gerar erros claros. Não alterar as camadas de origem. Processar seleção por contrato nativo Processing. Cancelamento deve interromper o algoritmo sem apresentar execução parcial como completa.

Raster de origem preservado; hidrologia usa extensão contribuinte fornecida, sem recorte automático ao talhão. Metadados e ajuda explicitam MDT versus MDS, datum/unidades, geometria versus retenção real, parâmetros de monitor e limitações em curvas.

## Estratégias consideradas
1. Apenas modelos Processing: ótimo reaproveitamento, pouca organização de domínio.
2. Plugin leve + provider próprio: adotado para organizar ferramentas, validações e regras agrícolas sobre o núcleo existente.
3. Fork integral de outro plugin: evitado nesta entrega para reduzir acoplamento e não assumir compatibilidade operacional não testada. Exportação específica fica na integração manual com ferramentas já existentes.

## Verificação
Testes numéricos sem QGIS usando unittest; testes reais de integração offscreen quando houver runtime QGIS; validação estrutural do ZIP e compilação de todos os módulos. Dados sintéticos projetados, com valores esperados calculados manualmente: retângulo com ilha, linhas norte/sul, bitola e pneu conhecidos, plano de elevação conhecido, recorte de rastro e execução fora de qualquer sequência. Documentar todos os testes que não puderem rodar, sem confundir skip com aprovação.
