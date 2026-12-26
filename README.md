# DevKit

[![tests](https://github.com/Yuuki-96/DevKit-Test/actions/workflows/tests.yml/badge.svg)](https://github.com/Yuuki-96/DevKit-Test/actions/workflows/tests.yml)

The small chores that come up while developing, in one command that behaves the
same on Windows, Linux and macOS. What is holding port 3000? Is the database up
yet? Why does this project not run on my machine?

Python 3.11+, no dependencies.

## Install

```
pipx install git+https://github.com/Yuuki-96/DevKit-Test
```

Or clone it and run `python -m devkit` from the repository root.

## Commands

| Command | What it does |
| --- | --- |
| [`doctor`](#doctor) | Check a project's requirements against what is installed |
| [`env`](#env) | Compare `.env` with `.env.example` |
| [`ports`](#ports-and-killport) | List listening ports and the processes behind them |
| [`killport`](#ports-and-killport) | Stop whatever is listening on a port |
| [`wait`](#wait) | Block until ports or URLs respond |
| [`serve`](#serve) | Static dev server with live reload |
| [`hash`](#hash) | Create and verify checksums |
| [`json`](#json) | Validate, format and query JSON |
| `uuid [-n N] [--v7]` | Random (v4) or time-ordered (v7) UUIDs |
| `ip [--primary]` | Local addresses, the one used to go online first |

Every command takes `--help`. Exit codes are `0` for success, `1` for failure
and `2` for wrong usage, so all of them work in scripts and CI.

### doctor

Run it in a project you just cloned:

```
$ devkit doctor
Python: 3.15.2 (C:\Python315\python.exe)
Node: v26.13.1 (C:\Program Files\nodejs\node.EXE)
Git: git version 2.53.0.windows.3 (C:\Program Files\Git\cmd\git.EXE)
Project: C:\code\shop
  FAIL  node 26.13.1 does not satisfy package.json (^22)
  warn  dependencies are not installed (no node_modules)
  ok    npm is installed (package-lock.json)
  FAIL  .env is missing STRIPE_KEY
  warn  .env leaves these empty: LOG_LEVEL
```

It looks at:

- Python version: `requires-python` and `.python-version`, checked against the
  project's virtualenv if it has one
- Node version: `engines.node`, `.nvmrc` and `.node-version`
- the tools implied by lockfiles, `Cargo.toml`, `go.mod`, `Dockerfile` and
  Compose files
- missing `node_modules` and competing lockfiles
- `.env` against `.env.example`, and whether `.env` was committed to git

Any `FAIL` makes it exit 1. `--env` adds the names of all environment variables,
never their values.

### env

```
$ devkit env
missing  STRIPE_KEY
empty    LOG_LEVEL
extra    OLD_FLAG
```

Missing names exit 1; `--strict` fails on empty and extra ones too. Only names
are printed, so it is safe in CI logs. For other file names:
`devkit env .env.staging --example .env.template`.

### ports and killport

```
$ devkit ports 3000
PORT  PID    ADDRESS    IMAGE
3000  18240  127.0.0.1  C:\Python315\python.exe

$ devkit killport 3000
Would terminate PID 18240 (C:\Python315\python.exe) on port 3000
Run again with --yes to do it.

$ devkit killport 3000 --yes
Terminated PID 18240 (C:\Python315\python.exe)
```

`ports` filters by port numbers or `--name node`, prints `--json`, and exits 1
when a filter matches nothing. Processes of other users show up as `?` unless
you have the rights to see them.

`killport` only reports success once the port is actually free. On Linux and
macOS it sends SIGTERM, or SIGKILL with `--force`. If several processes share
the port it lists them and asks for `--pid` instead of guessing. It never
touches system processes, its own parent shell, anything under `C:\Windows`, or
a process it cannot identify. There is a tiny window between the last check and
the kill in which the PID could be reused; no tool that works by PID can avoid
that.

### wait

```
$ devkit wait 5432 http://localhost:8000/health --timeout 60 && npm test
localhost:5432 is up (1.4s)
http://localhost:8000/health is up (3.9s)
```

Takes ports, `HOST:PORT` pairs and URLs. A URL counts as up when it answers
without an error status. The timeout covers all targets together.

### serve

```
$ devkit serve dist --reload --spa
Serving C:\code\shop\dist on http://127.0.0.1:8000 (Ctrl+C to stop)
```

- `--reload` refreshes open pages when a file changes
- `--spa` answers unknown routes with `index.html`; missing assets stay 404
- `--cors` allows requests from any origin
- `--port 0` picks a free port and prints it on stdout
- `--host 0.0.0.0` makes it reachable from other devices, e.g. your phone

By default it is only reachable from your own machine. Caching is disabled, and
symlinks that point outside the served directory return 404.

### hash

```
$ devkit hash dist/* > SUMS
$ devkit hash --check SUMS
dist/app.js: OK
dist/app.css: OK

$ devkit hash installer.exe --verify b199c8374ea4615c79df27fbdc88e816ba2a70d6a149bcfc4879b3784c55b9b5
sha256 matches
```

`--verify` recognises md5, sha1, sha256, sha384 and sha512 by length. `--check`
also reads files written by `sha256sum` and friends. Use `-` to hash stdin.

### json

```
$ devkit json config.json
error: invalid JSON: Expecting ':' delimiter (line 3, column 10)
    "port" 3000
           ^

$ devkit json package.json -rq engines.node
^22
```

`-q` takes paths like `users[0].name`, `users.0.name` or `["dotted.key"].x`, and
`-r` prints strings without quotes. `--compact`, `--indent N` and `--sort-keys`
control the output; `--check` only sets the exit code.

Files with a BOM or in UTF-16 (PowerShell's favourites) are read correctly.
Duplicate keys and `NaN` are errors, because formatting such a file would
silently change it.

## Development

```
python -m unittest discover -s tests
```

The tests also run on GitHub Actions on all three systems. Changes are listed in
[CHANGELOG.md](CHANGELOG.md).

## License

MIT. See [LICENSE](LICENSE).
