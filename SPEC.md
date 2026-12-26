# DevKit design notes

The README explains how to use each command. This file records the rules they
all follow.

## Scope

- Standard library only, Python 3.11 or newer.
- Same behaviour on Windows, Linux and macOS.
- No network traffic except the `serve` listener and the targets given to `wait`.
- No system changes: no registry, PATH, services or firewall. `killport` is the
  only command that affects anything outside its own process.

## All commands

- Exit codes: 0 success, 1 failure, 2 wrong usage.
- Data goes to stdout, errors and hints to stderr.
- A user mistake gives a readable message, never a traceback.
- Colour only on a terminal, and never when `NO_COLOR` is set.
- Environment variable values are never printed, only names.

## Listeners

- Windows uses `GetExtendedTcpTable`, with `netstat` as a fallback. Neither
  relies on the state column, which is translated on non-English systems.
- Linux reads `/proc/net/tcp` and `/proc/net/tcp6` and matches socket inodes to
  `/proc/<pid>/fd`.
- Other systems use `lsof`.

## killport

- Dry run unless `--yes` is given.
- Stops exactly one PID, never a process tree.
- Refuses PIDs 0, 1 and 4, itself, its parent, images under `C:\Windows`, and
  processes whose image path is unknown.
- Checks the port again right before killing.

## serve

- Binds `127.0.0.1` unless `--host` says otherwise.
- Never sets `SO_REUSEADDR` on Windows, where it would let two servers share a
  port. It is set elsewhere, where it only skips the TIME_WAIT delay.
- Nothing outside the served directory is reachable, including through symlinks.

## doctor

- Version ranges it does not understand produce a warning, not a guess.
