import os
import tempfile
import unittest

import helper
from devkit import dotenv


class TestParse(unittest.TestCase):
    def test_syntax(self):
        text = (
            "# comment\n"
            "PLAIN=value # trailing\n"
            "export EXPORTED = yes\n"
            'QUOTED="a # b"\n'
            "HASH=a#b\n"
            "EMPTY=\n"
            "ONLY_COMMENT= # todo\n"
            'KEY="line one\nNOT_A_VAR=1\nend"\n'
            "not an assignment\n"
        )
        self.assertEqual(
            dotenv.parse(text),
            {
                "PLAIN": "value",
                "EXPORTED": "yes",
                "QUOTED": "a # b",
                "HASH": "a#b",
                "EMPTY": "",
                "ONLY_COMMENT": "",
                "KEY": "line one\nNOT_A_VAR=1\nend",
            },
        )


class TestEnvCommand(unittest.TestCase):
    def run_env(self, example, actual, *flags):
        with tempfile.TemporaryDirectory() as d:
            for name, text in ((".env.example", example), (".env", actual)):
                if text is not None:
                    with open(os.path.join(d, name), "w") as f:
                        f.write(text)
            return helper.run_devkit("env", *flags, cwd=d, env={"PYTHONPATH": helper.ROOT})

    def test_missing_fails_without_printing_values(self):
        r = self.run_env("A=1\nB=2\n", "A=hunter2\nC=hunter3\n")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stdout.split(), ["missing", "B", "extra", "C"])
        self.assertNotIn("hunter", r.stdout + r.stderr)

    def test_strict(self):
        self.assertEqual(self.run_env("A=1", "A=").returncode, 0)
        self.assertEqual(self.run_env("A=1", "A=", "--strict").returncode, 1)
        # Blank in the example means optional.
        self.assertEqual(self.run_env("A=", "A=", "--strict").returncode, 0)

    def test_no_env_file(self):
        r = self.run_env("A=1", None)
        self.assertEqual(r.returncode, 1)
        self.assertIn(".env", r.stderr)


if __name__ == "__main__":
    unittest.main()
