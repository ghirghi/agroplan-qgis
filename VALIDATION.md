# Validação do AgroPlan 0.2.0

Data: 2026-12-02.

## Ambiente realmente executado

- Windows, QGIS 3.44.16 LTR (Solothurn), Python 3.12.16, GDAL 3.13.3, GRASS GIS 8.5.0 e backends PDAL reais.
- Runtime OSGeo4W extraído em `.runtime`, sem instalação global. Ele não integra os ZIPs.
- Interface Qt e mapa verificados em renderização offscreen com dados sintéticos; prévia em `docs/agroplan-preview.png`.
- A API foi escrita para QGIS >= 3.40, com imports `qgis.PyQt` e metatipos Qt compatíveis. QGIS 3.40, QGIS 4/Qt6, Linux e macOS não foram executados nesta validação.

## Resultado da suíte final

**135 testes aprovados; 0 falhas; 0 erros; 0 testes pulados. Código de saída do processo: 0.**

Comando executado no ambiente QGIS configurado:

```text
python-qgis-ltr.bat scripts/run_qgis_tests.py --require-grass --require-pdal
```

O comando exige presença real de `r.lake`, `r.watershed`, `pdal:filter` e `pdal:exportrastertin` antes de iniciar. A saída completa da execução local está em `.runtime/release02.log`; os fontes dos testes integram o ZIP de código-fonte. As instruções de ambiente estão em `docs/runtime-report.md`. O baseline 0.1.0 tinha 63 testes aprovados, preservados nesta expansão.

## Comportamentos verificados

- Catálogo independente, busca com/sem acentos, seleção direta de rastros e abertura do painel sem camadas ou histórico.
- Registro de todos os 35 algoritmos, carga/descarga e recarga do plugin.
- Área operacional, cabeceira, ilhas, multipartes, seleção de feições e reprojeção de obstáculos/referências.
- Paralelas AB com fase global; fase retornada pelo comparador reproduzindo contagem e comprimento das passadas.
- Curvas com verificação de raio nos trechos que restam após o recorte.
- Dois rodados com bitola/pneu/tolerância; exclusões com entradas externas, reprojeção e preservação de atributos de linha.
- Declividade, aspecto e perfis em planos conhecidos; tratamento de NoData sem ligar amostras através de lacunas.
- Falha clara em geometrias inválidas, mesmo com configuração do QGIS para ignorá-las.
- Acúmulo, direção, rede e bacias produzidos pelo GRASS real.
- Depressões desconectadas: apenas as células conectadas à semente geram armazenamento; caso conhecido de 500 m³ e 200 m².
- Capacidade de água disponível no solo calculada em mm com parâmetros volumétricos.
- Exportação vetorial verificada independentemente pelo OGR; manifesto por fabricante sem alegar comando nativo.
- Colisões de arquivos rejeitadas antes da gravação, incluindo entrada/saída, duas saídas e manifesto; proteção da identificação da linha em Shapefile.
- ZIP instalável e ZIP de fontes sem runtime, caches ou dados de usuário.

## Preparação topográfica e linhas acrescentadas

- Importação de XYZ com cabeçalho ou índices, decimal/separador, SRC, preservação da origem e erros por linha.
- Validação independente de XY/Z, duplicatas, ocorrências, seleção e saídas GeoPackage.
- Redução determinística por grade, distância, percentual e quantidade, mantendo pontos críticos e extremos de cota quando solicitados.
- Discrepâncias de cota sem exclusão automática; densidade com células vazias e máscaras com ilhas.
- MDT TIN/IDW de plano conhecido com e sem polígono, apoio externo preservado, resolução/origem exatas e rejeição de linhas de quebra sem SRC.
- Extração real de LAS classificado: nove pontos de solo entre dez pontos totais, sem nova classificação; MDT TIN reproduzindo o plano de solo.
- Reamostragem média, NoData e NaN; suavização mediana; alinhamento a grade deslocada e reprojeção métrica.
- Recorte estreito, ilhas, prioridade de mosaico, falhas internas limitadas, deslocamento vertical, volumes pareados e pirâmides internas numa cópia.
- Amostragem em grade, precisão independente, múltiplas partes com identificadores preservados sem conflito de chave GeoPackage.
- Cancelamento sem publicar MDT parcial nem alterar destino anterior; VRT protege seus TIFFs subjacentes; máscaras de nuvem respeitam cobertura/custo.
- Suavização Chaikin com intervalo e máximo de vértices, preservação de extremos/fechamento/partes/atributos, limites prévios e controles aproximados de raio/desvio.
- Simplificação Douglas–Peucker com redução de vértices, tolerância métrica e preservação de extremos.

## Limites desta entrega

Os testes usam dados sintéticos; não houve ensaio físico em trator, pulverizador, plantadeira ou monitor. HORSCH, John Deere, Case IH e Stara estão disponíveis como destinos documentados no manifesto de intercâmbio. A conversão em comandos nativos e sua execução dependem de modelo, firmware, ativações e validação operacional. O plugin entrega geometria de planejamento e não controla equipamentos.

GRASS e PDAL são opcionais por ferramenta. Nuvens precisam de classe de solo existente. Os tratamentos de linhas são XY (2D); novas cotas devem ser amostradas em um MDT adequado. Suavizar linhas independentes não garante paralelismo, cobertura ou cinemática. Armazenamento superficial potencial, água disponível no solo e retenção efetiva de chuva são produtos distintos.
