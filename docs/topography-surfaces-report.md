# Geração, amostragem e precisão de terreno — 0.2

`generate_dtm` aceita pontos ou curvas externos, campo `Z_FIELD` ou geometria 3D, `METHOD` (TIN linear 0, TIN cúbico 1, IDW 2), `RESOLUTION`, `POWER`, `BREAKLINES`/`BREAK_Z_FIELD`, `MASK` e `EXTENT`. Polígono e extensão são opcionais. Pontos externos à máscara continuam na interpolação. A grade é expandida a células inteiras da resolução solicitada, ancoradas em xmin/ymax. A máscara respeita a grade e as ilhas, sem realinhamento silencioso à origem zero. Limites: 20 milhões de células, 200 mil feições e um milhão de vértices de apoio; IDW tem limite adicional de trabalho.

`sample_elevations` recebe `DEM`, `BAND`, `POINTS` opcionais, `GRID_SPACING`, `MASK` opcional e `OUTPUT`. Sem pontos, cria grade; com pontos, preserva atributos e expande partes. Campos de origem chamados fid são renomeados para evitar chaves duplicadas de GeoPackage. Campos novos: source_fid, part_no, elev_m e valid_z, com sufixos em colisões.

`terrain_accuracy` recebe `DEM`, `BAND`, `POINTS`, `Z_FIELD`, `OUTPUT` e `SUMMARY`. O erro é MDT menos controle; o resumo contém n_valid, n_nodata, bias_m, mae_m, rmse_m e max_abs_m. Controles devem ser independentes do apoio utilizado na interpolação. Limite de 500 mil pontos.

`prepare_hydrology` chama o GRASS r.fill.dir e retorna CONDITIONED, DEPRESSIONS, ALTERED_CELLS, DIRECTION e PROBLEM_AREAS opcionais. Preserva o terreno original e exige mesma grade na comparação de profundidades. Não interpreta depressões como artefatos automaticamente: a superfície condicionada e as alterações devem ser revisadas.

`extract_ground_points` filtra `CLASSIFICATION` (2 por padrão) existente em `INPUT` LAS/LAZ e grava `OUTPUT`. `dtm_from_cloud` usa essa classificação, `RESOLUTION` e `MASK` opcional para TIN. Ambos exigem PDAL somente ao executar. Não realizam classificação nova. A máscara é intersectada com a cobertura da nuvem antes de dimensionar o recorte. Limite de 30 milhões de pontos e 20 milhões de células.

Saídas raster dessas funções são GeoTIFFs. São processadas em estágios temporários e publicadas após concluir e verificar cancelamento; saídas anteriores são preservadas em falhas. A proteção de arquivos inclui dependências de VRT. O PDAL reserva # em modelos de nome LAS; a filtragem usa um temporário controlado no perfil QGIS antes de copiar ao destino.

Os testes reais verificaram planos conhecidos, máscara com ilha e apoio externo, resolução/origem exatas, controles/erros, múltiplas partes e FID, fonte sem SRC, depressões, VRT, cancelamento e LAS 1.2 classificado com solo/vegetação. A suíte integrada e o empacotamento são registrados em `../VALIDATION.md`.
