import unittest

from agroplan.core.compatibility import export_manifest


class CompatibilityTests(unittest.TestCase):
    def test_individual_line_targets_remain_explicitly_unvalidated(self):
        for manufacturer in ('HORSCH', 'John Deere', 'Case IH', 'Stara'):
            with self.subTest(manufacturer=manufacturer):
                report = export_manifest(manufacturer, 'Monitor do cliente', '1.2', 'row_id', 4)
                self.assertEqual(report['manufacturer'], manufacturer)
                self.assertEqual(report['control_granularity'], 'individual_row')
                self.assertEqual(report['status'], 'requires_terminal_validation')
                self.assertFalse(report['native_machine_command'])
                self.assertEqual(report['source_row_field'], 'row_id')
                self.assertEqual(report['feature_count'], 4)

    def test_missing_model_is_reported_without_blocking_neutral_export(self):
        report = export_manifest('HORSCH', feature_count=1)
        self.assertEqual(report['monitor_model'], '')
        self.assertIn('monitor_model', report['missing_information'])
        self.assertIn('firmware', report['missing_information'])
        self.assertIn('source_row_field', report['missing_information'])

    def test_unknown_destination_is_rejected(self):
        with self.assertRaises(ValueError):
            export_manifest('Fabricante desconhecido')
