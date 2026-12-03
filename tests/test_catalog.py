import unittest

from agroplan.catalog import TOOLS, filter_tools


class CatalogTests(unittest.TestCase):
    def test_user_can_start_directly_with_planting_exclusions(self):
        tools = {tool.id: tool for tool in filter_tools()}
        self.assertIn('planting_exclusions', tools)
        self.assertIn('watershed', tools)
        self.assertIn('export_layer', tools)
        self.assertEqual(tools['planting_exclusions'].inputs,
                         ('Linhas de semeadura', 'Corredores dos rodados'))

    def test_search_matches_accented_labels_without_accents(self):
        result = {tool.id for tool in filter_tools('declividade')}
        self.assertIn('slope_aspect', result)
        self.assertIn('line_profile', result)
        self.assertEqual({tool.id for tool in filter_tools('retencao no solo')},
                         {'soil_water'})

    def test_filter_category_does_not_require_a_previous_tool(self):
        result = filter_tools(category='Rastros sem plantio')
        self.assertEqual({tool.id for tool in result},
                         {'tramline_corridors', 'planting_exclusions'})

    def test_ids_are_unique_and_search_does_not_mutate_catalog(self):
        self.assertEqual(len(TOOLS), len({tool.id for tool in TOOLS}))
        filter_tools('nenhum resultado')
        self.assertEqual(len(filter_tools()), len(TOOLS))


if __name__ == '__main__':
    unittest.main()
