import unittest

from devkit.versions import match_npm, match_pep440, parse


class TestVersions(unittest.TestCase):
    def check(self, matcher, cases):
        for spec, good, bad in cases:
            for text, expected in [(v, True) for v in good] + [(v, False) for v in bad]:
                with self.subTest(spec=spec, version=text):
                    self.assertIs(matcher(parse(text), spec), expected)

    def test_parse(self):
        self.assertEqual(parse("v20.11.1"), (20, 11, 1))
        self.assertEqual(parse("Python 3.12"), (3, 12, 0))
        with self.assertRaises(ValueError):
            parse("unknown")

    def test_pep440(self):
        self.check(match_pep440, [
            (">=3.11", ["3.11.0", "3.15.2"], ["3.10.9"]),
            (">=3.9, <3.12", ["3.11.9"], ["3.12.0", "3.8.1"]),
            ("~=3.11", ["3.11.0", "3.14.0"], ["3.10.0", "4.0.0"]),
            ("~=3.11.2", ["3.11.9"], ["3.11.1", "3.12.0"]),
            ("==3.12.*", ["3.12.7"], ["3.13.0"]),
            (">=3.8,!=3.9.*", ["3.10.0"], ["3.9.4"]),
            (">3.11", ["3.11.1"], ["3.11.0"]),
        ])  # fmt: skip

    def test_npm(self):
        self.check(match_npm, [
            (">=18", ["18.0.0", "22.1.0"], ["16.20.0"]),
            ("^20.1.0", ["20.1.0", "20.9.0"], ["20.0.9", "21.0.0"]),
            ("^0.2.3", ["0.2.9"], ["0.3.0"]),
            ("~18.2.0", ["18.2.9"], ["18.3.0"]),
            ("~18", ["18.9.0"], ["19.0.0"]),
            ("18.x", ["18.19.0"], ["20.0.0"]),
            ("20", ["20.3.1"], ["21.0.0"]),
            ("v20.11.1", ["20.11.1"], ["20.11.0"]),
            (">=18 <21", ["20.0.0"], ["21.0.0"]),
            (">18", ["19.0.0"], ["18.9.0"]),
            ("<=18", ["18.9.0"], ["19.0.0"]),
            ("^18.12 || >=20", ["18.13.0", "24.0.0"], ["19.0.0", "18.0.0"]),
            ("16 - 18", ["18.9.0"], ["19.0.0", "15.0.0"]),
            ("*", ["1.0.0"], []),
        ])  # fmt: skip

    def test_unknown_syntax_is_an_error(self):
        with self.assertRaises(ValueError):
            match_pep440((3, 12, 0), ">=3.12rc1")
        with self.assertRaises(ValueError):
            match_npm((20, 0, 0), "lts/iron")


if __name__ == "__main__":
    unittest.main()
