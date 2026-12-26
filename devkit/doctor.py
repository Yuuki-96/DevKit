"""Checks a project directory against the tools installed on this machine."""

import json
import os
import re
import shutil
import subprocess
import sys
import tomllib

from . import dotenv, versions

OK, WARN, FAIL = "ok", "warn", "FAIL"

# file -> tool that has to be on PATH to work with it
_TOOL_FOR_FILE = {
    "package-lock.json": "npm",
    "yarn.lock": "yarn",
    "pnpm-lock.yaml": "pnpm",
    "bun.lock": "bun",
    "bun.lockb": "bun",
    "uv.lock": "uv",
    "poetry.lock": "poetry",
    "Pipfile.lock": "pipenv",
    "Cargo.toml": "cargo",
    "go.mod": "go",
    "Dockerfile": "docker",
    "compose.yaml": "docker",
    "compose.yml": "docker",
    "docker-compose.yml": "docker",
    "docker-compose.yaml": "docker",
}
_NODE_LOCKFILES = (
    "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "bun.lock", "bun.lockb",
)  # fmt: skip


def tool_version(executable):
    """First line of `<executable> --version`, or None."""
    if not executable:
        return None
    try:
        proc = subprocess.run(
            [executable, "--version"], capture_output=True, text=True, timeout=10
        )
    except (OSError, subprocess.SubprocessError):
        return None
    lines = (proc.stdout or proc.stderr).strip().splitlines()
    return lines[0] if proc.returncode == 0 and lines else None


def project_python(root):
    """The project's virtualenv interpreter if there is one, else PATH, else ours."""
    for venv in (".venv", "venv"):
        for tail in (("Scripts", "python.exe"), ("bin", "python")):
            candidate = os.path.join(root, venv, *tail)
            if os.path.isfile(candidate):
                return candidate
    return shutil.which("python3" if os.name != "nt" else "python") or sys.executable


class Project:
    def __init__(self, root):
        self.root = root
        self.results = []

    def path(self, name):
        return os.path.join(self.root, name)

    def has(self, name):
        return os.path.exists(self.path(name))

    def read(self, name):
        """File contents, or None if missing or unreadable."""
        try:
            with open(self.path(name), encoding="utf-8-sig") as fh:
                return fh.read()
        except (OSError, UnicodeDecodeError):
            return None

    def add(self, status, message):
        self.results.append((status, message))

    def check_version(self, tool, found, wanted, source, matcher):
        if found is None:
            self.add(FAIL, f"{source} wants {tool} {wanted}, but {tool} was not found")
            return
        try:
            version = versions.parse(found)
            ok = matcher(version, wanted)
        except ValueError as exc:
            self.add(WARN, f"{source}: cannot check {tool} version ({exc})")
            return
        shown = ".".join(map(str, version))
        if ok:
            self.add(OK, f"{tool} {shown} satisfies {source} ({wanted})")
        else:
            self.add(FAIL, f"{tool} {shown} does not satisfy {source} ({wanted})")

    def check_python(self):
        wanted = []
        text = self.read("pyproject.toml")
        if text is not None:
            try:
                spec = tomllib.loads(text).get("project", {}).get("requires-python")
            except (tomllib.TOMLDecodeError, AttributeError) as exc:
                self.add(FAIL, f"pyproject.toml is not valid: {exc}")
            else:
                if isinstance(spec, str):
                    wanted.append(("pyproject.toml", spec, versions.match_pep440))
        pin = first_line(self.read(".python-version"))
        if pin:
            wanted.append((".python-version", pin, versions.match_npm))
        if wanted:
            found = tool_version(project_python(self.root))
            for source, spec, matcher in wanted:
                self.check_version("python", found, spec, source, matcher)

    def check_node(self):
        wanted = []
        text = self.read("package.json")
        package = {}
        if text is not None:
            try:
                package = json.loads(text)
                if not isinstance(package, dict):
                    raise ValueError("expected an object")
            except ValueError as exc:
                package = {}
                self.add(FAIL, f"package.json is not valid: {exc}")
        engines = package.get("engines")
        if isinstance(engines, dict) and isinstance(engines.get("node"), str):
            wanted.append(("package.json", engines["node"]))
        for name in (".nvmrc", ".node-version"):
            pin = first_line(self.read(name))
            if pin:
                wanted.append((name, pin))
        if wanted:
            found = tool_version(shutil.which("node"))
            for source, spec in wanted:
                self.check_version("node", found, spec, source, versions.match_npm)

        if package.get("dependencies") or package.get("devDependencies"):
            # Yarn PnP projects never have a node_modules directory.
            if not self.has("node_modules") and not self.has(".pnp.cjs"):
                self.add(WARN, "dependencies are not installed (no node_modules)")
        locks = [name for name in _NODE_LOCKFILES if self.has(name)]
        if len(locks) > 1:
            self.add(WARN, "more than one lockfile: " + ", ".join(locks))

    def check_tools(self):
        needed = {}
        for name, tool in _TOOL_FOR_FILE.items():
            if self.has(name):
                needed.setdefault(tool, name)
        for tool, name in needed.items():
            if shutil.which(tool):
                self.add(OK, f"{tool} is installed ({name})")
            else:
                self.add(FAIL, f"{tool} is not installed ({name})")

    def check_env(self):
        example_name = next(
            (n for n in (".env.example", ".env.sample", ".env.template") if self.has(n)),
            None,
        )
        example = self.read(example_name) if example_name else None
        actual = self.read(".env")
        if example is not None:
            if actual is None:
                self.add(FAIL, f".env is missing (copy it from {example_name})")
            else:
                missing, empty, _ = dotenv.compare(
                    dotenv.parse(example), dotenv.parse(actual)
                )
                if missing:
                    self.add(FAIL, ".env is missing " + ", ".join(missing))
                if empty:
                    self.add(WARN, ".env leaves these empty: " + ", ".join(empty))
                if not missing and not empty:
                    self.add(OK, f".env has everything in {example_name}")
        if actual is not None and self.git("ls-files", "--error-unmatch", ".env"):
            self.add(FAIL, ".env is committed to git")

    def git(self, *args):
        """True if the git command succeeds in the project directory."""
        git = shutil.which("git")
        if not git:
            return False
        try:
            proc = subprocess.run(
                [git, "-C", self.root, *args], capture_output=True, timeout=10
            )
        except (OSError, subprocess.SubprocessError):
            return False
        return proc.returncode == 0

    def run(self):
        self.check_python()
        self.check_node()
        self.check_tools()
        self.check_env()
        return self.results


def first_line(text):
    """First line that is neither blank nor a comment."""
    for line in (text or "").splitlines():
        line = re.split(r"\s*#", line, maxsplit=1)[0].strip()
        if line:
            return line
    return None
