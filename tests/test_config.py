import re
import unittest

from passledger.config import ConfigError, Rule


class RuleTest(unittest.TestCase):
    def test_template_the_match_cannot_fill_is_a_config_error(self):
        rule = Rule(re.compile(r"^src/(?P<stem>\w+)\.py$"), ("tests/test_{name}.py",))
        with self.assertRaises(ConfigError):
            rule.expand("src/calc.py")

    def test_group_that_took_no_part_in_the_match_is_a_config_error(self):
        rule = Rule(re.compile(r"^src/(?:x/(?P<sub>\w+)/)?(?P<stem>\w+)\.py$"), ("tests/{sub}/test_{stem}.py",))
        with self.assertRaises(ConfigError):
            rule.expand("src/calc.py")

    def test_conversion_or_index_on_a_group_cannot_fill_a_template(self):
        pattern = re.compile(r"^src/(?:x/(?P<sub>\w+)/)?(?P<stem>\w+)\.py$")
        for template in ("tests/{sub!s}/test_{stem}.py", "tests/{stem[x]}.py"):
            with self.subTest(template), self.assertRaises(ConfigError):
                Rule(pattern, (template,)).expand("src/calc.py")

    def test_template_fills_from_named_groups(self):
        rule = Rule(re.compile(r"^src/(?P<stem>[\w-]+)\.py$"), ("tests/test_{stem:snake}.py",))
        self.assertEqual(rule.expand("src/my-calc.py"), ("tests/test_my_calc.py",))
