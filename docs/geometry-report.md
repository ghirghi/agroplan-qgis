# Geometria agrícola e rastros

Os cinco algoritmos recebem diretamente as camadas selecionadas no Processing. Cada um preserva as camadas de origem. A camada que define o SRC de cálculo exige uma projeção em metros. Entradas secundárias em outro SRC válido são reprojetadas para o SRC de cálculo.

| ID e classe | Parâmetros | Saídas |
| --- | --- | --- |
| `operational_area` · `OperationalAreaAlgorithm` | `INPUT` talhões, `OBSTACLES` opcional, `EDGE_CLEARANCE`, `OBSTACLE_CLEARANCE`, `HEADLAND_WIDTH` | `OPERATIONAL_AREA` e `HEADLAND` com `area_m2`. `EXTERNAL_BOUNDARY` e `INTERNAL_BOUNDARY` com `length_m`. |
| `straight_lines` · `StraightLinesAlgorithm` | `INPUT` área, `AZIMUTH` horário a partir do norte da grade, `SPACING`, `PHASE` | `OUTPUT` com `pass_idx` global e assinado e `length_m`. Partes da mesma passada compartilham o índice. |
| `curved_lines` · `CurvedLinesAlgorithm` | `INPUT` linhas de referência, `AREA` opcional, `SPACING`, `OFFSET_COUNT` de cada lado, `MIN_RADIUS` | `OUTPUT` com `ref_fid`, `ref_part`, `pass_idx`, `offset_m` e `length_m`. |
| `tramline_corridors` · `TramlineCorridorsAlgorithm` | `INPUT` linhas centrais do pulverizador, `TRACK_WIDTH`, `TIRE_WIDTH`, `TOLERANCE` | `OUTPUT` com dois corredores por parte de cada passada e campos `pass_fid`, `part`, `side`, `offset_m` e `width_m`. |
| `planting_exclusions` · `PlantingExclusionsAlgorithm` | `INPUT` linhas de semeadura, `CORRIDORS` polígonos | `OUTPUT` com `row_fid`, `length_m` e os atributos da semeadura. Campos conflitantes e o campo `fid` de origem recebem prefixo `src_`. |

## Decisões

- Área operacional é a porção plantável após afastamentos e reserva da cabeceira. Os limites descrevem o perímetro e os anéis de obstáculos da área disponível após afastamentos. A cabeceira acompanha tanto os limites externos quanto as ilhas. Obstáculos pontuais e lineares recebem uma margem positiva.
- Cada reta usa a mesma origem XY do SRC, com fase positiva à direita do azimute. As curvas calculam offsets assinados por linha de referência. A verificação de raio usa uma aproximação em três pontos sobre cada trecho de saída, após recorte quando houver. A estimativa depende da segmentação da referência e do intervalo de medição.
- Cada corredor corresponde a um rodado, com largura igual à do pneu mais duas vezes a tolerância. As exclusões usam a união dos corredores candidatos por linha para contar trechos sobrepostos uma vez. A saída contém as geometrias e o comprimento de cada trecho para planejamento de desligamento individual.
- Há limites de feições, vértices e custo de sobreposição. O cancelamento interrompe o cálculo com erro. As geometrias são produzidas antes da criação dos destinos de saída.

## Verificação

- RED no Python 3.12 antes da implementação registrou ausência do módulo numérico `agroplan.core.machines`.
- RED no QGIS LTR 3.44.16 reproduziu a rejeição de uma reta de 10 m dentro do polígono de recorte devido a uma curva de raio estimado de 0,88 m fora do polígono. Com a validação aplicada ao trecho de saída, o teste passou.
- GREEN no QGIS LTR 3.44.16 com `-m unittest tests.test_machines tests.test_geometry_qgis tests.test_tramlines_qgis -v` aprovou os 20 testes, incluindo 17 de integração, sem pulos. O runtime emitiu avisos de depreciação sobre o construtor de campos de atributos.
- `python -m compileall -q` compilou os módulos da tarefa e seus testes.
