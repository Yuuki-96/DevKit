import os
import signal
import socket
import subprocess
import sys
import unittest

import helper

LISTENER = (
    "import socket, sys, time\n"
    "s = socket.create_server((sys.argv[1], int(sys.argv[2])))\n"
    "print(s.getsockname()[1], flush=True)\n"
    "time.sleep(120)\n"
)


def _spawn_listener(address="127.0.0.1", port=0):
    proc = subprocess.Popen(
        [sys.executable, "-c", LISTENER, address, str(port)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    port = int(proc.stdout.readline().strip())
    return proc, port


def _stop(proc):
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate(timeout=10)
    proc.stdout.close()
    proc.stderr.close()


class TestKillport(unittest.TestCase):
    def test_dry_run_kills_nothing(self):
        proc, port = _spawn_listener()
        try:
            r = helper.run_devkit("killport", str(port))
            self.assertEqual(r.returncode, 0)
            self.assertIn("Would terminate", r.stdout)
            self.assertIn(str(proc.pid), r.stdout)
            self.assertIsNone(proc.poll(), "dry run must not kill the process")
        finally:
            _stop(proc)

    def test_kill_yes_terminates_single_pid(self):
        proc, port = _spawn_listener()
        try:
            r = helper.run_devkit("killport", str(port), "--yes")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("Terminated", r.stdout)
            self.assertEqual(proc.wait(timeout=10), 1 if os.name == "nt" else -signal.SIGTERM)
            proc.stdout.close()
            proc.stderr.close()
        finally:
            if proc.poll() is None:
                _stop(proc)

    def test_free_port_exit_1(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.close()
        r = helper.run_devkit("killport", str(port))
        self.assertEqual(r.returncode, 1)
        self.assertIn("no process listening", r.stderr)

    def test_refuse_system_pid(self):
        from devkit import commands

        for pid in (0, 4):
            self.assertIn("protected", commands._refusal_reason(pid, "?"))

    def test_refuse_own_pid(self):
        from devkit import commands

        self.assertIn("itself", commands._refusal_reason(os.getpid(), sys.executable))

    def test_refuse_parent_pid(self):
        from devkit import commands

        self.assertIn("parent", commands._refusal_reason(os.getppid(), sys.executable))

    @unittest.skipUnless(os.name == "nt", "Windows only")
    def test_refuse_windows_image(self):
        from devkit import commands

        reason = commands._refusal_reason(9999, r"C:\Windows\System32\notepad.exe")
        self.assertIn("C:\\Windows", reason)

    def test_refuse_unresolvable_image(self):
        from devkit import commands

        self.assertIn("cannot resolve", commands._refusal_reason(9999, "?"))

    @unittest.skipIf(sys.platform == "darwin", "macOS has no 127.0.0.2")
    def test_shared_port_needs_pid(self):
        # Two unrelated processes, same port, different loopback addresses.
        first, port = _spawn_listener()
        self.addCleanup(_stop, first)
        second, _ = _spawn_listener("127.0.0.2", port)
        self.addCleanup(_stop, second)

        r = helper.run_devkit("killport", str(port), "--yes")
        self.assertEqual(r.returncode, 1)
        self.assertIn("--pid", r.stderr)
        self.assertIsNone(first.poll())
        self.assertIsNone(second.poll())

        r = helper.run_devkit("killport", str(port), "--yes", "--pid", str(second.pid))
        self.assertEqual(r.returncode, 0, r.stderr)
        second.wait(timeout=10)
        self.assertIsNone(first.poll())

    def test_pid_must_own_the_port(self):
        proc, port = _spawn_listener()
        self.addCleanup(_stop, proc)
        r = helper.run_devkit("killport", str(port), "--yes", "--pid", "999999")
        self.assertEqual(r.returncode, 1)
        self.assertIsNone(proc.poll())


if __name__ == "__main__":
    unittest.main()
