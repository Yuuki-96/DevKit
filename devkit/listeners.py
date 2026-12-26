"""Who is listening on which TCP port, and how to stop them.

Windows goes through the IP Helper API (see winutil), Linux reads /proc, and
everything else (macOS, the BSDs) asks lsof.
"""

import os
import signal
import socket
import struct
import subprocess
import sys
from typing import NamedTuple

from . import winutil


class Listener(NamedTuple):
    port: int
    pid: int | None  # None when the owner belongs to another user
    address: str
    image: str | None


class ListenerError(Exception):
    """The listener table could not be read."""


def list_listeners():
    """Return every listening TCP socket, sorted by port."""
    if os.name == "nt":
        rows = winutil.list_listeners()
    elif sys.platform.startswith("linux"):
        rows = _from_proc()
    else:
        rows = _from_lsof()
    unique = {Listener(*row) for row in rows}
    return sorted(unique, key=lambda e: (e.port, e.pid or 0, e.address))


def terminate(pid, force=False):
    """Stop one PID. Returns (ok, error_message)."""
    if os.name == "nt":
        return winutil.terminate_pid(pid)
    try:
        os.kill(pid, signal.SIGKILL if force else signal.SIGTERM)
    except OSError as exc:
        return False, exc.strerror
    return True, ""


# --- Linux ------------------------------------------------------------------

_TCP_LISTEN = "0A"


def _decode_proc_address(text):
    """Turn '0100007F:1F90' into ('127.0.0.1', 8080)."""
    host, port = text.split(":")
    # The kernel prints each 32-bit word in host byte order.
    raw = b"".join(
        struct.pack("=I", int(host[i : i + 8], 16)) for i in range(0, len(host), 8)
    )
    family = socket.AF_INET if len(raw) == 4 else socket.AF_INET6
    return socket.inet_ntop(family, raw), int(port, 16)


def _parse_proc_net(text):
    """Yield (address, port, inode) for the listening rows of /proc/net/tcp*."""
    for line in text.splitlines()[1:]:
        fields = line.split()
        if len(fields) > 9 and fields[3] == _TCP_LISTEN:
            address, port = _decode_proc_address(fields[1])
            yield address, port, fields[9]


def _socket_owners(inodes):
    """Map socket inode -> PIDs, for the processes we are allowed to inspect."""
    wanted = {f"socket:[{inode}]": inode for inode in inodes}
    owners = {}
    for entry in os.listdir("/proc"):
        if not entry.isdigit():
            continue
        fd_dir = f"/proc/{entry}/fd"
        try:
            fds = os.listdir(fd_dir)
        except OSError:
            continue
        for fd in fds:
            try:
                inode = wanted.get(os.readlink(f"{fd_dir}/{fd}"))
            except OSError:
                continue
            if inode:
                owners.setdefault(inode, set()).add(int(entry))
    return owners


def _from_proc():
    sockets = []
    for table in ("/proc/net/tcp", "/proc/net/tcp6"):
        try:
            with open(table, encoding="ascii") as fh:
                sockets.extend(_parse_proc_net(fh.read()))
        except FileNotFoundError:
            continue  # IPv6 disabled
        except OSError as exc:
            raise ListenerError(f"cannot read {table}: {exc.strerror}") from exc

    owners = _socket_owners({inode for _, _, inode in sockets})
    for address, port, inode in sockets:
        for pid in owners.get(inode, (None,)):
            image = None
            if pid is not None:
                try:
                    image = os.readlink(f"/proc/{pid}/exe")
                except OSError:
                    pass
            yield port, pid, address, image


# --- macOS / BSD ------------------------------------------------------------


def _parse_lsof(text):
    """Yield (port, pid, address) from `lsof -F ptn` output."""
    pid = family = None
    for line in text.splitlines():
        tag, value = line[:1], line[1:]
        if tag == "p":
            pid = int(value)
        elif tag == "t":
            family = value
        elif tag == "n":
            host, _, port = value.rpartition(":")
            if not port.isdigit():
                continue
            if host == "*":
                host = "::" if family == "IPv6" else "0.0.0.0"
            yield int(port), pid, host.strip("[]")


def _run(argv):
    try:
        return subprocess.run(argv, capture_output=True, text=True, timeout=15).stdout
    except (OSError, subprocess.SubprocessError) as exc:
        raise ListenerError(f"could not run {argv[0]}: {exc}") from exc


def _from_lsof():
    rows = list(_parse_lsof(_run(["lsof", "-nP", "-iTCP", "-sTCP:LISTEN", "-Fptn"])))
    images = {}
    for pid in {row[1] for row in rows}:
        images[pid] = _run(["ps", "-p", str(pid), "-o", "comm="]).strip() or None
    for port, pid, address in rows:
        yield port, pid, address, images[pid]
