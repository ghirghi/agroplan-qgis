"""Publish completed single-file outputs; cancellation never replaces prior data."""
import functools
import os
from pathlib import Path
import shutil
import tempfile
from qgis.core import QgsProcessingException
from .safety import validate_output_paths
from .terrain import check_canceled


def transactional_outputs(*names, inputs=(), extensions=('.tif', '.tiff')):
    def decorate(function):
        @functools.wraps(function)
        def run(algorithm, parameters, context, feedback):
            check_canceled(feedback)
            validate_output_paths(algorithm, parameters, context, inputs=inputs, outputs=names)
            staged, originals, backups, published = {}, {}, {}, []
            temporary_files = []

            def temporary(final, suffix):
                handle, path = tempfile.mkstemp(prefix='.agroplan_', suffix=suffix, dir=str(final.parent))
                os.close(handle)
                temporary_files.append(Path(path))
                return path

            try:
                changed = dict(parameters)
                for name in names:
                    value = algorithm.parameterAsOutputLayer(parameters, name, context)
                    if not value:
                        continue
                    final = Path(value).resolve()
                    if final.suffix.lower() not in extensions:
                        raise QgsProcessingException('Escolha uma saída em ' + ', '.join(extensions) + '.')
                    if final.suffix.lower() in ('.tif', '.tiff') and any(
                            Path(str(final) + suffix).exists() for suffix in ('.ovr', '.aux.xml', '.msk')):
                        raise QgsProcessingException('O destino possui arquivos auxiliares. Escolha outro nome de saída.')
                    final.parent.mkdir(parents=True, exist_ok=True)
                    suffix = '.copc.laz' if final.name.lower().endswith('.copc.laz') else final.suffix
                    staged[name], originals[name] = temporary(final, suffix), final
                    changed[name] = staged[name]
                result = function(algorithm, changed, context, feedback)
                check_canceled(feedback)
                for name, stage in staged.items():
                    if not Path(stage).is_file() or Path(stage).stat().st_size == 0:
                        raise QgsProcessingException('A ferramenta não produziu uma saída completa: ' + name)
                for name, final in originals.items():
                    if final.exists():
                        backups[name] = temporary(final, '.backup')
                        shutil.copyfile(final, backups[name])
                check_canceled(feedback)
                try:
                    for name, final in originals.items():
                        os.replace(staged[name], final)
                        published.append(name)
                except OSError:
                    for name in reversed(published):
                        if name in backups:
                            os.replace(backups[name], originals[name])
                        else:
                            originals[name].unlink(missing_ok=True)
                    raise
                return {key: str(originals[key]) if key in originals else value for key, value in result.items()}
            except OSError as error:
                raise QgsProcessingException('Falha ao publicar a saída concluída: ' + str(error)) from error
            finally:
                for path in temporary_files:
                    try:
                        path.unlink(missing_ok=True)
                    except OSError:
                        feedback.pushWarning('Temporário ainda em uso: ' + str(path))
        return run
    return decorate
