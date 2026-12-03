# AgroPlan 0.3.0 para QGIS

Plugin de planejamento agrícola com ferramentas independentes. Escolha uma ferramenta no painel ou na Caixa de Ferramentas de Processamento. **Não há sequência obrigatória, etapas bloqueadas ou necessidade de usar todas as funções.** Camadas existentes e produzidas por outros programas são aceitas.

## Instalação

1. Use QGIS 3.40 ou superior. O pacote utiliza `qgis.PyQt` para compatibilidade Qt5/Qt6; a versão efetivamente testada está em `VALIDATION.md`.
2. Abra **Complementos → Gerenciar e instalar complementos → Instalar a partir de ZIP**.
3. Gere o instalador com `python scripts/build_plugin.py`, selecione `dist/agroplan-0.3.0.zip` e ative **AgroPlan**. Se atualizar uma versão já carregada, reinicie o QGIS após instalar.
4. Abra **Complementos → AgroPlan → AgroPlan — ferramentas agrícolas**, ou procure `AgroPlan` na Caixa de Ferramentas de Processamento.

Para uso local basta o ZIP. O pacote não foi publicado no repositório público QGIS.

## Ferramentas disponíveis

| Ferramenta | Entradas independentes | Resultado |
|---|---|---|
| Área operacional, limites e cabeceira | Talhão, obstáculos opcionais, afastamentos, largura da cabeceira | Interior de trabalho, cabeceira, limites externos e internos |
| Linhas retas AB | Qualquer área poligonal, azimute, espaçamento, deslocamento inicial | Passadas recortadas com identificação do padrão |
| Paralelas curvas | Referência linear, espaçamento, quantidade e área opcional | Cópias paralelas verificadas quanto à geometria e raio mínimo |
| Corredores dos rodados | Trajetórias centrais do pulverizador, bitola, pneu e tolerância | Faixas geométricas dos pneus |
| Desligamento no rastro | Linhas **individuais de semeadura** e corredores dos rodados | Segmentos de exclusão do plantio |
| Altimetria | Raster de elevação, intervalo e banda | Curvas de nível |
| Declividade e aspecto | Raster de terreno | Mapas de declividade e orientação da vertente |
| Perfil longitudinal | Linhas existentes, terreno e intervalo de amostragem | Pontos com distância, cota e declividade longitudinal |
| Comparar sentidos do plantio | Área, espaçamento, direções candidatas e terreno opcional | Tabela de indicadores por sentido |
| Direção e acúmulo de escoamento | Terreno da área contribuinte | Acumulação, direção, bacias e rede potencial |
| Armazenamento superficial potencial | Terreno, ponto e cota da água | Profundidade conectada e volume geométrico |
| Água disponível no solo | Capacidade de campo, ponto de murcha e profundidade radicular | Água disponível em mm |
| Exportar camada | Qualquer vetor | GeoPackage, GeoJSON, Shapefile ou outro formato vetorial suportado pelo QGIS |

Cada diálogo apresenta os seus próprios parâmetros e ajuda. Os algoritmos também podem ser utilizados em lote, no Model Designer ou por `processing.run('agroplan:nome', parametros)`.

## Preparação topográfica acrescentada na versão 0.2

O catálogo reúne **39 ferramentas independentes**. Além das ferramentas agrícolas acima, inclui:

| Função | Uso |
|---|---|
| Importar XYZ | CSV/TXT/XYZ com cabeçalho ou posições das colunas, separador, decimal e SRC explícitos |
| Validar pontos | Registrar coordenadas/cotas inválidas e duplicatas, mantendo os pontos e uma tabela de ocorrências |
| Reduzir pontos | Grade, distância mínima, percentual ou quantidade, com semente e preservação de pontos críticos marcados |
| Sinalizar discrepantes | Comparar cotas com vizinhança e mediana, sem exclusão automática |
| Densidade e lacunas | Células com contagens e áreas sem apoio, com extensão/polígono opcionais |
| Gerar MDT | TIN linear/cúbico ou IDW, usando campo Z ou geometrias 3D de pontos/curvas e linhas de quebra opcionais |
| Solo LAS/LAZ | Filtrar classe já existente (por padrão 2) e interpolar MDT TIN via PDAL opcional |
| Simplificar MDT | Alterar resolução, com vizinho, bilinear, média, mínimo, máximo ou mediana |
| Suavizar MDT | Média ou mediana em janela limitada, preservando células originalmente sem dados |
| Recortar, unir e alinhar | Máscara/extensão opcionais, mosaico de grades compatíveis e alinhamento exato à referência |
| Preencher falhas | Limites de distância e quantidade de células por falha interna; grandes lacunas e bordas preservadas |
| Ajustar cotas | Deslocamento vertical constante em metros; não realiza conversão automática de datum geoidal |
| Comparar terrenos | Diferença posterior menos anterior e volumes de corte/aterro em células válidas das duas grades |
| Pirâmides | Cópia com níveis de visualização, mantendo a resolução analítica base |
| Extrair cotas | Pontos externos ou grade gerada na hora, com máscara opcional |
| Verificar precisão | Controles independentes, mapa de erros, viés, MAE, RMSE e máximo absoluto |
| Preparar hidrologia | Cópia condicionada pelo GRASS e profundidade das depressões alteradas para revisão |

Na geração do MDT, o polígono é **opcional**. Sem máscara, usa-se a extensão dos dados ou a extensão informada. Com máscara, os pontos de apoio externos continuam disponíveis e o recorte é aplicado ao final, respeitando ilhas. A resolução solicitada é mantida por células inteiras, ancoradas no canto superior esquerdo; a última borda pode ultrapassar a extensão informada para completar uma célula.

O filtro LAS/LAZ usa uma classificação existente, sem classificar solo novamente. Cotas, unidades e referência vertical do levantamento devem ser conferidas. NoData alterado apenas nas propriedades da camada precisa ser exportado para o arquivo antes de cálculos GDAL; a ferramenta informa essa condição em vez de usar valores silenciosamente diferentes.

## Suavização e simplificação de linhas

**Suavizar linhas de máquinas** oferece intensidade Chaikin (fração/iterações), **intervalo de novos vértices em metros** e **máximo de vértices por feição**, somando suas partes. As estações são medidas ao longo da curva suavizada. Os extremos são mantidos e o último intervalo pode ser menor; o limite nunca aumenta silenciosamente o espaçamento solicitado. Há verificações opcionais de raio mínimo e desvio máximo aproximados.

**Simplificar linhas de máquinas** reduz vértices por tolerância métrica Douglas–Peucker, com controle opcional de desvio. As duas operações preservam atributos, extremos e partes; contagens `verts_in`/`verts_out` documentam o efeito. Usam saídas **2D**. Para obter novamente cotas, amostre um MDT apropriado. Suavizar linhas separadamente não garante paralelismo, cobertura ou comportamento cinemático do conjunto.

Os arquivos originais são preservados. A geração de MDT, o preparo hidrológico, as nuvens e os tratamentos de raster usam estágios temporários e publicam saídas completas depois do processamento. Cancelamento e erro não substituem o destino anterior por um raster parcial. Referências VRT também protegem os arquivos de terreno subjacentes.

## Exemplos de uso livre

- Já tem trajetórias do pulverizador e linhas da plantadeira? Abra diretamente **Corredores dos rodados** e **Desligamento no rastro**.
- Já tem os corredores de pneus em outro projeto? Execute apenas **Desligamento no rastro**.
- Precisa de um mapa de declividade? Use apenas **Declividade superficial**, sem criar talhões ou cadastrar máquinas.
- Quer comparar sentidos sem possuir MDT? A comparação geométrica funciona com a área e o espaçamento; os indicadores de terreno dependem da entrada opcional.
- Quer estudar água? Abra uma das ferramentas de água diretamente. O limite do talhão não é requisito para uma bacia que o ultrapassa.

As ferramentas requerem dados, não a conclusão de outras ferramentas. Não existe banco de projetos obrigatório nem cadastro de máquina obrigatório; as dimensões necessárias são entradas de cada operação.

## Dados de demonstração

Arraste os arquivos de `examples/` para o QGIS. São dados sintéticos em **SIRGAS 2000 / UTM 23S (EPSG:31983)**, com distâncias e cotas em metros. A área possui 200 × 120 m e uma ilha de 20 × 20 m. O arquivo `mdt_plano.asc` tem gradientes conhecidos de 1% leste e 2% norte; é um exemplo didático, não um levantamento.

Teste rápido dos rastros: abra `pulverizador.geojson` e `linhas_semeadura.geojson`; gere corredores com bitola de 3 m, pneu de 0,6 m e tolerância de 0,1 m por lado. Aplique-os às linhas individuais de semeadura. Nenhuma outra ferramenta precisa ser executada.

Para recriar os exemplos: `python scripts/create_demo.py`.

O arquivo `apoio_topografico.csv` contém 77 pontos sintéticos com colunas X/Y/Z separadas por ponto e vírgula. Importe com SRC EPSG:31983. `linhas_quebra.geojson` fornece uma linha 3D no mesmo plano para experimentar TIN; ambas as entradas podem ser utilizadas diretamente, sem precisar executar outras ferramentas.

## Dependências

O núcleo utiliza o próprio QGIS e o Processing/GDAL da distribuição. **GRASS é opcional** e necessário somente para as ferramentas que o indicam. Verifique a instalação e a ativação do provedor GRASS na sua distribuição do QGIS. A ausência dele não impede carregar o plugin ou usar as outras ferramentas.

PDAL é opcional para extrair solo LAS/LAZ e gerar seu MDT; GRASS é opcional para hidrologia e condicionamento. As demais funções usam QGIS/GDAL/NumPy da própria distribuição. Fields2Cover, SAGA e Whitebox não são dependências desta versão. Nenhum pacote é instalado automaticamente durante o uso. O runtime temporário de desenvolvimento não integra o ZIP.

## Interpretação dos resultados

- Distâncias geométricas exigem CRS projetado em metros. Unidades e referência vertical do terreno devem ser coerentes; resolução de pixel não equivale à precisão do levantamento.
- A análise considera o modelo fornecido: vegetação em um MDS pode distorcer uma avaliação que requer MDT do solo.
- Cabeceiras por afastamento e raio mínimo são verificações geométricas. Trator articulado, implemento rebocado, deslocamento lateral e trajetória de cada eixo exigem validação específica em curvas.
- Linhas AB representam centros de passadas. Para desligamento no rastro é necessário informar as trajetórias de cada linha de semeadura; uma linha central da plantadeira não descreve todas as linhas individuais.
- Manter a mesma referência e fase inicial evita deslocar o padrão ao dividir talhões. O azimute é medido do norte no sentido horário.
- A acumulação de fluxo caracteriza contribuição topográfica. A vazão de um evento requer chuva, solo e parâmetros adicionais.
- O volume superficial é capacidade geométrica para uma cota e uma região conectada. Água disponível no solo e retenção efetiva de uma chuva são grandezas diferentes.
- Preservar o terreno original. Preenchimento indiscriminado de depressões pode remover feições reais de armazenamento.
- Comparação de sentidos fornece indicadores; limites admissíveis de declividade, erosão e operação devem ser definidos para as condições locais.
- Para reproduzir um sentido comparado em **Linhas retas AB**, utilize os campos `azimuth_deg` e `phase_m` da tabela como azimute e fase, com o mesmo espaçamento e SRC.

## Máquinas e exportação

Esta entrega gera dados e geometrias de planejamento. **O mapa de exclusão não constitui um comando de desligamento homologado para todos os monitores.** Granularidade de controle (linha/seção), atrasos de acionamento, velocidade, firmware e ativações precisam ser verificados no equipamento alvo.

O AgroPlan incorpora os serializadores GPL do [LK-Technik Path Planner 2.3.0](https://github.com/lktechnikmold/lk_technik_path_planner), sem exigir sua instalação. Quatro ferramentas independentes estão na categoria **Intercâmbio**:

| Ferramenta | Estrutura no ZIP | Dados |
|---|---|---|
| Exportar ISOXML v3/v4 | `TASKDATA/TASKDATA.XML`, escolha v3.3 ou v4.3 | Limites, linhas de orientação e obstáculos |
| Exportar John Deere Gen4 | `Gen4/MasterData.xml` e `Gen4/SpatialFiles/` | Limites, linhas AB/curvas e obstáculos |
| Exportar AgGPS | `AgGPS/Data/Cliente/Fazenda/Talhão/`, Shapefiles | Limites, passadas e obstáculos |
| Exportar CNH CN1 | Pasta `<ID>.cn1`, arquivos de cadastro, `.bnd`, `.ags`, `.wob` | Case IH/Steyr AFS Pro 700 e New Holland IntelliView 4, conforme formato do terminal |

Informe cliente, fazenda e talhão. Acrescente uma ou mais camadas existentes: limites, linhas, obstáculos de área ou pontos. Nenhuma outra ferramenta precisa ser executada. **Todas as entradas da chamada são associadas ao mesmo talhão**, sem recorte ou associação espacial automática; para vários talhões, use o lote do Processing. Campos de nome são opcionais. A seleção Processing é respeitada e SRCs diferentes são reprojetados para WGS84. O projeto aberto e as camadas de origem são preservados.

O ZIP contém a estrutura nativa e um `agroplan-manifest.json`. Extraia preservando as pastas para transferir ao dispositivo segundo as instruções do monitor; o terminal pode exigir copiar somente a pasta nativa. A publicação é atômica: erro ou cancelamento não substitui o ZIP anterior. O limite de processamento é um milhão de vértices; use a simplificação de linhas ou separe os dados quando necessário.

CN1 aceita apenas um limite externo conectado por talhão: partes separadas geram erro em vez de perder dados. Ilhas do limite viram obstáculos; obstáculos de área com ilhas precisam ser decompostos antes de exportar CN1. Nomes CN1 são adaptados a até 18 bytes ASCII, com aviso e registro no manifesto. ISOXML aceita nomes de até 32 caracteres; valores maiores são recusados sem truncamento silencioso. Os outros formatos preservam anéis internos. Linhas/pontos multipartes são separados em elementos individuais. As saídas são 2D; curvas Gen4 recebem o mínimo de cinco vértices exigido pelo serializador. A suavização e simplificação continuam sendo ferramentas independentes.

**Escolha pelo formato suportado pelo modelo e firmware, não apenas pela marca.** ISOXML pode atender terminais HORSCH que o aceitam; formato proprietário Stara não foi implementado. Os exportadores incorporados transportam orientação/limites/obstáculos, sem converter segmentos de exclusão em comandos de desligamento individual. A exportação vetorial neutra continua disponível para os demais fluxos. Não houve teste físico em monitores.

Créditos, licença GPL, commit de origem e adaptações: [THIRD_PARTY.md](THIRD_PARTY.md) e [NOTICE dos exportadores](agroplan/vendor/lk_export/NOTICE.md). O botão de origem no painel abre a página do projeto original.

O diálogo **Exportar camada** permite registrar destino **HORSCH, John Deere, Case IH ou Stara**, modelo/firmware do monitor e o campo identificador da linha individual em um manifesto JSON opcional. O manifesto acompanha o arquivo vetorial e registra o que ainda precisa ser validado; a escolha da marca não realiza uma conversão para seu formato nativo. Modelos exatos de monitor e firmware ainda não foram informados.

Escolha arquivos de saída diferentes dos arquivos de entrada e entre si. Para as quatro saídas de área/cabeceira/limites, use arquivos separados; depois poderá agrupá-los em um GeoPackage pelo QGIS. O plugin recusa colisões antes de escrever. Em Shapefile, o campo físico de identificação da linha deve ter até dez caracteres sem prefixos ambíguos; GeoPackage e GeoJSON preservam nomes maiores.

## Desenvolvimento e testes

Sem QGIS, execute `python -m unittest discover -s tests -v`. Os testes numéricos e de pacote rodam com a biblioteca padrão; os testes que precisam de QGIS são explicitamente marcados como não executados quando indisponível.

Com o Python e o ambiente da sua distribuição QGIS, execute `python scripts/run_qgis_tests.py`. Esse comando falha se o runtime QGIS não estiver disponível, em vez de apresentar skips como teste de integração aprovado.

Para exigir os backends reais de hidrologia e nuvem, acrescente `--require-grass --require-pdal`.

Para gerar o pacote: `python scripts/build_plugin.py`. Use `--source` para gerar também o ZIP de código-fonte, documentação, testes e exemplos, sem o runtime temporário.

Licença: GPL-3.0-or-later. Consulte `LICENSE`.
