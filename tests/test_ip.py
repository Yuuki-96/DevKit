import ipaddress
import unittest

import helper
from devkit import commands


class TestIp(unittest.TestCase):
    def test_ip_prints_addresses(self):
        r = helper.run_devkit("ip")
        self.assertEqual(r.returncode, 0)
        lines = [l.strip() for l in r.stdout.splitlines() if l.strip()]
        self.assertTrue(lines, "no addresses printed")
        for line in lines:
            ipaddress.ip_address(line.split("%")[0])

    def test_primary_is_a_single_address(self):
        r = helper.run_devkit("ip", "--primary")
        self.assertEqual(len(r.stdout.split()), 1)

    def test_parse_ifconfig(self):
        text = (
            "lo0: flags=8049<UP,LOOPBACK,RUNNING,MULTICAST> mtu 16384\n"
            "\tinet 127.0.0.1 netmask 0xff000000\n"
            "\tinet6 ::1 prefixlen 128\n"
            "en0: flags=8863<UP,BROADCAST,RUNNING> mtu 1500\n"
            "\tether aa:bb:cc:dd:ee:ff\n"
            "\tinet6 fe80::1c2b%en0 prefixlen 64 secured scopeid 0x4\n"
            "\tinet 192.168.1.5 netmask 0xffffff00 broadcast 192.168.1.255\n"
        )
        self.assertEqual(
            commands._parse_ifconfig(text), ["fe80::1c2b%en0", "192.168.1.5"]
        )


if __name__ == "__main__":
    unittest.main()
