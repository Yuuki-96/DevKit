import ipaddress
import json
import os
import socket
import sys
import unittest

import helper
from devkit import listeners


class TestPorts(unittest.TestCase):
    def test_ports_header_and_shape(self):
        r = helper.run_devkit("ports")
        self.assertEqual(r.returncode, 0)
        lines = r.stdout.splitlines()
        self.assertTrue(lines, "ports printed no output")
        self.assertEqual(lines[0].split(), ["PORT", "PID", "ADDRESS", "IMAGE"])
        for line in lines[1:]:
            parts = line.split(None, 3)
            self.assertEqual(len(parts), 4, "bad row: {0!r}".format(line))
            self.assertTrue(parts[0].isdigit(), "non-numeric port: {0!r}".format(line))
            self.assertTrue(parts[1].isdigit() or parts[1] == "?", "bad PID: {0!r}".format(line))
            ipaddress.ip_address(parts[2].split("%")[0])

    def test_ports_sees_listener(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.bind(("127.0.0.1", 0))
        s.listen(1)
        self.addCleanup(s.close)
        port = s.getsockname()[1]
        r = helper.run_devkit("ports")
        self.assertEqual(r.returncode, 0)
        found = any(
            line.split()[0] == str(port) for line in r.stdout.splitlines()[1:]
        )
        self.assertTrue(found, "listener on {0} not reported:\n{1}".format(port, r.stdout))

    def test_filter_and_json(self):
        with socket.create_server(("127.0.0.1", 0)) as s:
            port = s.getsockname()[1]
            r = helper.run_devkit("ports", str(port), "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        (row,) = json.loads(r.stdout)
        self.assertEqual((row["port"], row["address"]), (port, "127.0.0.1"))
        self.assertEqual(row["pid"], os.getpid())

    def test_filter_without_match_fails(self):
        with socket.create_server(("127.0.0.1", 0)) as s:
            port = s.getsockname()[1]
        self.assertEqual(helper.run_devkit("ports", str(port)).returncode, 1)
        self.assertEqual(helper.run_devkit("ports", "--name", "no-such-app").returncode, 1)


class TestParsers(unittest.TestCase):
    """Sample output from the platforms we may not be running on."""

    @unittest.skipUnless(sys.byteorder == "little", "sample is little-endian")
    def test_proc_net(self):
        text = (
            "  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode\n"
            "   0: 0100007F:1F90 00000000:0000 0A 00000000:00000000 00:00000000 00000000  1000        0 41234 1\n"
            "   1: 0100007F:1F90 0100007F:C350 01 00000000:00000000 00:00000000 00000000  1000        0 41235 1\n"
            "   2: 00000000000000000000000001000000:0050 00000000000000000000000000000000:0000 0A"
            " 00000000:00000000 00:00000000 00000000     0        0 555 1\n"
        )
        self.assertEqual(
            list(listeners._parse_proc_net(text)),
            [("127.0.0.1", 8080, "41234"), ("::1", 80, "555")],
        )

    def test_lsof(self):
        text = "p501\nf5\ntIPv4\nn127.0.0.1:3000\nf6\ntIPv6\nn*:3000\np77\nf3\ntIPv6\nn[::1]:5432\n"
        self.assertEqual(
            list(listeners._parse_lsof(text)),
            [(3000, 501, "127.0.0.1"), (3000, 501, "::"), (5432, 77, "::1")],
        )


if __name__ == "__main__":
    unittest.main()
