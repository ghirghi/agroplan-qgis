# Exportadores de máquinas incorporados ao AgroPlan

## Intenção e autorização
O usuário solicitou extrair os exportadores de outros plugins, incorporá-los ao AgroPlan e publicar a alteração no GitHub. Mantém-se a escolha livre de ferramentas, sem sequência ou catálogo obrigatório. A implementação é uma extensão do provider Processing existente.

## Fontes e estratégia
O LK-Technik Path Planner 2.3.0, commit b1439f759c2524127083f7c6584f00c4fba1584d, oferece ISOXML v3/v4, Gen4, AgGPS e CN1 sob GPL-3.0-or-later, compatível com o AgroPlan. Também foi examinado sirpetr/qgis-convertshpgen4-plugin; seu exportador Gen4 duplicaria a função e acrescentaria dependência Fiona. A escolha técnica é extrair do LK apenas serializadores e auxiliares necessários, com licença, créditos e registro das adaptações. Um link para outro complemento não atende ao pedido; copiar sua interface e seu catálogo obrigatório contrariaria o fluxo livre.

## Interface
Quatro algoritmos independentes: export_isoxml (v3.3/v4.3), export_gen4, export_aggps, export_cn1. Cada chamada exporta um talhão nomeado pelo usuário, com cliente/fazenda e camadas opcionais de limites, linhas, obstáculos de área e pontos. Pelo menos uma feição é necessária. Para vários talhões, usar o lote nativo do Processing. Os nomes podem vir de campos opcionais. A associação de todas as entradas ao talhão informado é explícita, sem recorte espacial silencioso.

## Integração
Copiar as entradas para camadas WGS84 de um QgsProject privado; o projeto aberto e os dados originais permanecem intactos. O adaptador fornece o catálogo mínimo em memória, sem registrar etapas ou exigir camadas de outros algoritmos. Exportar para um diretório temporário, verificar integridade e empacotar em ZIP com estrutura original e manifesto AgroPlan. Publicar o ZIP por substituição atômica somente depois de concluir o processamento. Evitar colisões com entradas e limitar quantidade de vértices. Os exportadores incorporados não dependem de outro plugin instalado.

## Validação e limites
Rejeitar CRS ausente, geometrias inválidas/vazias, coordenadas não finitas, nomes de caminho perigosos e CN1 com limites separados que seriam descartados pelo upstream. Registrar nomes truncados e ilhas convertidas em obstáculos no CN1. Preservar anéis internos nos outros formatos. Testar leitura estrutural dos arquivos, coordenadas, referências e contagens, cancelamento, seleção e preservação do projeto. O resultado é intercâmbio de limites/orientação/obstáculos; não converter exclusões de plantio em comandos por linha sem especificação do terminal. Não anunciar formato proprietário Stara ou homologação HORSCH sem suporte comprovado.
