"""Build an installable ZIP. No QGIS or third-party Python package required."""
import argparse
import configparser
from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def build_plugin(destination=None):
    plugin = ROOT / 'agroplan'
    metadata = configparser.ConfigParser()
    metadata.read(plugin / 'metadata.txt', encoding='utf-8')
    version = metadata['general']['version']
    target = Path(destination) if destination else ROOT / 'dist'
    target.mkdir(parents=True, exist_ok=True)
    archive = target / ('agroplan-' + version + '.zip')
    with zipfile.ZipFile(archive, 'w', compression=zipfile.ZIP_DEFLATED) as package:
        for file in sorted(plugin.rglob('*')):
            if (file.is_file() and '__pycache__' not in file.parts
                    and file.suffix not in ('.pyc', '.pyo') and not file.name.startswith('.')):
                package.write(file, Path('agroplan') / file.relative_to(plugin))
    return archive


def build_source(destination=None):
    metadata = configparser.ConfigParser()
    metadata.read(ROOT / 'agroplan' / 'metadata.txt', encoding='utf-8')
    version = metadata['general']['version']
    target = Path(destination) if destination else ROOT / 'dist'
    target.mkdir(parents=True, exist_ok=True)
    archive = target / ('agroplan-source-' + version + '.zip')
    files = []
    for directory in ('agroplan', 'tests', 'scripts', 'examples', 'docs'):
        files.extend((ROOT / directory).rglob('*'))
    files.extend(ROOT / name for name in ('README.md', 'CHANGELOG.md', 'LICENSE', 'pyproject.toml',
                                          'VALIDATION.md', 'PROGRESS.md', 'PROGRESS-TOPOGRAPHY.md',
                                          'THIRD_PARTY.md', '.gitignore', '.gitattributes'))
    with zipfile.ZipFile(archive, 'w', compression=zipfile.ZIP_DEFLATED) as package:
        for file in sorted(set(files)):
            if (file.is_file() and '__pycache__' not in file.parts
                    and file.suffix not in ('.pyc', '.pyo') and file.name != 'review-package.txt'):
                package.write(file, Path('qgis_agroplan') / file.relative_to(ROOT))
    return archive


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Gerar ZIP instalável do AgroPlan')
    parser.add_argument('--output', type=Path)
    parser.add_argument('--source', action='store_true', help='Gerar também arquivo com fontes e exemplos')
    args = parser.parse_args()
    print(build_plugin(args.output))
    if args.source:
        print(build_source(args.output))
