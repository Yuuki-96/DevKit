import json
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

import helper
from devkit import doctor


class TestDoctorCommand(unittest.TestCase):
    def test_sections(self):
        with tempfile.TemporaryDirectory() as d:
            r = helper.run_devkit("doctor", d)
        self.assertEqual(r.returncode, 0)
        for token in ("Python:", "Node:", "Git:", "Project:", "nothing to check"):
            self.assertIn(token, r.stdout)
        self.assertNotIn("Environment variables", r.stdout)

    def test_env_prints_names_only(self):
        r = helper.run_devkit("doctor", "--env", env={"SUPER_SECRET_TOKEN": "hunter2"})
        self.assertIn("SUPER_SECRET_TOKEN", r.stdout)
        self.assertNotIn("hunter2", r.stdout)

    def test_failure_sets_exit_code(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "pyproject.toml"), "w") as f:
                f.write('[project]\nrequires-python = ">=99"\n')
            r = helper.run_devkit("doctor", d)
        self.assertEqual(r.returncode, 1)
        self.assertIn("does not satisfy pyproject.toml (>=99)", r.stdout)


class TestChecks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name

    def write(self, name, text=""):
        with open(os.path.join(self.root, name), "w", encoding="utf-8") as f:
            f.write(text)

    def run_checks(self, node="v20.5.0", installed=("node", "npm")):
        real = shutil.which

        def which(name, *args, **kwargs):
            return real(name) if name == "git" else name if name in installed else None

        with (
            mock.patch.object(doctor.shutil, "which", which),
            mock.patch.object(doctor, "tool_version", lambda path: node if path else None),
        ):
            return doctor.Project(self.root).run()

    def test_node_version(self):
        self.write("package.json", json.dumps({"engines": {"node": ">=18"}}))
        self.write(".nvmrc", "22\n")
        (ok, _), (bad, message) = self.run_checks()
        self.assertEqual((ok, bad), (doctor.OK, doctor.FAIL))
        self.assertIn("node 20.5.0 does not satisfy .nvmrc (22)", message)

    def test_node_missing(self):
        self.write(".nvmrc", "22")
        ((status, message),) = self.run_checks(installed=())
        self.assertEqual(status, doctor.FAIL)
        self.assertIn("node was not found", message)

    def test_unknown_range_is_not_guessed(self):
        self.write(".nvmrc", "lts/iron")
        self.assertEqual(self.run_checks()[0][0], doctor.WARN)

    def test_lockfiles_and_dependencies(self):
        self.write("package.json", '{"dependencies": {"a": "1"}}')
        self.write("package-lock.json")
        self.write("yarn.lock")
        results = self.run_checks()
        self.assertIn((doctor.OK, "npm is installed (package-lock.json)"), results)
        self.assertIn((doctor.FAIL, "yarn is not installed (yarn.lock)"), results)
        warnings = [m for s, m in results if s == doctor.WARN]
        self.assertEqual(len(warnings), 2, results)

    def test_broken_manifests(self):
        self.write("package.json", "{oops")
        self.write("pyproject.toml", "= =")
        statuses = [s for s, _ in self.run_checks()]
        self.assertEqual(statuses, [doctor.FAIL, doctor.FAIL])

    def test_env_file(self):
        self.write(".env.example", "A=1\nB=2\n")
        self.assertIn(".env is missing (copy", self.run_checks()[0][1])
        self.write(".env", "A=1\n")
        self.assertEqual(self.run_checks(), [(doctor.FAIL, ".env is missing B")])

    @unittest.skipUnless(shutil.which("git"), "needs git")
    def test_committed_env_file(self):
        self.write(".env", "A=1")
        subprocess.run(["git", "init", "-q", self.root], check=True)
        self.assertEqual(self.run_checks(), [])
        subprocess.run(["git", "-C", self.root, "add", ".env"], check=True)
        self.assertEqual(self.run_checks(), [(doctor.FAIL, ".env is committed to git")])


if __name__ == "__main__":
    unittest.main()
