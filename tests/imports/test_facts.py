import warnings
from unittest import TestCase

from passledger.imports.facts import facts_of


class FactsTest(TestCase):
    def test_a_file_python_warns_about_shows_no_warning(self):
        with warnings.catch_warnings(record=True) as shown:
            warnings.simplefilter("always")
            self.assertIsNotNone(facts_of(b'import os\nTEXT = "\\d"\n'))
        self.assertEqual(shown, [])

    def test_a_file_whose_warning_is_an_error_counts_as_unparsed(self):
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            self.assertIsNone(facts_of(b'import sys\nTEXT = "\\d"\n'))
