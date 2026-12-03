# Tratamento de linhas de máquina

As ferramentas do grupo **Tratamento de linhas** aceitam diretamente camadas externas de linhas em SRC projetado em metros e respeitam seleções do Processing. Cada feição mantém seus atributos e os extremos XY de cada parte. A saída é 2D. Amostre um MDT para obter cotas atualizadas.

| ID e classe | Parâmetros de entrada | Saída |
| --- | --- | --- |
| `smooth_machine_lines` · `SmoothMachineLinesAlgorithm` | `INPUT`, `ITERATIONS` de 1 a 5, `OFFSET` de 0,01 a 0,49, `VERTEX_INTERVAL` em metros, `MAX_VERTICES` por feição, `MIN_RADIUS` em metros, `MAX_DEVIATION` em metros | `OUTPUT` com linhas suavizadas e amostradas. |
| `simplify_machine_lines` · `SimplifyMachineLinesAlgorithm` | `INPUT`, `TOLERANCE` em metros, `MAX_DEVIATION` em metros | `OUTPUT` com linhas simplificadas. |

As duas saídas incluem `verts_in` e `verts_out`. Se os nomes já existirem, os novos campos recebem sufixo. O atributo `fid` da origem recebe o nome `src_fid` ou variante disponível para evitar colisão com chave primária de destino.

## Comportamento

- Chaikin suaviza os cantos antes da amostragem. O intervalo é medido ao longo da linha suavizada, começando no primeiro vértice de cada parte e incluindo o último. O intervalo final pode ser menor. Uma volta fechada mantém o ponto de fechamento e exige pelo menos quatro vértices. Como as cordas aproximam a trajetória suave, cada linha requer conferência de espaçamento com as demais passadas e das restrições da máquina. O raio mínimo opcional é estimado em três pontos nos trechos de saída. [API de suavização QGIS 3.40](https://api.qgis.org/api/3.40/classQgsGeometry.html)
- A simplificação usa o método de Douglas–Peucker com preservação de topologia do GEOS via QGIS e limita a contagem final à da feição original. Em curvas nativas segmentizadas durante a leitura, uma tolerância muito pequena pode exigir mais vértices que os pontos de controle da origem e é rejeitada. [Implementação QGIS 3.40](https://api.qgis.org/api/3.40/qgsgeos_8cpp_source.html)
- O limite de desvio usa Hausdorff amostrado, com avaliação de pontos intermediários de cada segmento. Zero desativa as verificações opcionais de raio e desvio. [API de Hausdorff QGIS 3.40](https://api.qgis.org/api/3.40/classQgsGeometry.html)
- O limite intermediário é calculado antes de chamar Chaikin a partir do número de vértices segmentizados e do fator máximo de crescimento pelas iterações. A contagem de amostras de todas as partes é conferida antes de gerar a geometria final de cada feição. Exceder os limites de vértices ou desvio interrompe a operação. O programa conserva o intervalo solicitado.
- As ferramentas rejeitam entradas e saídas com autointerseção e verificam se o destino coincide com o arquivo de origem. O cancelamento interrompe com erro e as geometrias são preparadas antes de abrir a saída.

## Verificação

- RED em QGIS LTR 3.44.16 mostrou ausência de `core.line_math` e `algorithms.line_tools` antes da implementação.
- GREEN no runtime real com `-m unittest tests.test_line_math tests.test_line_tools_qgis tests.test_machines tests.test_geometry_qgis tests.test_tramlines_qgis -v` aprovou 37 testes sem pulos. São 17 novos casos com cinco testes numéricos e 12 integrações. As integrações cobrem intervalos, extremos, voltas fechadas, limite compartilhado entre partes, raio, desvio, seleção e atributos, Z da origem, proteção de origem, SRC e cancelamento.
- Os cinco testes numéricos também passaram com `python -m unittest tests.test_line_math -v` no Python sem QGIS. Os quatro módulos da tarefa passaram pelo `compileall`.
