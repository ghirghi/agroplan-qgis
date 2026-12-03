"""Describe a neutral interchange package without claiming terminal certification."""

MANUFACTURERS = ('Neutro', 'HORSCH', 'John Deere', 'Case IH', 'Stara')


def export_manifest(manufacturer='Neutro', monitor_model='', firmware='', source_row_field='',
                    feature_count=0):
    if manufacturer not in MANUFACTURERS:
        raise ValueError('Selecione um fabricante de destino conhecido ou intercâmbio neutro.')
    if not isinstance(feature_count, int) or feature_count < 0:
        raise ValueError('A quantidade de feições deve ser um inteiro não negativo.')
    information = {'monitor_model': monitor_model.strip(), 'firmware': firmware.strip(),
                   'source_row_field': (source_row_field or '').strip()}
    return {
        'schema': 'agroplan.neutral-interchange/1',
        'manufacturer': manufacturer,
        **information,
        'control_granularity': 'individual_row',
        'feature_count': feature_count,
        'status': 'requires_terminal_validation',
        'native_machine_command': False,
        'missing_information': [key for key, value in information.items() if not value],
        'description': ('Geometrias de planejamento. Identifique o tipo de camada: limites, '
                        'orientação ou segmentos de exclusão. Um segmento de exclusão representa '
                        'o trecho onde a linha identificada deve deixar de semear.'),
        'validation_required': [
            'Formato de importação e semântica de desligamento aceitos pelo monitor e firmware.',
            'Ativação e disponibilidade de controle individual no implemento.',
            'Correspondência do identificador de linha com a numeração física da plantadeira.',
            'Unidades, referência GNSS, deslocamentos, velocidade e atrasos de acionamento.',
            'Simulação e teste operacional do arquivo convertido no conjunto de destino.',
        ],
    }
