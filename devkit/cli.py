"""Argument parsing and dispatch for the ``devkit`` CLI."""

import argparse
import os
import sys

from . import __version__
from . import commands
from . import listeners


def _port(text):
    value = int(text)
    if not 0 <= value <= 65535:
        raise argparse.ArgumentTypeError(f"{value} is not between 0 and 65535")
    return value


def _positive(text):
    value = float(text)
    if not 0 < value < float("inf"):
        raise argparse.ArgumentTypeError(f"{text} is not a positive number")
    return value


def _indent(text):
    value = int(text)
    if not 0 <= value <= 16:
        raise argparse.ArgumentTypeError(f"{value} is not between 0 and 16")
    return value


# argparse puts these in messages like "invalid port value: 'abc'"
_port.__name__ = "port"
_positive.__name__ = "number"
_indent.__name__ = "indent"


def build_parser():
    parser = argparse.ArgumentParser(
        prog="devkit",
        description="DevKit - a small developer toolbox.",
    )
    parser.add_argument("--version", action="version", version=f"devkit {__version__}")
    subparsers = parser.add_subparsers(dest="command", metavar="command", required=True)

    def add(name, func, summary):
        sub = subparsers.add_parser(name, help=summary, description=summary)
        sub.set_defaults(func=func)
        return sub

    p = add("ports", commands.cmd_ports, "List listening TCP ports and their processes")
    p.add_argument("port", nargs="*", type=_port, help="only show these ports")
    p.add_argument("--name", help="only show processes whose name contains NAME")
    p.add_argument("--json", action="store_true", help="print a JSON array")

    p = add("killport", commands.cmd_killport, "Stop the process listening on a port")
    p.add_argument("port", type=_port, help="TCP port number")
    p.add_argument("--yes", action="store_true", help="actually do it (default: dry run)")
    p.add_argument("--pid", type=int, help="which process, if several share the port")
    p.add_argument(
        "--force", action="store_true", help="SIGKILL instead of SIGTERM (not on Windows)"
    )
    p.add_argument(
        "--timeout",
        type=_positive,
        default=5,
        metavar="SEC",
        help="how long to wait for the port to be released (default: 5)",
    )

    p = add("serve", commands.cmd_serve, "Serve a directory over HTTP")
    p.add_argument("dir", nargs="?", default=".", help="directory to serve (default: cwd)")
    p.add_argument("--port", type=_port, default=8000, help="0 picks a free one (default: 8000)")
    p.add_argument("--host", default="127.0.0.1", help="address to bind (default: 127.0.0.1)")
    p.add_argument("--reload", action="store_true", help="refresh the browser on file changes")
    p.add_argument("--spa", action="store_true", help="serve index.html for unknown routes")
    p.add_argument("--cors", action="store_true", help="allow requests from any origin")

    p = add("wait", commands.cmd_wait, "Wait until ports or URLs respond")
    p.add_argument("target", nargs="+", help="PORT, HOST:PORT or http(s) URL")
    p.add_argument("--timeout", type=_positive, default=30, metavar="SEC", help="default: 30")
    p.add_argument("--interval", type=_positive, default=0.5, metavar="SEC", help="default: 0.5")

    p = add("hash", commands.cmd_hash, "Hash files or check them against known digests")
    p.add_argument("path", nargs="*", help="file paths, or - for stdin")
    p.add_argument(
        "--algo", choices=("sha256", "sha512", "sha384", "sha1", "md5"), default="sha256"
    )
    p.add_argument("--verify", metavar="DIGEST", help="compare one file with DIGEST")
    p.add_argument("--check", metavar="FILE", help="verify every line of a SHA256SUMS file")

    p = add("json", commands.cmd_json, "Validate, format and query JSON")
    p.add_argument("path", nargs="?", default="-", help="file path, or - for stdin (default)")
    p.add_argument("-q", "--query", metavar="PATH", help="print one value, e.g. users[0].name")
    p.add_argument("-r", "--raw", action="store_true", help="print strings without quotes")
    p.add_argument("--compact", action="store_true", help="print on one line")
    p.add_argument("--indent", type=_indent, default=2, metavar="N", help="default: 2")
    p.add_argument("--sort-keys", action="store_true", help="sort object keys")
    p.add_argument("--check", action="store_true", help="only validate, print nothing")

    p = add("uuid", commands.cmd_uuid, "Generate UUIDs")
    p.add_argument("-n", type=int, default=1, help="number of UUIDs (default: 1)")
    p.add_argument("--v7", action="store_true", help="time-ordered UUIDs (default: random v4)")

    p = add("ip", commands.cmd_ip, "Show local IP addresses")
    p.add_argument("--primary", action="store_true", help="only the address used to go online")

    p = add("env", commands.cmd_env, "Compare .env with .env.example")
    p.add_argument("file", nargs="?", default=".env", help="default: .env")
    p.add_argument("--example", default=".env.example", metavar="FILE", help="default: .env.example")
    p.add_argument("--strict", action="store_true", help="also fail on empty or extra names")

    p = add("doctor", commands.cmd_doctor, "Check a project against the installed tools")
    p.add_argument("dir", nargs="?", default=".", help="project directory (default: cwd)")
    p.add_argument("--env", action="store_true", help="also list environment variable names")

    return parser


def main(argv=None):
    # Piped output on Windows defaults to a legacy code page before Python 3.15.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")

    args = build_parser().parse_args(argv)
    try:
        result = args.func(args)
        sys.stdout.flush()
        return 0 if result is None else int(result)
    except listeners.ListenerError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except BrokenPipeError:
        # `devkit ... | head`: swap stdout out so the exit-time flush stays quiet.
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 1
    except KeyboardInterrupt:
        return 130
