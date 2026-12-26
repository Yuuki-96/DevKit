import contextlib
import io
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from unittest import mock

import helper
from devkit import cli, server


def _start_serve(directory, *extra):
    return subprocess.Popen(
        [sys.executable, "-m", "devkit", "serve", directory, *extra],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        cwd=helper.ROOT,
    )


def _stop(proc):
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate(timeout=10)


class TestServe(unittest.TestCase):
    def test_serve_ephemeral_and_fetch(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "hello.txt"), "w", encoding="utf-8") as f:
                f.write("hello devkit")
            proc = _start_serve(d, "--port", "0")
            self.addCleanup(_stop, proc)
            port_line = proc.stdout.readline().strip()
            self.assertTrue(port_line.isdigit(), "no port reported: {0!r}".format(port_line))
            port = int(port_line)
            with urllib.request.urlopen(
                "http://127.0.0.1:{0}/hello.txt".format(port), timeout=5
            ) as resp:
                self.assertEqual(resp.status, 200)
                self.assertEqual(resp.read().decode("utf-8"), "hello devkit")

    def test_serve_no_traversal(self):
        with tempfile.TemporaryDirectory() as root:
            served = os.path.join(root, "www")
            os.mkdir(served)
            with open(os.path.join(served, "ok.txt"), "w", encoding="utf-8") as f:
                f.write("inside")
            with open(os.path.join(root, "secret.txt"), "w", encoding="utf-8") as f:
                f.write("SECRET")
            proc = _start_serve(served, "--port", "0")
            self.addCleanup(_stop, proc)
            port = int(proc.stdout.readline().strip())
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(
                    "http://127.0.0.1:{0}/%2e%2e/secret.txt".format(port), timeout=5
                )
            self.assertEqual(ctx.exception.code, 404)
            ctx.exception.close()

    def test_serve_occupied_port_fails(self):
        holder = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        holder.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        holder.bind(("127.0.0.1", 0))
        holder.listen(1)
        self.addCleanup(holder.close)
        port = holder.getsockname()[1]
        with tempfile.TemporaryDirectory() as d:
            r = helper.run_devkit("serve", d, "--port", str(port))
        self.assertEqual(r.returncode, 1)
        self.assertIn("could not bind", r.stderr)

    def test_serve_nonexistent_dir(self):
        r = helper.run_devkit("serve", "definitely-not-a-dir-xyz", "--port", "0")
        self.assertEqual(r.returncode, 1)
        self.assertIn("not a directory", r.stderr)

    def test_ctrl_c_exits_0(self):
        with (
            tempfile.TemporaryDirectory() as d,
            mock.patch.object(server.DevServer, "serve_forever", side_effect=KeyboardInterrupt),
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            self.assertEqual(cli.main(["serve", d, "--port", "0"]), 0)


class TestServeOptions(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = os.path.join(tmp.name, "www")
        self.outside = os.path.join(tmp.name, "outside")
        os.mkdir(self.root)
        os.mkdir(self.outside)
        self.write("index.html", "<body>home</body>")

    def write(self, name, text, folder=None):
        with open(os.path.join(folder or self.root, name), "w", encoding="utf-8") as f:
            f.write(text)

    def start(self, *flags):
        proc = _start_serve(self.root, "--port", "0", *flags)
        self.addCleanup(_stop, proc)
        self.base = "http://127.0.0.1:" + proc.stdout.readline().strip()

    def get(self, path):
        """Return (status, headers, body)."""
        try:
            with urllib.request.urlopen(self.base + path, timeout=5) as resp:
                return resp.status, resp.headers, resp.read().decode()
        except urllib.error.HTTPError as exc:
            with exc:
                return exc.code, exc.headers, ""

    def test_defaults(self):
        self.start()
        status, headers, body = self.get("/")
        self.assertEqual((status, body), (200, "<body>home</body>"))
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertIsNone(headers["Access-Control-Allow-Origin"])
        self.assertEqual(self.get("/users/42")[0], 404)

    def test_spa_and_cors(self):
        self.start("--spa", "--cors")
        status, headers, body = self.get("/users/42?tab=1")
        self.assertEqual((status, body), (200, "<body>home</body>"))
        self.assertEqual(headers["Access-Control-Allow-Origin"], "*")
        self.assertEqual(self.get("/missing.js")[0], 404)

    def test_link_out_of_root_is_hidden(self):
        self.write("secret.txt", "SECRET", self.outside)
        try:
            os.symlink(self.outside, os.path.join(self.root, "link"), True)
        except OSError:
            self.skipTest("cannot create symlinks here")
        self.start()
        self.assertEqual(self.get("/link/secret.txt")[0], 404)
        self.assertEqual(self.get("/link/")[0], 404)

    def test_reload(self):
        os.mkdir(os.path.join(self.root, "docs"))
        self.write("docs/index.html", "docs")
        self.start("--reload")
        body = self.get("/")[2]
        self.assertIn(server.RELOAD_PATH, body)
        self.assertTrue(body.endswith("</body>"))
        # Relative links only work if /docs still redirects to /docs/.
        with urllib.request.urlopen(self.base + "/docs", timeout=5) as resp:
            self.assertTrue(resp.url.endswith("/docs/"))

        with urllib.request.urlopen(self.base + server.RELOAD_PATH, timeout=10) as events:
            self.assertEqual(events.readline(), b": connected\n")
            time.sleep(1)  # let the watcher take its first snapshot
            self.write("index.html", "<body>changed</body>")
            events.readline()
            self.assertEqual(events.readline(), b"event: change\n")


if __name__ == "__main__":
    unittest.main()
