import json
import os
import tempfile
import unittest

import helper


class TestJson(unittest.TestCase):
    def test_pretty_file(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "a.json")
            with open(p, "w", encoding="utf-8") as f:
                f.write('{"b":1,"a":[1,2,3]}')
            r = helper.run_devkit("json", p)
            self.assertEqual(r.returncode, 0)
            self.assertEqual(json.loads(r.stdout), {"b": 1, "a": [1, 2, 3]})

    def test_stdin(self):
        r = helper.run_devkit("json", stdin='{"x": 1}')
        self.assertEqual(r.returncode, 0)
        self.assertEqual(json.loads(r.stdout), {"x": 1})

    def test_invalid(self):
        r = helper.run_devkit("json", stdin="{not json}")
        self.assertEqual(r.returncode, 1)
        self.assertIn("invalid JSON", r.stderr)

    def test_empty(self):
        r = helper.run_devkit("json", stdin="")
        self.assertEqual(r.returncode, 1)
        self.assertIn("empty", r.stderr)

    def test_nonexistent(self):
        r = helper.run_devkit("json", "no-such-file-xyz.json")
        self.assertEqual(r.returncode, 1)

    def test_unicode_content(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "u.json")
            with open(p, "w", encoding="utf-8") as f:
                f.write('{"name": "h\u00e9llo"}')
            r = helper.run_devkit("json", p)
            self.assertEqual(r.returncode, 0)
            self.assertEqual(json.loads(r.stdout), {"name": "h\u00e9llo"})

    def test_encodings(self):
        text = '{"a": "\u2192"}'
        # utf-8-sig and utf-16 are what Windows PowerShell writes by default
        for encoding in ("utf-8", "utf-8-sig", "utf-16"):
            with self.subTest(encoding=encoding), tempfile.TemporaryDirectory() as d:
                p = os.path.join(d, "a.json")
                with open(p, "w", encoding=encoding) as f:
                    f.write(text)
                r = helper.run_devkit("json", p, "--compact")
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual(r.stdout.strip(), '{"a":"\u2192"}')

    def test_not_text(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "a.json")
            with open(p, "wb") as f:
                f.write(b'{"a": "\xff"}')
            r = helper.run_devkit("json", p)
        self.assertEqual(r.returncode, 1)
        self.assertIn("not valid utf-8", r.stderr)

    def test_error_points_at_column(self):
        r = helper.run_devkit("json", stdin='{\n  "a": 1,\n  "b" 2\n}')
        self.assertIn("line 3, column 7", r.stderr)
        self.assertIn('    "b" 2\n        ^', r.stderr)

    def test_rejects_what_it_cannot_round_trip(self):
        for text, message in (
            ('{"a": 1, "a": 2}', "duplicate keys: a"),
            ('{"a": NaN}', "NaN"),
            ("[" * 200000, "nested too deeply"),
        ):
            with self.subTest(message=message):
                r = helper.run_devkit("json", stdin=text)
                self.assertEqual(r.returncode, 1)
                self.assertIn(message, r.stderr)
                self.assertNotIn("Traceback", r.stderr)

    def test_query(self):
        doc = json.dumps({"users": [{"name": "ana"}, {"name": "bo"}], "a.b": {"c": None}})
        for query, expected in (
            ("users[0].name", '"ana"'),
            ("users.1.name", '"bo"'),
            ("$.users[-1].name", '"bo"'),
            ('["a.b"].c', "null"),
        ):
            with self.subTest(query=query):
                r = helper.run_devkit("json", "-q", query, stdin=doc)
                self.assertEqual((r.returncode, r.stdout.strip()), (0, expected), r.stderr)
        self.assertEqual(helper.run_devkit("json", "-rq", "users[0].name", stdin=doc).stdout, "ana\n")
        self.assertEqual(helper.run_devkit("json", "-q", "users[9]", stdin=doc).returncode, 1)
        self.assertEqual(helper.run_devkit("json", "-q", "users[", stdin=doc).returncode, 2)

    def test_check_is_silent(self):
        r = helper.run_devkit("json", "--check", stdin="[1]")
        self.assertEqual((r.returncode, r.stdout), (0, ""))

    def test_sort_keys(self):
        r = helper.run_devkit("json", "--sort-keys", "--compact", stdin='{"b":1,"a":2}')
        self.assertEqual(r.stdout.strip(), '{"a":2,"b":1}')


if __name__ == "__main__":
    unittest.main()
