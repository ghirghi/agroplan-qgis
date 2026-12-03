# AgroPlan 0.2 — preparação topográfica e tratamento de linhas

## Autorização e resultado
O usuário aprovou incorporar as funções listadas na conversa e acrescentou suavização de linhas de máquinas com espaçamento configurável de novos vértices e simplificação de linhas. Manter todas as ferramentas independentes, aceitando entradas externas e máscaras poligonais opcionais.

## Decisões de implementação
Reutilizar PyQGIS/QGIS, GDAL/NumPy presentes no runtime e GRASS/PDAL opcionais. Não instalar dependências durante uso. Preservar arquivos e camadas originais; todas as operações produzem novas saídas. Confirmar no registro os parâmetros dos algoritmos externos. SRC projetado em metros em operações métricas; altitudes em metros; campo Z ou geometria 3D com seleção explícita. NoData e cancelamento não podem gerar resultados aparentemente completos. Limitar contagens de pontos, células, vizinhos e vértices.

## Novas capacidades
1. Importar CSV/TXT/XYZ: colunas X/Y/Z, separador, decimal e SRC explícitos.
2. Validar pontos: coordenadas/cotas ausentes, não finitas e duplicatas, com saídas de pontos e ocorrências.
3. Reduzir pontos por grade, distância, percentual ou quantidade, com seleção determinística e preservação de pontos críticos identificados.
4. Sinalizar discrepantes por vizinhança, sem apagar automaticamente; mapear densidade e lacunas de cobertura.
5. Gerar MDT TIN ou IDW de pontos/curvas, campo Z ou Z geométrico, linhas de quebra opcionais, resolução e extensão/máscara opcionais. Pontos externos continuam disponíveis à interpolação.
6. Extrair pontos de solo classificados de LAS/LAZ; gerar MDT desses pontos via PDAL opcional. Não alegar nova classificação de solo.
7. Reduzir resolução por reamostragem; suavizar superfície; recortar; unir; alinhar grades; preencher falhas com limites explícitos; aplicar deslocamento vertical; comparar MDTs/corte/aterro; criar pirâmides numa cópia.
8. Extrair cotas em pontos ou grade; perfis de linhas continuam na ferramenta existente. Verificar precisão com controles independentes, viés/MAE/RMSE e pontos sem cobertura.
9. Preparar cópia do terreno para hidrologia, identificando depressões e documentando alterações.
10. Suavizar linhas 2D: intensidade configurável, amostragem ao longo do comprimento a cada X metros, limite máximo de vértices, extremos preservados e verificações de autointerseção/raio/desvio quando solicitadas. O último intervalo pode ser menor. Não prometer preservação automática do paralelismo ou de todas as restrições do conjunto agrícola.
11. Simplificar linhas por tolerância métrica, preservar atributos e extremos e informar contagens antes/depois. Sem aumento artificial de vértices.

## Verificação
Reusar o runtime real QGIS 3.44.16/GRASS 8.5.0, somando testes de planos conhecidos, pontos com falhas/duplicatas, seleção e CRS, máscara com ilha, preservação das origens, NoData, limites de custo/cancelamento e linhas curvas com extremos conhecidos. Testar novos algoritmos reais antes de registrar no provider e atualizar catálogo, exemplos, documentação e ZIP 0.2.0. O uso sem GRASS/PDAL continua possível para todas as ferramentas que não precisam deles.
