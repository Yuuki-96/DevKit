import http.server
import socket
import threading
import time
import unittest

import helper


class TestWait(unittest.TestCase):
    def test_waits_for_late_port(self):
        with socket.create_server(("127.0.0.1", 0)) as s:
            port = s.getsockname()[1]

        def open_later():
            time.sleep(1.5)
            self.addCleanup(socket.create_server(("127.0.0.1", port)).close)

        thread = threading.Thread(target=open_later)
        thread.start()
        r = helper.run_devkit("wait", f"127.0.0.1:{port}", "--timeout", "20")
        thread.join()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("is up", r.stdout)

    def test_timeout(self):
        with socket.create_server(("127.0.0.1", 0)) as s:
            port = s.getsockname()[1]
        r = helper.run_devkit("wait", f"127.0.0.1:{port}", "--timeout", "0.5")
        self.assertEqual(r.returncode, 1)
        self.assertIn("not ready after 0.5s", r.stderr)

    def test_url_must_not_be_an_error(self):
        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200 if self.path == "/health" else 503)
                self.end_headers()

            def log_message(self, *args):
                pass

        with http.server.HTTPServer(("127.0.0.1", 0), Handler) as httpd:
            threading.Thread(target=httpd.serve_forever, daemon=True).start()
            base = f"http://127.0.0.1:{httpd.server_port}"
            self.assertEqual(helper.run_devkit("wait", base + "/health").returncode, 0)
            r = helper.run_devkit("wait", base + "/", "--timeout", "0.5")
            httpd.shutdown()
        self.assertEqual(r.returncode, 1)
        self.assertIn("HTTP 503", r.stderr)

    def test_bad_target(self):
        for target in ("nope", "host:0", "host:99999", "ftp://x"):
            with self.subTest(target=target):
                self.assertEqual(helper.run_devkit("wait", target).returncode, 2)


if __name__ == "__main__":
    unittest.main()
