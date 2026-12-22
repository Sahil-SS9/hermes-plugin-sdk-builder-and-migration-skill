#!/usr/bin/env python3
"""Run Hermes' own plugin checks on your machine before you open a catalog pull request.

    python3 preflight.py PLUGIN_DIR                   while you work: every check, on the files as they are now
    python3 preflight.py PLUGIN_DIR --write-manifest  the same, after updating the provides_* lists in plugin.yaml
    python3 preflight.py --entry CATALOG_ENTRY.yaml   last step: what catalog CI does, on the pushed commit

It downloads hermes-agent into a private folder, sets it up with the scripts Hermes' CI uses, and runs the
checks from there. Your installed Hermes, its settings and its plugins are not used or changed. The checks
import the plugin, so only run this on code you trust.

Exit code 0: READY. 1: NOT READY. 2: wrong usage. 3: something could not be checked, which is never a pass.
"""

import argparse
import ast
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None
    import msvcrt

REPO = "https://github.com/NousResearch/hermes-agent.git"
# Used only while main has no hermes_sdk folder.
SDK_PREVIEW = "refs/pull/173060/head"
KEEP_HOURS = 6  # so that results do not shift while somebody is working on a plugin
CACHE = Path.home() / ".cache" / "hermes-plugin-preflight"
KEPT = ("PATH", "LANG", "LC_ALL", "TERM", "TEMP", "TMP", "TMPDIR", "HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY", "https_proxy", "http_proxy", "no_proxy",
        "SSL_CERT_FILE", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "PATHEXT", "PROGRAMDATA", "PROGRAMFILES", "PROCESSOR_ARCHITECTURE", "NUMBER_OF_PROCESSORS")
NOT_SHIPPED = {".git", "__pycache__", ".venv", "venv", "node_modules", ".pytest_cache", ".ruff_cache", ".mypy_cache", ".tox"}


class Blocked(Exception):
    """A check could not run. That is reported, never counted as a pass."""


def run(args, *, cwd=None, env=None, timeout=900):
    program = shutil.which(str(args[0]), path=env.get("PATH")) if env else None  # Windows would look in our PATH, not in env's
    try:
        return subprocess.run([program or str(args[0]), *map(str, args[1:])], cwd=cwd, env=env, timeout=timeout, capture_output=True,
                              text=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL, check=False)
    except FileNotFoundError as exc:
        raise Blocked(f"{args[0]} is not installed") from exc
    except subprocess.TimeoutExpired as exc:
        raise Blocked(f"{args[0]} took longer than {timeout} seconds") from exc


def git(*args, cwd, needed=True):
    done = run(["git", *args], cwd=cwd)
    if done.returncode and needed:
        raise Blocked(f"git {args[0]} failed: {done.stderr.strip()[-300:]}")
    return done.stdout.strip()


def tail(done, size=400):
    return (done.stderr.strip() or done.stdout.strip())[-size:]


# ------------------------------------------------------------------------------------------------- Hermes


def wait_for_turn(cache):
    """Hold the private Hermes until this program ends. Two runs at once would swap each other's installed packages."""
    handle = (cache / "lock").open("a+b")
    told = False
    while True:
        try:
            if fcntl:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            else:
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            return handle
        except OSError:
            if not told:
                print("Another check is running. Waiting for it to finish...", file=sys.stderr)
                told = True
            time.sleep(1)


class Hermes:
    """A private hermes-agent checkout and the environment its CI builds."""

    def __init__(self, cache, source, against, sdk, fresh=False):
        self.cache = cache
        self.src = source or cache / "hermes-agent"
        cache.mkdir(parents=True, exist_ok=True)
        self.lock, self.updated = wait_for_turn(cache), False
        if source is None:
            self.update(against, sdk, fresh)
        if not (self.src / "hermes_cli").is_dir():
            raise Blocked(f"{self.src} is not a hermes-agent checkout")
        self.has_sdk = (self.src / "hermes_sdk" / "__init__.py").is_file()
        self.commit = git("rev-parse", "HEAD", cwd=self.src)
        self.env = self.environment()
        self.tidy()

    def update(self, against, sdk, fresh):
        note = self.cache / "version"
        wanted = f"{against or 'main'} {'sdk' if sdk else 'any'}"
        if not fresh and note.is_file() and note.read_text(encoding="utf-8") == wanted and time.time() - note.stat().st_mtime < KEEP_HOURS * 3600:
            return
        note.unlink(missing_ok=True)
        if not (self.src / ".git").exists():
            print("Downloading hermes-agent (once, about 400 MB)...", file=sys.stderr)
            done = run(["git", "clone", "--quiet", "--filter=blob:none", "--no-checkout", REPO, self.src], timeout=3600)
            if done.returncode:
                raise Blocked(f"could not download hermes-agent: {tail(done)}")
        git("fetch", "--quiet", "origin", against or "main", cwd=self.src)
        if against is None and sdk and not git("ls-tree", "FETCH_HEAD", "hermes_sdk", cwd=self.src):
            git("fetch", "--quiet", "origin", SDK_PREVIEW, cwd=self.src)
        git("checkout", "--quiet", "--force", "--detach", "FETCH_HEAD", cwd=self.src)
        git("clean", "--quiet", "-ffdx", cwd=self.src)  # leftovers of the last version would be importable
        note.write_text(wanted, encoding="utf-8")
        self.updated = True

    def environment(self):
        """What Hermes' CI does in .github/actions/setup-pm, for Python only."""
        setup = self.src / "scripts" / "ci" / "setup_toolchain.py"
        if not setup.is_file():
            raise Blocked("this Hermes has no scripts/ci/setup_toolchain.py; update this skill")
        home, notes = self.cache / "home", self.cache / "ci-files"
        shutil.rmtree(notes, ignore_errors=True)
        for folder in (home, notes, self.cache / "user"):
            folder.mkdir(parents=True, exist_ok=True)
        base = {name: value for name in KEPT if (value := os.getenv(name))}
        user = str(self.cache / "user")
        base.update(HOME=user, USERPROFILE=user, APPDATA=user, LOCALAPPDATA=user, GITHUB_WORKSPACE=str(self.src), GIT_TERMINAL_PROMPT="0", PYTHONDONTWRITEBYTECODE="1")
        for name in ("OUTPUT", "ENV", "PATH"):
            (notes / name).touch()
            base[f"GITHUB_{name}"] = str(notes / name)
        python = sys.executable
        for phase in (["prepare"], ["install"], ["dependencies", "--extras", "[]"]):
            print(f"Setting up Hermes: {phase[0]}...", file=sys.stderr)
            done = run([python, "-S", setup, phase[0], "--toolchain", "python", "--home", home, *phase[1:]], cwd=self.src, env=base, timeout=1800)
            if done.returncode:
                raise Blocked(f"setting up Hermes failed at '{phase[0]}': {tail(done, 600)}")
            values = dict(line.split("=", 1) for line in (notes / "ENV").read_text(encoding="utf-8").splitlines() if "=" in line)
            python = values.get("HERMES_PYTHON", python)
        folders = (notes / "PATH").read_text(encoding="utf-8").splitlines()
        return {**base, **values, "PATH": os.pathsep.join([*reversed(folders), base.get("PATH", "")])}

    def tidy(self):
        """Delete what earlier runs left behind: Hermes keeps unused packages for a day, and every plugin with its own packages adds some.
        Call it only right after environment(), because it also deletes a package set that this run has moved away from."""
        steps = [("-c", "from hermes_cli.runtime_state import collect_generations; from pm.paths import repo_root; collect_generations(repo_root(), min_age_seconds=0)")]
        if self.updated:
            steps.append(("-m", "pm.cli", "gc"))
        failed = [tail(done, 200) for done in (self.python(*step) for step in steps) if done.returncode]
        if failed:  # the checks are not affected, only the disk space
            print(f"Old files in {self.cache} could not be deleted: {'; '.join(failed)}", file=sys.stderr)
        return not failed

    def python(self, *args, timeout=900, **extra):
        return run([self.env["HERMES_PYTHON"], *args], cwd=self.src, env={**self.env, **extra}, timeout=timeout)

    def cli(self, *args, timeout=900):
        return self.python("-m", "hermes_cli.main", *args, timeout=timeout)

    def read(self, path):
        """A YAML or TOML file as plain data, read by the parsers Hermes uses."""
        done = self.python("-c", "import json, sys, tomllib, hermes_yaml; text = open(sys.argv[1], encoding='utf-8-sig').read(); "
                           "print(json.dumps(tomllib.loads(text) if sys.argv[1].endswith('.toml') else hermes_yaml.safe_load(text), default=str))", path)
        try:
            data = json.loads(done.stdout)
        except ValueError as exc:
            raise Blocked(f"{path.name} cannot be read: {tail(done)}") from exc
        return data if isinstance(data, dict) else {}

    def sdk_release(self):
        """The first release that has hermes_sdk, or "" while none has."""
        added = git("log", "--diff-filter=A", "--format=%H", "--", "hermes_sdk/__init__.py", cwd=self.src).splitlines()
        tags = git("tag", "--contains", added[-1], "--sort=version:refname", cwd=self.src).splitlines() if added else []
        return next((tag.lstrip("v") for tag in tags if re.fullmatch(r"v?\d{1,3}\.\d+\.\d+", tag)), "")

    def describe(self):
        kind = "with the Python SDK" if self.has_sdk else "without the Python SDK"
        return f"hermes-agent {self.commit[:12]} ({git('log', '-1', '--format=%cs', cwd=self.src)}), {kind}"


# ------------------------------------------------------------------------------------------------- results


class Results:
    def __init__(self):
        self.rows, self.host_ready = [], True

    def add(self, status, name, detail="", fix=""):
        self.rows.append({"status": status, "check": name, "detail": str(detail).strip(), "fix": fix})

    def attempt(self, name, check):
        try:
            check()
        except Blocked as exc:
            self.add("NOT RUN", name, exc)

    def rename(self, copy, plugin):
        """Say the real folder instead of the temporary copy."""
        for row in self.rows:
            for spelled in (os.path.realpath(copy), str(copy)):
                row["detail"] = row["detail"].replace(spelled, str(plugin))

    def verdict(self):
        found = {row["status"] for row in self.rows}
        # A run that passed nothing has shown nothing.
        return ("NOT READY", 1) if "FAIL" in found else ("NOT CHECKED", 3) if "NOT RUN" in found or "PASS" not in found else ("READY", 0)


# Where references/gates.md explains each check.
FIXES = {"manifest fields": "manifest", "requires_hermes": "requires-hermes", "config schema": "manifest", "requires_env": "manifest", "oauth": "manifest", "loadable": "manifest",
         "python dependencies": "dependencies", "capability probe": "capability-probe", "declared tools": "declared-lists", "declared hooks": "declared-lists",
         "declared middleware": "declared-lists", "Python SDK": "python-sdk", "built-in tool collisions": "tool-names", "security scan": "security-scan",
         "no core override": "no-core-override", "desktop surface": "desktop-surface"}
ORDER = ("FAIL", "NOT RUN", "REVIEW")


def validate(hermes, plugin, results, sdk):
    """`hermes plugins validate`, with the options catalog CI uses."""
    options = ["--json", "--install-deps"] + (["--require-sdk"] if sdk == "required" else [])
    done = hermes.cli("plugins", "validate", *options, plugin, timeout=1200)
    try:
        report = json.loads(done.stdout[done.stdout.rindex("\n{") if "\n{" in done.stdout else done.stdout.index("{"):])
        checks = report["checks"]
    except (ValueError, KeyError) as exc:
        raise Blocked(f"hermes plugins validate gave no report: {tail(done)}") from exc
    if "dependency preparation failed" in done.stderr:
        results.add("FAIL", "dependency install", done.stderr.partition("dependency preparation failed:")[2], "dependencies")
    for check in checks:
        results.add("PASS" if check["ok"] else "FAIL", check["name"], check.get("detail", ""), "" if check["ok"] else FIXES.get(check["name"], ""))
    for warning in report.get("warnings", []):
        results.add("REVIEW", "warning", warning, "security-scan" if "security scan" in warning else "")
    isolation = report.get("isolation") or {}
    results.host_ready = bool(isolation.get("host_ready", True))
    if not results.host_ready:
        results.add("REVIEW", "isolation", "runs in_process only: " + "; ".join(isolation.get("reasons", [])), "both-hosting-modes")


FILE_GATES = """
import fnmatch, importlib.util, json, os, pathlib, re, subprocess, sys
root, plugin, script, scanner = sys.argv[1:]
spec = importlib.util.spec_from_file_location("catalog_gate", script)
gate = importlib.util.module_from_spec(spec); spec.loader.exec_module(gate)
rows = []
def report(name, problem): rows.append([name, "FAIL" if problem else "PASS", problem or ""])
link = gate.escaping_symlink(root)
report("symlinks", link and f"{link[len(root) + 1:]} points outside the repository")
# The gate itself calls grep and xargs, which differ outside Linux. These are its own patterns.
scripts = [p for p in pathlib.Path(plugin).rglob("*") if p.is_file() and ".git" not in p.parts and any(fnmatch.fnmatch(p.name, g) for g in gate._SCRIPT_GLOBS)]
found = [str(p) for p in scripts if gate._file_fetches_github(str(p)) and re.search(gate._SELF_UPDATE_WRITE, p.read_text(encoding="utf-8-sig", errors="replace"))]
report("no self-updater", found and "fetches from GitHub and writes files: " + ", ".join(found))
scan = subprocess.run([sys.executable, scanner, plugin], capture_output=True, text=True, encoding="utf-8", errors="replace")
report("readable files only", scan.returncode and (scan.stdout.strip() or scan.stderr.strip()[-300:]))
print(json.dumps(rows))
"""


def file_gates(hermes, root, plugin, results):
    """The three checks catalog CI adds around `hermes plugins validate`, with its own rules."""
    scripts = hermes.src / "scripts"
    done = hermes.python("-c", FILE_GATES, os.path.realpath(root), os.path.realpath(plugin), scripts / "ci" / "catalog_validate_pinned_entries.py", scripts / "scan_plugin_payloads.py")
    try:
        rows = json.loads(done.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError) as exc:
        raise Blocked(f"catalog CI's file checks could not run: {tail(done)}") from exc
    for name, status, detail in rows:
        results.add(status, name, detail, "" if status == "PASS" else {"symlinks": "symlinks", "no self-updater": "no-self-updater"}.get(name, "readable-files"))


def prepared(hermes):
    """The interpreter and variables of the environment --install-deps just built, with the plugin's own packages in it."""
    probe = hermes.python("-c", "import json; from pm import paths; from pm.environments import activation_environment as a, project_python as p, selected_venv as s, venv_command as c\n"
                          "r = paths.repo_root(); print(json.dumps([c(r, s(r)), a(r)] if p(r).is_file() else None))")
    try:
        command, env = json.loads(probe.stdout.strip().splitlines()[-1]) or ([hermes.env["HERMES_PYTHON"]], {})
    except (ValueError, IndexError) as exc:
        raise Blocked(f"could not find the prepared environment: {tail(probe)}") from exc
    return command, {**hermes.env, **env, "PATH": hermes.env["PATH"], "PYTHONPATH": str(hermes.src)}


LOAD = """
import json, logging, pathlib, shutil, sys
plugin, mode, home = pathlib.Path(sys.argv[1]), sys.argv[2], pathlib.Path(sys.argv[3])
said = []
class Keep(logging.Handler):
    def emit(self, record):
        said.append(record.getMessage() + (f": {record.exc_info[1]}" if record.exc_info and record.exc_info[1] else ""))
logging.getLogger().addHandler(Keep(logging.WARNING))
import hermes_yaml, providers
manifest = next(plugin / n for n in ("plugin.yaml", "plugin.yml") if (plugin / n).is_file())
data = hermes_yaml.safe_load(manifest.read_text(encoding="utf-8-sig"))
name, companions = str(data.get("name") or plugin.name), data.get("provides_model_providers") or []
before = {p.name: p for p in providers.list_providers()}
shutil.copytree(plugin, home / "plugins" / name)
(home / "config.yaml").write_text(hermes_yaml.safe_dump({"plugins": {"enabled": [name], "isolation": mode}, "memory": {"provider": name}}))
from hermes_cli import plugins
plugins.discover_plugins(force=True)
manager = plugins.get_plugin_manager()
found = [p for p in manager._plugins.values() if p.manifest.name == name]
kind = found[0].manifest.kind if found else ""
error, unchecked = (found[0].error or "") if found else "Hermes did not find the plugin", ""
if kind == "exclusive":  # memory, cron and computer-use providers load on their own path, once selected
    from plugins import computer_use, cron_providers, memory
    paths = ((memory.find_provider_dir, memory.load_memory_provider), (cron_providers.find_provider_dir, cron_providers.load_cron_scheduler),
             (computer_use.find_provider_dir, computer_use.load_computer_use_provider))
    load = next((load for find, load in paths if find(name) is not None), None)
    if load is None:
        error, unchecked = "", "this kind of provider loads only when selected in Hermes; try it by hand"
    else:
        error = "" if load(name) is not None else "; ".join(said[-3:]) or "Hermes could not load the provider"
if kind == "model-provider" or companions:  # providers/ loads these, not the plugin manager
    providers.refresh_bound_home()
    failed, new = providers.plugin_load_errors(), [p for p in providers.list_providers() if before.get(p.name) is not p]
    if failed or len(new) < max(1, len(companions)):
        error = "; ".join(filter(None, [error, *failed.values()])) or "a model-provider package registered no provider"
print("LOAD " + json.dumps([error, unchecked]))
sys.stdout.flush()
manager.unload()
host = manager._running_plugin_host()
if host: host.shutdown()
"""


def real_load(hermes, plugin, results):
    """Load it as a user's Hermes would. CI never does: it does not run @plugin.setup or the plugin host."""
    command, env = prepared(hermes)
    for mode in ("in_process", "host"):
        with tempfile.TemporaryDirectory(prefix="preflight-home-", ignore_cleanup_errors=True) as home:
            done = run([*command, "-c", LOAD, plugin, mode, home], cwd=hermes.src, timeout=300, env={**env, "HERMES_HOME": home})
        line = next((item for item in done.stdout.splitlines() if item.startswith("LOAD ")), None)
        if line is None:
            raise Blocked(f"the load test did not finish in {mode} mode: {tail(done)}")
        error, unchecked = json.loads(line[5:])
        # Some plugins can only run in_process, computer-use drivers for one. That is a fact to disclose, not a fault.
        excused = mode == "host" and (not results.host_ready or "runs only in-process" in error)
        status = "NOT RUN" if unchecked else "PASS" if not error else "REVIEW" if excused else "FAIL"
        results.add(status, f"real load ({mode})", error or unchecked, "" if status == "PASS" else "both-hosting-modes")


def own_tests(hermes, plugin, results):
    """The plugin's pytest suite, with hermes_sdk and the plugin's packages importable."""
    folder = next((plugin / name for name in ("tests", "test") if any((plugin / name).rglob("test_*.py"))), None)
    if folder is None:
        results.add("REVIEW", "tests", "no pytest files in tests/", "tests")
        return
    command, env = prepared(hermes)
    done = run(["uv", "run", "--no-project", "--python", command[0], "--with", "pytest>=8,<10", "python", "-m", "pytest", "-q", "-p", "no:cacheprovider", folder],
               cwd=plugin, env=env)
    last = next((line for line in reversed(done.stdout.strip().splitlines()) if line.strip()), "")
    if done.returncode in (0, 1):
        results.add("PASS" if done.returncode == 0 else "FAIL", "the plugin's tests", last if done.returncode == 0 else done.stdout[-1500:], "" if done.returncode == 0 else "tests")
    else:
        results.add("REVIEW", "the plugin's tests", f"did not start here, so run them your own way: {tail(done, 300)}", "tests")


# ------------------------------------------------------------------------------------------------- the plugin


def in_git(folder, new=False):
    """The files below a folder that git ships, with new=True also those it would add. None without git, or where the repository around it ignores the folder."""
    options = ("--cached", "--others", "--exclude-standard") if new else ()
    return [name for name in git("ls-files", "-z", *options, cwd=folder, needed=False).split("\0") if name]


def export(plugin, target):
    """Copy what git would ship: the tracked files of the repository, and new ones in the plugin's own folder. Without git, everything but caches."""
    own = in_git(plugin, new=True)
    if not own:
        shutil.copytree(plugin, target, symlinks=True, dirs_exist_ok=True, ignore=lambda folder, names: NOT_SHIPPED.intersection(names))
        return target
    if ignored := [name for name in ("plugin.yaml", "plugin.yml", "plugin.json", "__init__.py") if (plugin / name).is_file() and name not in own]:
        raise Blocked(f"git ignores {' and '.join(ignored)}, so nobody else would get it. Change .gitignore first")
    root = Path(git("rev-parse", "--show-toplevel", cwd=plugin))
    copy = target / git("rev-parse", "--show-prefix", cwd=plugin)  # not relpath: git may spell a temporary folder differently
    for path, source in ({target / name: root / name for name in in_git(root)} | {copy / name: plugin / name for name in own}).items():
        if source.is_symlink() or source.is_file():
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, path, follow_symlinks=False)
    return copy


def uncommitted(plugin):
    if not in_git(plugin, new=True):
        return "git does not track this folder"
    return "there are uncommitted changes" if git("status", "--porcelain", ".", cwd=plugin) else ""


def uses_sdk(plugin):
    """Whether __init__.py offers `plugin`, made there or imported from one of its own files, instead of `register`."""
    try:
        body = ast.parse((plugin / "__init__.py").read_text(encoding="utf-8-sig", errors="replace")).body
    except (OSError, SyntaxError, ValueError):
        return False
    names = {alias.asname or alias.name for node in body if isinstance(node, ast.ImportFrom) for alias in node.names}
    names |= {target.id for node in body if isinstance(node, ast.Assign) for target in node.targets if isinstance(target, ast.Name)}
    names |= {node.name for node in body if isinstance(node, (ast.FunctionDef, ast.ClassDef))}
    own = (path for path in plugin.rglob("*.py") if not {*NOT_SHIPPED, "tests", "test"}.intersection(path.relative_to(plugin).parts))
    return "plugin" in names and "register" not in names and any(
        re.search(r"^\s*(?:from|import)\s+hermes_sdk\b", path.read_text(encoding="utf-8-sig", errors="replace"), re.M) for path in own)


def version(text):
    return tuple(int(part) for part in re.findall(r"\d+", text)[:3])


def oldest_hermes(hermes, manifest, on_sdk, results):
    """Rule 14: requires_hermes has to be true, and an SDK plugin cannot run on a Hermes without the SDK."""
    spec = str(manifest.get("requires_hermes") or "")
    floor = re.search(r">=\s*v?(\d[\d.]*)", spec)
    if not on_sdk:
        if not spec:
            results.add("REVIEW", "rule 14", "plugin.yaml has no requires_hermes, so older Hermes versions will try to load it", "requires-hermes")
        return
    first = hermes.sdk_release()
    if not first:
        results.add("REVIEW", "rule 14", "no Hermes release has hermes_sdk yet. Hold the catalog entry until one does, then set requires_hermes to that release", "requires-hermes")
    elif not floor or version(floor[1]) < version(first):
        results.add("REVIEW", "rule 14", f"hermes_sdk first shipped in {first}; set requires_hermes to \">={first}\" or newer", "requires-hermes")


def hints(hermes, plugin, results, on_sdk):
    """What reviewers check by hand and no gate reports. Cues to read, not verdicts."""
    text = {p.relative_to(plugin).as_posix(): p.read_text(encoding="utf-8-sig", errors="replace") for p in sorted(plugin.rglob("*"))
            if p.is_file() and p.suffix in {".py", ".toml", ".yaml", ".yml", ".md"} and not {"tests", "test"}.intersection(p.relative_to(plugin).parts)}
    manifest = next((hermes.read(plugin / name) for name in ("plugin.yaml", "plugin.yml") if name in text), {})
    if manifest:
        oldest_hermes(hermes, manifest, on_sdk, results)
    project = hermes.read(plugin / "pyproject.toml").get("project") or {} if "pyproject.toml" in text else {}
    for spec in project.get("dependencies") or manifest.get("python_dependencies") or []:
        wanted = str(spec).partition(";")[0]  # what follows is a condition, such as sys_platform == "darwin"
        if "==" in wanted:
            results.add("REVIEW", "rule 10", f"{spec!r} is an exact pin; it stops the plugin installing once Hermes moves that package", "dependencies")
        elif not re.search(r"<|~=", wanted):
            results.add("REVIEW", "rule 10", f"{spec!r} has no upper bound; reviewers ask for one", "dependencies")
    secret = re.compile(r"""(?:getenv\(|environ(?:\.get\(|\[))\s*["']([A-Z][A-Z0-9_]*(?:KEY|TOKEN|SECRET|PASSWORD)[A-Z0-9_]*)["']""")
    updater = re.compile(r"""\bgit["']?[ ,]+["']?(?:pull|fetch|reset)\b|releases/(?:latest|download)|raw\.githubusercontent\.com""")
    for name, source in text.items():
        if name.endswith(".py"):
            for found in sorted(set(secret.findall(source))):
                results.add("REVIEW", "rule 11", f"{name} reads {found} straight from the environment, where it can be another profile's key", "credentials")
            if updater.search(source):
                results.add("REVIEW", "rule 3", f"{name} fetches code from GitHub; a listed plugin must never update itself", "no-self-updater")
    readme = next((text[n] for n in text if n.lower() == "readme.md"), None)
    if readme is None:
        results.add("REVIEW", "rule 13", "no README.md; the catalog page shows it and rule 13 wants the disclosures in it", "disclosure")
    elif not re.search(r"^#+ .*(disclos|privacy|network|permission|what it (does|accesses|can))", readme, re.M | re.I):
        results.add("REVIEW", "rule 13", "README.md has no section saying what the plugin reads, sends, stores and runs", "disclosure")
    for name, source in text.items():
        if name.endswith(".py") and "data_dir" in source and "mkdir" not in source and "hermes_sdk" in source:
            results.add("REVIEW", "data folder", f"{name} uses data_dir but never creates it; the SDK does not", "data-folder")


# ------------------------------------------------------------------------------------------------- the two runs


def check_folder(args, results):
    plugin = args.plugin.resolve()
    if not any((plugin / name).is_file() for name in ("plugin.yaml", "plugin.yml", "plugin.json")):
        raise Blocked(f"{plugin} has no plugin.yaml")
    new = (plugin / "__init__.py").is_file() and not args.listed
    hermes = Hermes(args.cache, args.hermes_src, args.against, sdk=new or uses_sdk(plugin), fresh=args.fresh)
    print(f"Checked against {hermes.describe()}")
    check_plugin(hermes, plugin, results, listed=args.listed, write_manifest=args.write_manifest)


def check_plugin(hermes, plugin, results, *, listed=False, write_manifest=False):
    """Every check for one plugin folder."""
    python, on_sdk = (plugin / "__init__.py").is_file(), uses_sdk(plugin)
    if write_manifest:
        if not (hermes.has_sdk and on_sdk):
            raise Blocked("--write-manifest needs a plugin that uses hermes_sdk")
        done = hermes.cli("plugins", "manifest", plugin)
        if done.returncode and "No module named" in done.stdout + done.stderr:  # perhaps a package of its own that is not installed yet
            hermes.cli("plugins", "validate", "--json", "--install-deps", plugin, timeout=1200)
            done = hermes.cli("plugins", "manifest", plugin)
        results.add("FAIL" if done.returncode else "PASS", "manifest written", tail(done), "declared-lists" if done.returncode else "")
    required = python and (on_sdk or not listed)
    with tempfile.TemporaryDirectory(prefix="preflight-", ignore_cleanup_errors=True) as scratch:
        root = Path(scratch) / "repo"
        copy = export(plugin, root)
        if required and not hermes.has_sdk:
            results.add("NOT RUN", "Python SDK", "this Hermes has no SDK, and new Python plugins must use it", "python-sdk")
        results.attempt("catalog file checks", lambda: file_gates(hermes, root, copy, results))  # first: imports can leave caches behind
        results.attempt("hermes plugins validate", lambda: validate(hermes, copy, results, "required" if required and hermes.has_sdk else "off"))
        if on_sdk and hermes.has_sdk:
            done = hermes.cli("plugins", "manifest", copy, "--check")
            results.add("FAIL" if done.returncode else "PASS", "manifest is current", tail(done), "declared-lists" if done.returncode else "")
        if python:
            results.attempt("real load", lambda: real_load(hermes, copy, results))
            results.attempt("the plugin's tests", lambda: own_tests(hermes, copy, results))
        hints(hermes, copy, results, on_sdk)
        results.rename(copy, plugin)
    if (reason := uncommitted(plugin)):
        results.add("REVIEW", "commit", f"{reason}; the catalog pins a pushed commit")


def matches(entry, manifest, results):
    """Rules 6 and 14: the entry describes the plugin.yaml at the pinned commit."""
    for key in ("version", "requires_hermes"):
        ours, theirs = str(entry.get(key) or ""), str(manifest.get(key) or "")
        if ours != theirs:
            results.add("REVIEW", "rule 14", f"{key} is {ours!r} in the entry and {theirs!r} in plugin.yaml", "catalog-entry")
    listed = entry.get("capabilities") or {}
    for key in ("provides_tools", "provides_hooks", "provides_middleware", "requires_env"):
        ours = sorted(listed.get(key) or [])
        theirs = sorted(item.get("name", "") if isinstance(item, dict) else str(item) for item in manifest.get(key) or [])
        if ours != theirs:
            results.add("FAIL", "rule 6", f"capabilities.{key} is {ours} in the entry and {theirs} in plugin.yaml", "catalog-entry")


def check_entry(args, results):
    path = args.entry.resolve()
    if not path.is_file():
        raise Blocked(f"{path} does not exist")
    hermes = Hermes(args.cache, args.hermes_src, args.against, sdk=not args.listed, fresh=True)
    print(f"Checked against {hermes.describe()}")
    check_pinned(hermes, path, results, listed=args.listed)


def check_pinned(hermes, path, results, *, listed=False):
    """The entry itself, then every check for the commit it points at."""
    done = hermes.python("scripts/validate_plugin_catalog.py", path)
    results.add("FAIL" if done.returncode else "PASS", "catalog entry", tail(done), "catalog-entry" if done.returncode else "")
    if done.returncode:
        return
    entry = hermes.read(path)
    if entry.get("tier", "community") != "community" or entry.get("default") or entry.get("reviewed_scan_findings"):
        results.add("REVIEW", "catalog entry", "tier official or verified, default and reviewed_scan_findings are set by Hermes maintainers only", "catalog-entry")
    with tempfile.TemporaryDirectory(prefix="preflight-", ignore_cleanup_errors=True) as scratch:
        clone = Path(scratch) / "repo"
        fetched = run(["git", "clone", "--quiet", entry["repo"], clone], env=hermes.env)
        if fetched.returncode or run(["git", "checkout", "--quiet", "--detach", entry["sha"]], cwd=clone, env=hermes.env).returncode:
            results.add("FAIL", "pinned commit", f"{entry['sha']} cannot be fetched from {entry['repo']}. Is it pushed, and is the repository public?", "pinned-commit")
            return
        results.add("PASS", "pinned commit")
        plugin = clone / (entry.get("subdir") or "")
        if not plugin.is_dir():
            results.add("FAIL", "pinned commit", f"there is no folder {entry['subdir']} at this commit", "pinned-commit")
            return
        manifest = next((plugin / name for name in ("plugin.yaml", "plugin.yml") if (plugin / name).is_file()), None)
        if manifest:
            matches(entry, hermes.read(manifest), results)
        check_plugin(hermes, plugin, results, listed=listed)
    if not sys.platform.startswith("linux"):
        return  # CI's own script needs Linux. Everything it checks has just run above.
    script = hermes.src / "scripts" / "ci" / "catalog_validate_pinned_entries.py"
    strict = [] if listed else [flag for flag in ("--require-sdk-for-added",) if flag in script.read_text(encoding="utf-8")]
    done = hermes.python("-I", script, *strict, CHANGED_FILES=str(path), timeout=2400)
    problems = [*re.findall(r"^::error[^:]*::(.*)$", done.stdout, re.M), *re.findall(r"^\s*(\u2717 .*)$", done.stdout, re.M)]
    results.add("FAIL" if done.returncode else "PASS", "catalog CI's own script", ("; ".join(problems) or tail(done)) if done.returncode else "", "pinned-commit" if done.returncode else "")


def printable():
    """Print characters the terminal cannot show as "?" instead of failing."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")


def main():
    printable()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("plugin", type=Path, nargs="?", help="folder with plugin.yaml")
    parser.add_argument("--entry", type=Path, help="check a catalog entry at its pinned commit instead")
    parser.add_argument("--write-manifest", action="store_true", help="first update provides_tools, provides_hooks and provides_middleware in plugin.yaml")
    parser.add_argument("--listed", action="store_true", help="the plugin is already in the catalog, so it may stay on register(ctx)")
    parser.add_argument("--against", metavar="REF", help="hermes-agent branch, tag or commit (default: main, or the SDK preview while main has no SDK)")
    parser.add_argument("--fresh", action="store_true", help=f"fetch the newest Hermes now, instead of keeping one version for {KEEP_HOURS} hours")
    parser.add_argument("--hermes-src", type=Path, metavar="DIR", help="use this hermes-agent checkout as it is")
    parser.add_argument("--cache", type=Path, default=CACHE, metavar="DIR", help=f"private folder, about 2 GB (default: {CACHE})")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    if (args.plugin is None) == (args.entry is None):
        parser.error("give either a plugin folder or --entry")
    args.cache = args.cache.expanduser().resolve()
    args.hermes_src = args.hermes_src.expanduser().resolve() if args.hermes_src else None
    results = Results()
    shown = sys.stdout
    if args.json:
        sys.stdout = sys.stderr
    try:
        (check_entry if args.entry else check_folder)(args, results)
    except Blocked as exc:
        results.add("NOT RUN", "set-up", exc)
    word, code = results.verdict()
    sys.stdout = shown
    if args.json:
        print(json.dumps({"verdict": word, "results": results.rows}, indent=2))
        return code
    for status in ORDER:
        for row in (r for r in results.rows if r["status"] == status):
            print(f"\n{status}  {row['check']}" + (f"\n    {row['detail']}" if row["detail"] else ""))
            if row["fix"]:
                print(f"    How to fix: references/gates.md#{row['fix']}")
    passed = [row["check"] for row in results.rows if row["status"] == "PASS"]
    count = {status: sum(row["status"] == status for row in results.rows) for status in ORDER}
    print(f"\nPassed ({len(passed)}): {', '.join(passed)}")
    print(f"\n{word}: {count['FAIL']} failed, {count['NOT RUN']} not run, {count['REVIEW']} to read before you submit")
    return code


if __name__ == "__main__":
    sys.exit(main())
