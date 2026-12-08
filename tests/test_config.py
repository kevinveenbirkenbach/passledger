import re
import unittest

from passledger.config import ConfigError, Rule


class RuleTest(unittest.TestCase):
    def test_template_the_match_cannot_fill_is_a_config_error(self):
        rule = Rule(re.compile(r"^src/(?P<stem>\w+)\.py$"), ("tests/test_{name}.py",))
        with self.assertRaises(ConfigError):
            rule.expand("src/calc.py")

    def test_template_fills_from_named_groups(self):
        rule = Rule(re.compile(r"^src/(?P<stem>[\w-]+)\.py$"), ("tests/test_{stem:snake}.py",))
        self.assertEqual(rule.expand("src/my-calc.py"), ("tests/test_my_calc.py",))
