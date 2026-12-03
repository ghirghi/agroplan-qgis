# Pontos topográficos no AgroPlan

As cinco ferramentas independentes ficam no grupo **Pontos topográficos**. As camadas de entrada aceitam pontos simples e a opção do QGIS de processar somente feições selecionadas. A validação, a redução e a sinalização preservam os atributos e os valores Z geométricos das feições copiadas.

| Algoritmo | Parâmetros de entrada | Saídas |
| --- | --- | --- |
| `import_xyz` | `INPUT` arquivo CSV, TXT ou XYZ em UTF-8. `HEADER` cabeçalho (sim). `DELIMITER` vírgula (0), ponto e vírgula (1), tabulação (2) ou espaços (3). `DECIMAL` ponto (0) ou vírgula (1). `X_COLUMN`, `Y_COLUMN`, `Z_COLUMN` nomes ou posições a partir de 1 (1, 2 e 3). `CRS` SRC das coordenadas. | `OUTPUT` pontos 3D com `x`, `y`, `z` e `linha`. Cada linha deve ter a quantidade de colunas indicada pelo cabeçalho ou pelo primeiro registro. Um erro em uma coordenada inclui a linha e a coluna, sem gravar a saída. |
| `validate_points` | `INPUT` pontos. `Z_FIELD` campo numérico opcional. Se vazio, a validação usa o Z geométrico. | `OUTPUT` pontos com `qc_xy`, `qc_z`, `qc_dup`, `qc_ok` e `src_fid`. `ISSUES` tabela com `src_fid`, `codigo` e `descricao`. As ocorrências são `XY_INVALIDO`, `Z_INVALIDO` e `XY_DUPLICADO`. Todos os pontos que compartilham o mesmo XY são sinalizados como duplicados. |
| `reduce_points` | `INPUT` pontos. `METHOD` grade (0), distância mínima (1), percentual (2) ou quantidade (3). `DISTANCE` tamanho da célula ou distância em metros (5). `GRID_EXTREMES` ativa os extremos de cota em vez da escolha pelo centro da célula (desativado). `Z_FIELD` campo de cota opcional para os extremos. `PERCENT` percentual (50). `COUNT` quantidade (1.000). `SEED` semente (0). `KEEP_FIELD` marcação opcional de pontos críticos. | `OUTPUT` subconjunto de pontos originais. Os pontos críticos são mantidos mesmo quando excedem a quantidade solicitada ou estão próximos entre si. A seleção por percentual arredonda a quantidade de pontos para cima. |
| `point_outliers` | `INPUT` pontos. `Z_FIELD` campo opcional de cota em metros. `RADIUS` raio em metros (25). `NEIGHBORS` máximo de vizinhos (8). `MIN_NEIGHBORS` mínimo para avaliação (3). `METHOD` limite de resíduo (0) ou desvio absoluto mediano, MAD (1). `THRESHOLD` limite mínimo em metros (0,5). `MAD_FACTOR` fator da MAD (3). | `OUTPUT` pontos com `z_viz` (número de vizinhos), `z_med` (mediana), `z_resid` (cota menos mediana), `z_lim` (limite aplicado) e `z_status` (`OK`, `DISCREPANTE` ou `SEM_VIZINHOS`). |
| `point_density` | `INPUT` pontos. `MASK` máscara poligonal opcional. `EXTENT` extensão opcional. `CELL_SIZE` lado da célula em metros (10). | `OUTPUT` polígonos com `coluna`, `linha`, `n_pontos`, `area_m2` e `pts_m2`. Inclui células de contagem zero. A máscara exclui pontos nas suas bordas e recorta as áreas usadas no cálculo. |

As operações de distância usam SRC projetado em metros. A grade usa a origem do SRC e ajusta a extensão fornecida para fora, aos limites das células. A seleção por distância mínima usa a ordem dos identificadores da origem. A seleção por quantidade e percentual usa a semente sobre a mesma ordem. Campos de controle com nomes já presentes na camada recebem sufixos numéricos.

O limite é de 250 mil pontos por execução, 128 MiB por arquivo tabular, 100 mil células de densidade e 64 vizinhos por ponto. As buscas e os recortes também têm limites de trabalho. A validação lê geometrias mesmo se a configuração do projeto suprimir feições inválidas.

## Verificação no QGIS 3.44.16

```powershell
$env:QT_QPA_PLATFORM = 'offscreen'
$env:QGIS_CUSTOM_CONFIG_PATH = Join-Path (Get-Location) '.runtime/qgis-profile-points02'
& '.runtime/osgeo4w/bin/python-qgis-ltr.bat' -m unittest tests.test_point_math tests.test_points_qgis -v
```

Os 18 testes passaram sem falhas, erros ou saltos. Eles cobrem a preservação do arquivo de origem, cotas em campo numérico de camada 2D e em geometria 3D, validação independente de XY e Z, seleção, quantidade, extremos, discrepâncias, lacunas de cobertura, máscara com ilha e cancelamento. Uma verificação adicional pela entrada normal do Processamento abriu as saídas de importação e validação em GeoPackage e confirmou que a tabela registrou uma cota geométrica infinita.

Para repetir a suíte com GRASS, consulte o [relatório de runtime](runtime-report.md) e acrescente `--require-grass`.
