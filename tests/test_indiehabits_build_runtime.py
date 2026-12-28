import unittest

from experiments.external.indiehabits.build_runtime import foundation_aliases


class IndieHabitsRuntimeBuildTests(unittest.TestCase):
    def test_legacy_objc_class_and_metaclass_keep_the_full_mangled_name(self):
        recipe = 'OBJC_NAMES["Foundation"] = {"URLSession": "NSURLSession"}'
        self.assertEqual(foundation_aliases(recipe), [
            "-alias", "_OBJC_CLASS_$_NSURLSession", "_OBJC_CLASS_$__TtC10Foundation10URLSession",
            "-alias", "_OBJC_METACLASS_$_NSURLSession", "_OBJC_METACLASS_$__TtC10Foundation10URLSession",
        ])
