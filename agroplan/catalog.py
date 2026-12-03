"""Tool discovery without session state, layer ownership or prerequisites."""
from dataclasses import dataclass
import unicodedata


@dataclass(frozen=True)
class ToolSpec:
    id: str
    title: str
    category: str
    description: str
    inputs: tuple
    optional_provider: str = ''


TOOLS = (
    ToolSpec('import_xyz', 'Importar pontos CSV/TXT/XYZ', 'Pontos topográficos',
             'Escolher colunas X, Y, Z, separador, decimal e SRC de um levantamento.', ('Arquivo tabular XYZ',)),
    ToolSpec('validate_points', 'Validar coordenadas, cotas e duplicatas', 'Pontos topográficos',
             'Preservar pontos e registrar ocorrências de qualidade em tabela.', ('Pontos topográficos',)),
    ToolSpec('reduce_points', 'Reduzir quantidade de pontos', 'Pontos topográficos',
             'Reduzir por grade, distância, percentual ou quantidade, preservando pontos críticos marcados.',
             ('Pontos topográficos',)),
    ToolSpec('point_outliers', 'Sinalizar cotas discrepantes', 'Pontos topográficos',
             'Avaliar resíduos locais e mediana sem excluir automaticamente pontos.', ('Pontos com altitude',)),
    ToolSpec('point_density', 'Densidade de pontos e lacunas de cobertura', 'Pontos topográficos',
             'Contar pontos por célula, incluindo áreas vazias em extensão ou máscara opcional.', ('Pontos topográficos',)),
    ToolSpec('generate_dtm', 'Gerar MDT de pontos ou curvas', 'Preparação de MDT',
             'Interpolar TIN/IDW com resolução, linhas de quebra, extensão e polígono opcionais.', ('Pontos ou curvas com altitude',)),
    ToolSpec('extract_ground_points', 'Extrair solo classificado de LAS/LAZ', 'Nuvens de pontos',
             'Filtrar a classificação existente de solo e gerar outra nuvem.', ('Nuvem LAS/LAZ classificada',), 'PDAL'),
    ToolSpec('dtm_from_cloud', 'Gerar MDT de LAS/LAZ classificado', 'Nuvens de pontos',
             'Interpolar TIN dos pontos de solo, com polígono opcional.', ('Nuvem LAS/LAZ classificada',), 'PDAL'),
    ToolSpec('resample_dtm', 'Simplificar MDT por resolução', 'Preparação de MDT',
             'Reduzir quantidade de células escolhendo tamanho e método de reamostragem.', ('MDT existente',)),
    ToolSpec('smooth_dtm', 'Suavizar superfície do MDT', 'Preparação de MDT',
             'Aplicar média ou mediana em vizinhança limitada, preservando NoData.', ('MDT existente',)),
    ToolSpec('clip_dtm', 'Recortar MDT por polígono ou extensão', 'Preparação de MDT',
             'Recortar uma cópia com máscara opcional e respeito a ilhas.', ('MDT existente',)),
    ToolSpec('mosaic_dtm', 'Unir MDTs em mosaico', 'Preparação de MDT',
             'Combinar grades compatíveis, com prioridade à última cota válida.', ('Lista de MDTs',)),
    ToolSpec('align_dtm', 'Alinhar MDT à grade de referência', 'Preparação de MDT',
             'Reprojetar e igualar origem, resolução e extensão à referência.', ('MDT existente', 'Raster de referência')),
    ToolSpec('fill_dtm_gaps', 'Preencher pequenas falhas do MDT', 'Preparação de MDT',
             'Estimar cotas em falhas internas com limite de área e distância.', ('MDT com falhas',)),
    ToolSpec('shift_elevation', 'Aplicar deslocamento vertical às cotas', 'Preparação de MDT',
             'Somar um valor constante em metros sem alterar o raster original.', ('MDT existente', 'Deslocamento em metros')),
    ToolSpec('compare_dtm', 'Comparar MDTs, corte e aterro', 'Preparação de MDT',
             'Gerar diferenças e volumes nas células válidas de grades coincidentes.', ('MDT anterior', 'MDT posterior')),
    ToolSpec('build_overviews', 'Criar pirâmides em cópia do MDT', 'Preparação de MDT',
             'Acelerar visualização preservando a grade base e o arquivo original.', ('MDT existente',)),
    ToolSpec('sample_elevations', 'Extrair cotas em pontos ou grade', 'Preparação de MDT',
             'Amostrar pontos externos ou criar grade com máscara opcional.', ('MDT existente', 'Pontos (opcional)')),
    ToolSpec('terrain_accuracy', 'Verificar precisão do MDT', 'Preparação de MDT',
             'Comparar controles independentes e calcular viés, MAE, RMSE e erros.', ('MDT existente', 'Pontos de controle')),
    ToolSpec('prepare_hydrology', 'Preparar cópia do terreno para hidrologia', 'Água',
             'Condicionar uma cópia e identificar depressões alteradas para revisão.', ('MDT existente',), 'GRASS'),
    ToolSpec('smooth_machine_lines', 'Suavizar linhas de máquinas', 'Tratamento de linhas',
             'Suavizar e amostrar a cada X metros, limitando vértices e preservando extremos.', ('Linhas existentes',)),
    ToolSpec('simplify_machine_lines', 'Simplificar linhas de máquinas', 'Tratamento de linhas',
             'Reduzir vértices por tolerância métrica, preservando atributos e extremos.', ('Linhas existentes',)),
    ToolSpec('operational_area', 'Área operacional, limites e cabeceira', 'Limites e linhas',
             'Aplicar afastamentos, excluir obstáculos e separar cabeceira e interior.',
             ('Limite do talhão', 'Obstáculos (opcional)')),
    ToolSpec('straight_lines', 'Linhas retas AB', 'Limites e linhas',
             'Gerar passadas por azimute e espaçamento, com origem comum entre talhões.',
             ('Área de trabalho',)),
    ToolSpec('curved_lines', 'Paralelas de uma curva de referência', 'Limites e linhas',
             'Copiar uma referência curva, recortar e verificar raio mínimo.',
             ('Curva de referência', 'Área de trabalho')),
    ToolSpec('tramline_corridors', 'Corredores dos rodados do pulverizador', 'Rastros sem plantio',
             'Projetar as duas faixas dos pneus a partir da bitola, largura e tolerância.',
             ('Trajetórias do pulverizador',)),
    ToolSpec('planting_exclusions', 'Desligamento no rastro — segmentos de plantio', 'Rastros sem plantio',
             'Localizar trechos de linhas de semeadura dentro dos corredores dos pneus.',
             ('Linhas de semeadura', 'Corredores dos rodados')),
    ToolSpec('contours', 'Altimetria e curvas de nível', 'Terreno',
             'Extrair curvas de nível do modelo de elevação.', ('Modelo de terreno',)),
    ToolSpec('slope_aspect', 'Declividade superficial e orientação da vertente', 'Terreno',
             'Calcular declividade em graus ou porcentagem e aspecto.', ('Modelo de terreno',)),
    ToolSpec('line_profile', 'Perfil e declividade longitudinal', 'Terreno',
             'Amostrar cotas e declividade ao longo de linhas existentes.',
             ('Linhas', 'Modelo de terreno')),
    ToolSpec('planting_orientation', 'Comparar sentidos do plantio', 'Planejamento',
             'Comparar direções retas por quantidade, comprimento e declividade das passadas.',
             ('Área de trabalho', 'Modelo de terreno (opcional)')),
    ToolSpec('watershed', 'Direção e acúmulo do escoamento', 'Água',
             'Calcular contribuição topográfica, direção, drenagem e bacias via GRASS.',
             ('Terreno da área contribuinte',), 'GRASS'),
    ToolSpec('surface_storage', 'Armazenamento superficial potencial', 'Água',
             'Estimar profundidade e volume geométrico conectado a uma cota de água.',
             ('Modelo de terreno', 'Ponto de enchimento', 'Cota de água'), 'GRASS'),
    ToolSpec('soil_water', 'Água disponível e retenção no solo', 'Água',
             'Calcular água disponível usando capacidade de campo, ponto de murcha e raízes.',
             ('Capacidade de campo', 'Ponto de murcha', 'Profundidade radicular')),
    ToolSpec('export_layer', 'Exportar camada de planejamento', 'Intercâmbio',
             'Salvar uma camada vetorial em GeoPackage, GeoJSON ou Shapefile.',
             ('Qualquer camada vetorial',)),
    ToolSpec('export_isoxml', 'Exportar ISOXML v3/v4 para monitor', 'Intercâmbio',
             'Gerar TASKDATA com limites, orientação e obstáculos; ISOXML v3.3 ou v4.3.',
             ('Camadas externas opcionais de limites, linhas e obstáculos',)),
    ToolSpec('export_gen4', 'Exportar John Deere Gen4', 'Intercâmbio',
             'Gerar MasterData.xml e SpatialFiles com orientação e limites.',
             ('Camadas externas opcionais de limites, linhas e obstáculos',)),
    ToolSpec('export_aggps', 'Exportar AgGPS — Trimble / Case / New Holland', 'Intercâmbio',
             'Gerar AgGPS/Data com boundary, swaths e obstáculos em Shapefile.',
             ('Camadas externas opcionais de limites, linhas e obstáculos',)),
    ToolSpec('export_cn1', 'Exportar CNH CN1 — Case IH / New Holland', 'Intercâmbio',
             'Gerar CN1 com limites, orientação e obstáculos, sem descartar partes silenciosamente.',
             ('Camadas externas opcionais de limites, linhas e obstáculos',)),
)


def _fold(value):
    return ''.join(char for char in unicodedata.normalize('NFKD', value.casefold())
                   if not unicodedata.combining(char))


def filter_tools(query='', category=None):
    words = _fold(query).split()
    return tuple(tool for tool in TOOLS
                 if (category is None or category == tool.category)
                 and all(word in _fold(' '.join((tool.title, tool.category,
                                                tool.description, *tool.inputs)))
                         for word in words))
