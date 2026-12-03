# Histórico

## 0.3.0 — 2026-12-02

- Incorporados os exportadores GPL do LK-Technik Path Planner 2.3.0 (commit fixado e licença/créditos incluídos).
- Quatro ferramentas independentes: ISOXML v3.3/v4.3, John Deere Gen4, AgGPS e CNH CN1. Catálogo total: 39 ferramentas.
- Camadas externas e seleção aceitas, reprojeção WGS84, nomes de cliente/fazenda/talhão e campos de nomes opcionais; projeto privado sem modificar o projeto aberto.
- Pacote ZIP transacional com manifesto. CN1 rejeita limites desconectados, registra truncamentos de nomes e conversão de ilhas em obstáculos.
- Sem instalar outro complemento e sem novas dependências; comandos de desligamento individual e formato proprietário Stara não são afirmados.

## 0.2.0 — 2026-12-02

- Acrescentadas 22 ferramentas, totalizando 35, todas independentes.
- Importação/validação/redução de pontos, discrepâncias e densidade.
- Geração de MDT TIN/IDW com máscara opcional e linhas de quebra; solo classificado LAS/LAZ via PDAL.
- Reamostragem, suavização, recorte, mosaico, alinhamento, preenchimento, deslocamento, comparação e pirâmides de MDT.
- Amostragem de cotas, precisão com controles independentes e cópia para hidrologia.
- Suavização de linhas com intervalo/limite de vértices e simplificação métrica.
- Publicação protegida de rasters, dependências VRT, NoData de camada e resolução exata; origens preservadas.

## 0.1.0 — 2026-12-02

- Primeira versão do plugin AgroPlan com painel pesquisável e provider Processing.
- Ferramentas independentes, sem sequência de trabalho obrigatória e com aceitação de camadas externas.
- Geometria agrícola, rastros sem plantio, terreno, comparação de sentidos, água e exportação vetorial neutra.
- Dados de demonstração, testes automatizados e empacotamento em ZIP.
