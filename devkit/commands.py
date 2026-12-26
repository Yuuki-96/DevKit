"""Implementations of the ``devkit`` subcommands."""

import functools
import hashlib
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid as uuid_mod

from . import doctor
from . import dotenv
from . import listeners
from . import server
from . import terminal

_CHUNK = 1024 * 1024
_MISSING = object()


def _error(message):
    print(terminal.style(f"error: {message}", "red", sys.stderr), file=sys.stderr)
    return 1


def _reason(exc):
    """The readable half of an OSError, without the errno and repr'd path."""
    return getattr(exc, "strerror", None) or str(exc)


# --- ports / killport -------------------------------------------------------


def cmd_ports(args):
    rows = listeners.list_listeners()
    if args.port:
        rows = [r for r in rows if r.port in args.port]
    if args.name:
        needle = args.name.lower()
        rows = [r for r in rows if needle in os.path.basename(r.image or "").lower()]

    if args.json:
        print(json.dumps([r._asdict() for r in rows], indent=2))
    else:
        table = [("PORT", "PID", "ADDRESS", "IMAGE")]
        table += [(str(r.port), str(r.pid or "?"), r.address, r.image or "?") for r in rows]
        widths = [max(len(row[i]) for row in table) for i in range(3)]
        for row in table:
            cells = [cell.ljust(width) for cell, width in zip(row, widths)]
            print("  ".join([*cells, row[3]]))
    # A filter that matches nothing fails, like grep, so scripts can test for it.
    return 1 if not rows and (args.port or args.name) else 0


def _refusal_reason(pid, image):
    if pid in (0, 1, 4):
        return f"PID {pid} is a protected system process"
    if pid == os.getpid():
        return "refusing to kill the devkit process itself"
    if pid == os.getppid():
        return "refusing to kill the parent process"
    if not image or image == "?":
        return "cannot resolve the image path"
    if os.name == "nt":
        windir = os.path.normcase(
            os.path.abspath(os.environ.get("SystemRoot", r"C:\Windows"))
        )
        norm = os.path.normcase(os.path.abspath(image))
        if norm == windir or norm.startswith(windir + os.sep):
            return f"image path {image} is under C:\\Windows"
    return None


def _owners(port):
    """{pid: image} for everything listening on `port`."""
    return {r.pid: r.image for r in listeners.list_listeners() if r.port == port}


def cmd_killport(args):
    port = args.port
    owners = _owners(port)
    if not owners:
        return _error(f"no process listening on port {port}")
    if None in owners:
        return _error(f"port {port} belongs to another user; try again with sudo")

    if args.pid is not None:
        if args.pid not in owners:
            return _error(f"PID {args.pid} is not listening on port {port}")
        pid = args.pid
    elif len(owners) > 1:
        # e.g. one process on 127.0.0.1 and an unrelated one on ::1
        listing = "\n".join(f"  {p}  {image or '?'}" for p, image in owners.items())
        return _error(
            f"several processes listen on port {port}, choose one with --pid:\n{listing}"
        )
    else:
        pid = next(iter(owners))

    image = owners[pid]
    reason = _refusal_reason(pid, image)
    if reason:
        return _error(f"refusing to kill PID {pid}: {reason}")

    if not args.yes:
        message = f"Would terminate PID {pid} ({image}) on port {port}"
        print(terminal.style(message, "yellow"))
        print("Run again with --yes to do it.", file=sys.stderr)
        return 0

    # The listener may have exited since we looked and its PID been reused.
    # Checking again narrows that window but cannot close it.
    if pid not in _owners(port):
        return _error(f"PID {pid} is no longer listening on port {port}; nothing killed")

    ok, err = listeners.terminate(pid, force=args.force)
    if not ok:
        return _error(f"could not terminate PID {pid}: {err}")

    deadline = time.monotonic() + args.timeout
    while pid in _owners(port):
        if time.monotonic() >= deadline:
            return _error(
                f"PID {pid} is still listening after {args.timeout:g}s; try --force"
            )
        time.sleep(0.1)
    print(terminal.style(f"Terminated PID {pid} ({image})", "green"))
    return 0


# --- serve ------------------------------------------------------------------


def cmd_serve(args):
    directory = os.path.abspath(args.dir)
    if not os.path.isdir(directory):
        return _error(f"{args.dir} is not a directory")

    handler = functools.partial(
        server.Handler, directory=directory, spa=args.spa, cors=args.cors
    )
    try:
        httpd = server.DevServer((args.host, args.port), handler)
    except OSError as exc:
        return _error(f"could not bind {args.host}:{args.port}: {_reason(exc)}")

    if args.reload:
        httpd.watcher = server.Watcher(directory)
        httpd.watcher.start()

    port = httpd.server_address[1]
    if args.port == 0:
        print(port, flush=True)
    host = f"[{args.host}]" if ":" in args.host else args.host
    message = f"Serving {directory} on http://{host}:{port} (Ctrl+C to stop)"
    print(terminal.style(message, "green", sys.stderr), file=sys.stderr)
    if args.host not in ("127.0.0.1", "::1", "localhost"):
        warning = "warning: reachable from other machines on your network"
        print(terminal.style(warning, "yellow", sys.stderr), file=sys.stderr)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    return 0


# --- wait -------------------------------------------------------------------


def _parse_target(text):
    """'5432', 'db:5432' or a URL -> (label, probe function)."""
    if text.startswith(("http://", "https://")):
        return text, functools.partial(_probe_url, text)
    host, _, port = text.rpartition(":")
    host = host.strip("[]") or "localhost"
    if not port.isdigit() or not 0 < int(port) < 65536:
        raise ValueError(f"{text!r} is not a port, HOST:PORT or http(s) URL")
    return f"{host}:{port}", functools.partial(_probe_tcp, host, int(port))


def _probe_tcp(host, port, timeout):
    # Windows resolves localhost to ::1 first and takes 2s to notice it is closed.
    for name in ("127.0.0.1", "::1") if host == "localhost" else (host,):
        try:
            socket.create_connection((name, port), timeout=timeout).close()
            return None
        except OSError as exc:
            problem = _reason(exc)
    return problem


def _probe_url(url, timeout):
    try:
        urllib.request.urlopen(url, timeout=timeout).close()
    except urllib.error.HTTPError as exc:
        exc.close()
        return f"HTTP {exc.code}"
    except urllib.error.URLError as exc:
        return _reason(exc.reason)
    except Exception as exc:  # http.client raises plenty while a server boots
        return str(exc) or type(exc).__name__
    return None


def cmd_wait(args):
    try:
        targets = [_parse_target(text) for text in args.target]
    except ValueError as exc:
        _error(exc)
        return 2

    start = time.monotonic()
    deadline = start + args.timeout
    for label, probe in targets:
        while True:
            left = deadline - time.monotonic()
            problem = probe(timeout=min(max(left, 0.1), 5))
            if problem is None:
                print(f"{label} is up ({time.monotonic() - start:.1f}s)")
                break
            if time.monotonic() + args.interval >= deadline:
                return _error(f"{label} not ready after {args.timeout:g}s: {problem}")
            time.sleep(args.interval)
    return 0


# --- hash -------------------------------------------------------------------

_ALGO_BY_LENGTH = {32: "md5", 40: "sha1", 64: "sha256", 96: "sha384", 128: "sha512"}
_SUM_LINE = re.compile(r"(?:(\w+)  )?([0-9a-fA-F]{32,128}) [ *](.+)")


def _digest_stream(stream, algo):
    """Return (hex digest, bytes read)."""
    digest = hashlib.new(algo, usedforsecurity=False)
    total = 0
    while chunk := stream.read(_CHUNK):
        total += len(chunk)
        digest.update(chunk)
    return digest.hexdigest(), total


def _digest_path(path, algo):
    """Hash a file or stdin. Raises OSError with a readable message."""
    if path == "-":
        value, total = _digest_stream(sys.stdin.buffer, algo)
        if total == 0:
            raise OSError("empty stdin")
        return value
    if os.path.isdir(path):
        raise OSError(f"{path} is a directory")
    try:
        with open(path, "rb") as fh:
            return _digest_stream(fh, algo)[0]
    except OSError as exc:
        raise OSError(f"{path}: {_reason(exc)}") from exc


def _check_sums(sums_path):
    try:
        with open(sums_path, encoding="utf-8-sig") as fh:
            lines = [line.rstrip("\r\n") for line in fh if line.strip()]
    except (OSError, UnicodeDecodeError) as exc:
        return _error(f"{sums_path}: {_reason(exc)}")

    checked = failed = 0
    for line in lines:
        match = _SUM_LINE.fullmatch(line)
        algo = match and _ALGO_BY_LENGTH.get(len(match[2]))
        if not algo:
            failed += 1
            _error(f"{sums_path}: not a checksum line: {line}")
            continue
        checked += 1
        name = match[3]
        try:
            ok = _digest_path(name, algo) == match[2].lower()
        except OSError as exc:
            _error(exc)
            ok = False
        failed += not ok
        print(f"{name}: " + ("OK" if ok else terminal.style("FAILED", "red")))
    if not checked and not failed:
        return _error(f"{sums_path}: no checksums found")
    return 1 if failed else 0


def cmd_hash(args):
    if args.check:
        if args.path or args.verify:
            _error("--check takes no other paths or --verify")
            return 2
        return _check_sums(args.check)
    if not args.path:
        _error("give a file, - for stdin, or --check FILE")
        return 2

    if args.verify:
        expected = args.verify.strip().lower()
        algo = _ALGO_BY_LENGTH.get(len(expected))
        if len(args.path) != 1 or not algo or not re.fullmatch("[0-9a-f]+", expected):
            _error("--verify takes one path and an md5/sha1/sha256/sha384/sha512 digest")
            return 2
        try:
            actual = _digest_path(args.path[0], algo)
        except OSError as exc:
            return _error(exc)
        if actual != expected:
            return _error(f"{algo} mismatch\n  expected {expected}\n  actual   {actual}")
        print(terminal.style(f"{algo} matches", "green"))
        return 0

    status = 0
    for path in args.path:
        try:
            value = _digest_path(path, args.algo)
        except OSError as exc:
            status = _error(exc)
            continue
        print(f"{args.algo}  {value}  {'stdin' if path == '-' else path}")
    return status


# --- json -------------------------------------------------------------------


def _query_steps(query):
    """'users[0].name' -> ['users', 0, 'name']. Keys may be quoted: a["b.c"]."""
    token = re.compile(r'\.?([^.\[\]"]+)|\[(-?\d+)\]|\.?\[?"([^"]*)"\]?')
    steps, pos = [], 0
    query = query.removeprefix("$")
    while pos < len(query):
        match = token.match(query, pos)
        if not match:
            if query == ".":
                break
            raise ValueError(f"cannot parse query at {query[pos:]!r}")
        key, index, quoted = match.groups()
        steps.append(int(index) if index is not None else key if key is not None else quoted)
        pos = match.end()
    return steps


def _lookup(data, steps):
    for step in steps:
        if isinstance(data, list) and isinstance(step, str) and step.isdecimal():
            step = int(step)  # users.0.name
        try:
            if not isinstance(data, list if isinstance(step, int) else dict):
                return _MISSING
            data = data[step]
        except (KeyError, IndexError):
            return _MISSING
    return data


def _show_json_error(text, exc):
    _error(f"invalid JSON: {exc.msg} (line {exc.lineno}, column {exc.colno})")
    lines = text.split("\n")
    # Skip the excerpt for minified files, where the line is the whole document.
    if exc.lineno <= len(lines) and len(lines[exc.lineno - 1]) <= 200:
        line = lines[exc.lineno - 1].rstrip("\r").replace("\t", " ")
        print(f"  {line}\n  {' ' * (exc.colno - 1)}^", file=sys.stderr)


def cmd_json(args):
    path = args.path
    label = "stdin" if path == "-" else path
    try:
        if path == "-":
            raw = sys.stdin.buffer.read()
        else:
            with open(path, "rb") as fh:
                raw = fh.read()
        # Handles BOMs and UTF-16, both common in files written by PowerShell.
        text = raw.decode(json.detect_encoding(raw)).removeprefix("\ufeff")
    except OSError as exc:
        return _error(f"{label}: {_reason(exc)}")
    except UnicodeDecodeError as exc:
        return _error(f"{label}: not valid {exc.encoding} at byte {exc.start}")

    if not text.strip():
        return _error("empty JSON input")

    duplicates = []

    def build_object(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            seen = set()
            duplicates.extend(k for k, _ in pairs if k in seen or seen.add(k))
        return result

    def reject_constant(name):
        raise ValueError(f"{name} is not allowed")

    try:
        data = json.loads(
            text, object_pairs_hook=build_object, parse_constant=reject_constant
        )
    except json.JSONDecodeError as exc:
        _show_json_error(text, exc)
        return 1
    except RecursionError:
        return _error("invalid JSON: nested too deeply")
    except ValueError as exc:
        return _error(f"invalid JSON: {exc}")

    # Printing would silently drop all but the last value, so stop here.
    if duplicates:
        return _error("duplicate keys: " + ", ".join(sorted(set(duplicates))))
    if args.check:
        return 0

    if args.query is not None:
        try:
            data = _lookup(data, _query_steps(args.query))
        except ValueError as exc:
            _error(exc)
            return 2
        if data is _MISSING:
            return _error(f"nothing at {args.query}")
    if args.raw and isinstance(data, str):
        print(data)
        return 0
    print(
        json.dumps(
            data,
            indent=None if args.compact else args.indent,
            separators=(",", ":") if args.compact else None,
            sort_keys=args.sort_keys,
            ensure_ascii=False,
        )
    )
    return 0


# --- uuid -------------------------------------------------------------------


def _uuid7(clock):
    """Build a version 7 UUID from a 60-bit clock (ms << 12 | fraction of ms)."""
    value = (clock >> 12) << 80 | 0x7 << 76 | (clock & 0xFFF) << 64
    value |= 0b10 << 62 | secrets.randbits(62)
    return uuid_mod.UUID(int=value)


def cmd_uuid(args):
    if args.n < 1:
        _error("-n must be a positive integer")
        return 2
    clock = 0
    for _ in range(args.n):
        if args.v7:
            ms, rest = divmod(time.time_ns(), 1_000_000)
            # Always step forward so one batch sorts in the order it was printed.
            clock = max(clock + 1, ms << 12 | rest * 4096 // 1_000_000)
            print(_uuid7(clock))
        else:
            print(uuid_mod.uuid4())
    return 0


# --- ip ---------------------------------------------------------------------


def _outgoing_address(family, probe):
    """The address the OS would use to reach `probe`. Sends no packets."""
    try:
        with socket.socket(family, socket.SOCK_DGRAM) as sock:
            sock.connect((probe, 9))
            return sock.getsockname()[0]
    except OSError:
        return None


def _parse_ifconfig(text):
    addresses = re.findall(r"^\s+inet6? (\S+)", text, re.MULTILINE)
    return [a for a in addresses if a != "::1" and not a.startswith("127.")]


def _interface_addresses():
    if os.name != "nt" and not sys.platform.startswith("linux"):
        # Looking up its own hostname can stall for half a minute on macOS.
        try:
            proc = subprocess.run(["ifconfig"], capture_output=True, text=True, timeout=5)
        except (OSError, subprocess.SubprocessError):
            return []
        return _parse_ifconfig(proc.stdout)
    try:
        infos = socket.getaddrinfo(socket.gethostname(), None, type=socket.SOCK_STREAM)
    except OSError:
        return []
    return [info[4][0] for info in infos]


def cmd_ip(args):
    # Addresses from the documentation ranges; connecting UDP only picks a route.
    addresses = [
        _outgoing_address(socket.AF_INET, "192.0.2.1"),
        _outgoing_address(socket.AF_INET6, "2001:db8::1"),
    ]
    if not args.primary:
        addresses += _interface_addresses()
    addresses = list(dict.fromkeys(a for a in addresses if a)) or ["127.0.0.1"]
    if args.primary:
        addresses = addresses[:1]
    for address in addresses:
        print(address)
    return 0


# --- env --------------------------------------------------------------------


def cmd_env(args):
    try:
        example = dotenv.load(args.example)
        actual = dotenv.load(args.file)
    except (OSError, UnicodeDecodeError) as exc:
        return _error(f"{getattr(exc, 'filename', None) or 'env file'}: {_reason(exc)}")

    missing, empty, extra = dotenv.compare(example, actual)
    # Names only: values may be secrets and this output ends up in CI logs.
    for label, color, names in (
        ("missing", "red", missing),
        ("empty", "yellow", empty),
        ("extra", "yellow", extra),
    ):
        for name in names:
            print(f"{terminal.style(label.ljust(7), color)}  {name}")
    if missing or (args.strict and (empty or extra)):
        return 1
    if not empty and not extra:
        print(f"{args.file} matches {args.example}")
    return 0


# --- doctor -----------------------------------------------------------------


def cmd_doctor(args):
    if not os.path.isdir(args.dir):
        return _error(f"{args.dir} is not a directory")
    root = os.path.abspath(args.dir)

    print(f"Python: {sys.version.split()[0]} ({sys.executable})")
    for title, tool in (("Node", "node"), ("Git", "git")):
        path = shutil.which(tool)
        found = f"{doctor.tool_version(path) or 'unknown'} ({path})" if path else "not found"
        print(f"{title}: {found}")
    print(f"Project: {root}")

    results = doctor.Project(root).run()
    colors = {doctor.OK: "green", doctor.WARN: "yellow", doctor.FAIL: "red"}
    for status, message in results:
        print(f"  {terminal.style(status.ljust(4), colors[status])}  {message}")
    if not results:
        print("  nothing to check here")

    if args.env:
        # Names only, so the output is safe to paste into a bug report.
        print("Environment variables (names only):")
        for name in sorted(os.environ):
            print(f"  {name}")
    return 1 if any(status == doctor.FAIL for status, _ in results) else 0
