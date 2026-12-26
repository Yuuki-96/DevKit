# Changelog

## 0.2.0

### Added

- Linux and macOS support for `ports` and `killport`.
- `wait`: block until ports or URLs respond.
- `env`: compare `.env` with `.env.example`.
- `doctor` checks the project it runs in: Python and Node versions, required
  tools, installed dependencies, lockfiles and `.env`.
- `ports`: filter by port or `--name`, `--json`, and an address column.
- `killport`: `--pid`, `--force` and `--timeout`.
- `serve`: `--reload`, `--spa`, `--cors` and `--host`.
- `hash`: several files at once, `--verify`, `--check`, and sha1/sha384/sha512.
- `json`: `--query`, `--raw`, `--compact`, `--indent`, `--sort-keys` and
  `--check`. Syntax errors show the offending line.
- `uuid --v7` and `ip --primary`.

### Changed

- `doctor` exits 1 when a check fails, and lists environment variable names only
  with `--env`.
- `ports` prints aligned columns with the address before the image path. Scripts
  should use `--json`.
- `killport` waits until the port is free before reporting success.
- `json` rejects duplicate keys and `NaN`/`Infinity`.
- `serve` sends `Cache-Control: no-store`.

### Fixed

- `killport` silently picked the first process when two shared a port. It now asks.
- `serve --port 99999` crashed with a traceback.
- `json` crashed on UTF-16, invalid UTF-8 and very deep nesting, refused files
  with a BOM, and garbled non-ASCII text in pipes on Windows before Python 3.15.
- `serve` followed symlinks out of the served directory.
- `serve` could not restart right away on Linux and macOS.
- `ip` could hang for more than 30 seconds on macOS.

## 0.1.0

First release: `ports`, `killport`, `serve`, `hash`, `json`, `uuid`, `ip` and
`doctor`.
