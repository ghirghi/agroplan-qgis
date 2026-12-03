# Runtime de testes no Windows

O ambiente local usa QGIS 3.44.16 LTR, Python 3.12.16 e GRASS GIS 8.5.0. Os 122 arquivos do OSGeo4W foram verificados contra o índice de pacotes e extraídos em `.runtime/osgeo4w`. O arquivo `qt.conf` foi copiado do destino indicado pelo pacote Qt depois que o ambiente bloqueou a criação do hard link. A execução usa o inicializador Python do pacote, com as configurações da sessão dentro de `.runtime`. [Índice oficial do OSGeo4W](https://download.osgeo.org/osgeo4w/v2/x86_64/setup.ini)

## Executar a suíte com QGIS e GRASS

Em PowerShell, abra a pasta `qgis_agroplan` e execute o comando abaixo com o runtime já extraído.

```powershell
$runtime = (Resolve-Path -LiteralPath '.runtime/osgeo4w').ProviderPath
$env:QT_QPA_PLATFORM = 'offscreen'
$env:QGIS_CUSTOM_CONFIG_PATH = Join-Path (Get-Location) '.runtime/qgis-profile'
$env:GISBASE = Join-Path $runtime 'apps/grass/grass85'
$env:GRASS_CONFIG_DIR = Join-Path (Get-Location) '.runtime/grass-profile'
New-Item -ItemType Directory -Force -Path $env:QGIS_CUSTOM_CONFIG_PATH,$env:GRASS_CONFIG_DIR | Out-Null
& (Join-Path $runtime 'bin/python-qgis-ltr.bat') -X faulthandler 'scripts/run_qgis_tests.py'
```

Para a suíte completa 0.2.0, acrescente `--require-grass --require-pdal`. O registro final está em `../VALIDATION.md` e a saída local em `.runtime/release02.log`.

## Hidrologia

Três testes passaram com o runtime acima, incluindo a execução de `r.lake` e `r.watershed`. O registro confirmou os dois algoritmos antes de rodar os testes. A saída está em `.runtime/hydrology-run.log`.

## Geometria e tráfego controlado

Dezesseis testes passaram com QGIS 3.44.16, com saída de processo 0. A saída está em `.runtime/geometry-tramlines-run.log`.
