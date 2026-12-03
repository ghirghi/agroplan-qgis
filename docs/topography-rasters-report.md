# Preparação de MDTs no AgroPlan

Cada ferramenta aceita as entradas indicadas diretamente no Processamento do QGIS. Todas gravam `OUTPUT` em um GeoTIFF Float64 com NoData explícito. Os arquivos de entrada são abertos para leitura e a saída é publicada após o processamento. A verificação de colisões inclui a lista completa de MDTs e os arquivos associados indicados pelo GDAL.

| ID | Entradas | Operação e saídas |
| --- | --- | --- |
| `agroplan:resample_dtm` | `DEM`, `RESOLUTION` (m), `METHOD` | Mantém o canto superior esquerdo e ajusta o tamanho da célula. A grade cobre a extensão original. |
| `agroplan:smooth_dtm` | `DEM`, `WINDOW` (lado ímpar de 3 a 15 células), `METHOD` (0 média, 1 mediana) | Calcula em blocos com vizinhança nas bordas internas. Preserva células originalmente NoData. |
| `agroplan:clip_dtm` | `DEM`, `EXTENT` ou `MASK` poligonal, ou ambos | Ajusta o recorte às bordas das células de origem. A máscara seleciona pelo centro e respeita as ilhas. |
| `agroplan:mosaic_dtm` | `INPUTS` (lista ordenada) | Une grades no mesmo SRC e com espaçamento e origem compatíveis. Em sobreposições, prevalece a última cota válida. |
| `agroplan:align_dtm` | `DEM`, `REFERENCE`, `METHOD` | Reprojeta para o SRC horizontal e a grade exata da referência. Preserva o datum vertical declarado do MDT de entrada. |
| `agroplan:fill_dtm_gaps` | `DEM`, `SEARCH_DISTANCE` (1 a 64 pixels), `MAX_HOLE_PIXELS` (1 a 10.000 células) | Estima cotas com GDAL em falhas internas conectadas pelos lados. Células na borda ou em falhas grandes permanecem vazias. |
| `agroplan:shift_elevation` | `DEM`, `OFFSET` (m) | Soma um deslocamento uniforme às cotas válidas. |
| `agroplan:compare_dtm` | `BEFORE`, `AFTER` | Grava posterior menos anterior. Retorna `CUT_M3`, `FILL_M3` e `VALID_PIXELS` em grades idênticas. |
| `agroplan:build_overviews` | `DEM`, `LEVELS` (1 a 8) | Copia as cotas e cria pirâmides internas por média, em fatores de 2 até uma célula. |

Em reamostragem e alinhamento, `METHOD` usa 0 para vizinho mais próximo, 1 para bilinear, 2 para média, 3 para mínimo, 4 para máximo e 5 para mediana. O GDAL usa a grade base. Uma cópia intermediária converte máscaras e valores não finitos em NoData antes da interpolação. [GDAL Warp](https://gdal.org/en/stable/programs/gdalwarp.html).

Use uma banda, cotas em metros, SRC projetado em metros e grade regular sem rotação. As cotas precisam estar gravadas com escala e deslocamento já aplicados. Confira o datum vertical antes de combinar superfícies, especialmente quando o arquivo não o declara. A comparação soma corte e aterro sobre a área planar das células válidas nos dois MDTs. [Modelo de dados raster do GDAL](https://gdal.org/en/stable/user/raster_data_model.html).

O limite é de 25 milhões de células por grade. O preenchimento analisa até 4 milhões de células. O mosaico aceita até 64 entradas e 100 milhões de células de leitura. A suavização limita o tamanho da janela e o produto de células por posições da janela. A máscara de recorte aceita até um milhão de vértices. O GeoTIFF temporário é gravado no diretório de destino. Em reamostragem, reserve espaço também para a grade intermediária. Destinos com arquivos auxiliares preexistentes exigem outro nome para preservar a associação dos arquivos.

## Verificação

- 5 testes numéricos e 15 testes reais de integração passaram no QGIS 3.44.16 com GDAL 3.13.3 no Windows, sem interface gráfica.
- Os casos reais cobrem as nove ferramentas, incluindo reamostragem de NaN, origem de grade deslocada, reprojeção métrica, máscara com ilha, prioridade no mosaico, limite de falhas, escala não aplicada, volumes pareados, pirâmides internas e colisão com qualquer entrada. O cancelamento durante a escrita preservou integralmente a saída anterior.
- Os testes de regressão reproduziram o NaN indevido na reamostragem e o recorte estreito vazio na última célula antes das correções.
