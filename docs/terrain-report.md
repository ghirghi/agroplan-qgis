# Terreno, hidrologia e sentidos de plantio

Os algoritmos do AgroPlan aceitam as entradas diretamente do QGIS. Os IDs abaixo são estáveis para a caixa de ferramentas, o console Python e o Modelador.

| ID | Parâmetros | Saídas |
| --- | --- | --- |
| `agroplan:contours` | `DEM`, `BAND`, `INTERVAL` (m) | `OUTPUT` com linhas de nível e cota no campo `elev_m` |
| `agroplan:slope_aspect` | `DEM`, `BAND`, `AS_PERCENT` | Rasters `SLOPE` e `ASPECT`. Aspecto é o azimute de descida a partir do norte da grade |
| `agroplan:line_profile` | `DEM`, `BAND`, `LINES`, `STEP` (m) | Pontos `OUTPUT` com `line_fid`, `part`, `dist_m`, `elev_m` e `slope_pct` |
| `agroplan:soil_water` | `FIELD_CAPACITY` e `WILTING_POINT` (% volumétrico), `ROOT_DEPTH` (m) | `AVAILABLE_MM` na profundidade radicular, assumindo teores representativos do perfil |
| `agroplan:watershed` | `DEM`, `THRESHOLD` (células) | Rasters selecionáveis `DIRECTION`, `ACCUMULATION`, `STREAMS` e `BASINS` |
| `agroplan:surface_storage` | `DEM`, `POINT`, `WATER_LEVEL` (cota de água em m) | Raster `DEPTH` (m), volume `VOLUME_M3` e área de células preenchidas `WET_AREA_M2` |
| `agroplan:planting_orientation` | `AREA`, `SPACING` (m), `ANGLE_MIN`, `ANGLE_MAX`, `ANGLE_STEP` (°), `DEM` opcional, `BAND`, `SAMPLE_STEP` (m) | Tabela `OUTPUT` com azimute, contagem de passadas, comprimento total e médio, cobertura e métricas opcionais de declividade |

O MDT usa um SRC projetado em metros. As cotas devem estar em metros e a banda deve armazenar os valores já convertidos, com escala 1 e deslocamento 0. Para hidrologia o MDT tem banda única e pixels quadrados, pois o GRASS Processing usa uma resolução única para a região. A drenagem considera toda a extensão do raster fornecido. O armazenamento é o volume geométrico no nível escolhido e considera células conectadas com lâmina positiva. As acumulações negativas do GRASS indicam possíveis subestimativas na borda. [GRASS r.watershed](https://grass.osgeo.org/grass-stable/manuals/r.watershed.html), [GRASS r.lake](https://grass.osgeo.org/grass-stable/manuals/r.lake.html).

O perfil amostra o pixel que contém cada ponto, mede no SRC do MDT e reinicia as distâncias a cada parte da linha. Os campos de declividade usam a diferença de cota entre amostras consecutivas válidas. A orientação usa o SRC da área para as distâncias, o norte da grade para o azimute e a faixa de espaçamento recortada para estimar cobertura. As métricas de declividade da tabela representam o valor absoluto, ponderado pelo comprimento na média, e incluem a proporção amostrada. A amostragem é limitada a um milhão de pontos por execução. A comparação angular permite até 360 sentidos e 100 mil operações de recorte.

## Verificação

- 6 testes numéricos passaram com Python 3.12 e também no runtime do QGIS.
- 12 testes de integração passaram com QGIS 3.44.16 e GRASS 8.5.0 no Windows offscreen, incluindo GDAL, NoData, conversão de SRC, proteção do MDT de origem, cobertura com ilha, ausência de módulo GRASS no registro e ambos os resultados hidrológicos.
- O ambiente com GRASS exigiu `GISBASE` apontando para o diretório `grass85` da distribuição OSGeo4W. A consulta ao registro aceita os IDs de provedor `grass` e `grass7` e confere as definições em tempo de execução. O QGIS 3.40 foi consultado para as interfaces públicas. O ensaio offscreen foi realizado em 3.44. [Descritores GRASS da linha QGIS 3.40](https://github.com/qgis/QGIS/tree/release-3_40/python/plugins/grassprovider/description), [API de processamento do QGIS 3.40](https://api.qgis.org/api/3.40/classQgsProcessingAlgorithm.html).
