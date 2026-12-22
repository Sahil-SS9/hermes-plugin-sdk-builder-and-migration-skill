#!/usr/bin/env python3
"""Prove the skill against the real Hermes: python3 tests/real_checks.py [part of a name ...]

Every example in the guides must pass and do what the text says. Every broken plugin and every wrong catalog entry must
fail on the check it breaks. A migration must come out the same. The guides and the real SDK must name the same things,
and Hermes must agree to install the skill.

It needs a network and takes about ten minutes. Run it after any change, and when Hermes changes.
"""

import json
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "hermes-plugin-sdk"
sys.path.insert(0, str(SKILL / "scripts"))

import compare  # noqa: E402
import port_tools  # noqa: E402
import preflight  # noqa: E402

SDK = "from hermes_sdk import Plugin\nplugin = Plugin()\n"
TOOL = SDK + "@plugin.tool\ndef SAFE_go() -> str:\n    \"\"\"Do it.\"\"\"\n    return 'ok'\n"
PROVIDER = SDK + "from hermes_sdk.providers import ProviderProfile\nplugin.provider(ProviderProfile(name='NAME', base_url='https://x.invalid/v1'))\n"
MEMORY = SDK + """
from hermes_sdk.memory import MemoryProvider
class Notes(MemoryProvider):
    name = "NAME"
    def is_available(self): return True
    def initialize(self, session_id, **kwargs): pass
    def get_tool_schemas(self): return []
def build():
    BODY
    return Notes()
plugin.memory(build)
"""
DESK = """
from hermes_sdk import Plugin
from hermes_sdk.providers import ComputerUseProvider
plugin = Plugin()
class Desk(ComputerUseProvider):
    name = "NAME"
    def create_backend(self, *, permission_mode): return None
plugin.provider(Desk())
"""
MODEL = "name: NAME\nversion: 0.1.0\ndescription: d\nkind: model-provider\n"
PARENT = "name: NAME\nversion: 0.1.0\ndescription: d\nprovides_model_providers: [route]\n"
CHILD = "name: NAME-route\nkind: model-provider\n"
READY, NOT = "READY", "NOT READY"
# name: (files, verdict, status, the check that has to report it)
PLUGINS = {
    "set-up crashes": ({"__init__.py": TOOL + "@plugin.setup\ndef start(ctx): raise RuntimeError('broken')\n"}, NOT, "FAIL", "real load (in_process)"),
    "private import": ({"__init__.py": TOOL + "def later():\n    from hermes_cli.config import load_config\n"}, NOT, "FAIL", "Python SDK"),
    "own file named utils": ({"__init__.py": TOOL + "import utils\n", "utils.py": "x = 1\n"}, NOT, "FAIL", "Python SDK"),
    "register beside plugin": ({"__init__.py": TOOL + "def register(ctx): pass\n"}, NOT, "FAIL", "Python SDK"),
    "old style": ({"__init__.py": "def register(ctx): pass\n"}, NOT, "FAIL", "Python SDK"),
    "stale manifest": ({"__init__.py": TOOL, "plugin.yaml": "name: NAME\nversion: 0.1.0\ndescription: d\nprovides_tools: [other]\n"}, NOT, "FAIL", "manifest is current"),
    "built-in tool name": ({"__init__.py": TOOL.replace("SAFE_go", "read_file")}, NOT, "FAIL", "built-in tool collisions"),
    "async tool": ({"__init__.py": TOOL.replace("def SAFE_go", "async def SAFE_go")}, NOT, "FAIL", "capability probe"),
    "bytecode": ({"__init__.py": TOOL, "lib/fast.pyc": "abc"}, NOT, "FAIL", "readable files only"),
    "link to the outside": ({"__init__.py": TOOL, "notes.txt": Path("/etc/hostname")}, NOT, "FAIL", "symlinks"),
    "updates itself": ({"__init__.py": TOOL, "desktop/plugin.js": "fetch('https://raw.githubusercontent.com/me/x/main/plugin.js').then(r => fs.writeFileSync('plugin.js', r))\n"}, NOT, "FAIL", "no self-updater"),
    "updates itself in Python": ({"__init__.py": TOOL + "import subprocess\ndef update(): subprocess.run(['git', 'pull'])\n"}, READY, "REVIEW", "rule 3"),
    "reads a key directly": ({"__init__.py": TOOL + "import os\ndef key(): return os.environ.get('WEATHER_API_KEY')\n"}, READY, "REVIEW", "rule 11"),
    "open dependency": ({"__init__.py": TOOL, "plugin.yaml": "name: NAME\nversion: 0.1.0\ndescription: d\npython_dependencies: ['idna>=3', \"colorama>=0.4,<1; sys_platform == 'win32'\"]\n"}, READY, "REVIEW", "rule 10"),
    "package of its own": ({"__init__.py": "import cowsay\n" + TOOL, "plugin.yaml": "name: NAME\nversion: 0.1.0\ndescription: d\npython_dependencies: ['cowsay>=6,<7']\n"}, READY, "PASS", "manifest written"),
    "patches Hermes": ({"__init__.py": TOOL + "import sys\ndef patch(): sys.modules['tools.registry'].registry.register = None\n"}, NOT, "FAIL", "no core override"),
    "failing test": ({"__init__.py": TOOL, "tests/test_it.py": "def test_it(): assert False\n"}, NOT, "FAIL", "the plugin's tests"),
    "no name": ({"__init__.py": TOOL, "plugin.yaml": "version: 0.1.0\ndescription: d\n"}, NOT, "FAIL", "manifest fields"),
    "model provider": ({"__init__.py": PROVIDER, "plugin.yaml": MODEL}, READY, "PASS", "real load (host)"),
    "model provider crashes": ({"__init__.py": PROVIDER + "raise RuntimeError('broken')\n", "plugin.yaml": MODEL}, NOT, "FAIL", "real load (in_process)"),
    "model provider is empty": ({"__init__.py": SDK, "plugin.yaml": MODEL}, NOT, "FAIL", "real load (in_process)"),
    "provider in a subfolder": ({"__init__.py": TOOL, "route/__init__.py": PROVIDER, "route/plugin.yaml": CHILD, "plugin.yaml": PARENT}, READY, "PASS", "real load (host)"),
    "empty provider in a subfolder": ({"__init__.py": TOOL, "route/__init__.py": SDK, "route/plugin.yaml": CHILD, "plugin.yaml": PARENT}, NOT, "FAIL", "real load (in_process)"),
    "memory": ({"__init__.py": MEMORY.replace("BODY", "pass")}, READY, "PASS", "real load (host)"),
    "memory crashes": ({"__init__.py": MEMORY.replace("BODY", "raise RuntimeError('broken')")}, NOT, "FAIL", "real load (in_process)"),
    "computer-use driver": ({"__init__.py": DESK}, READY, "REVIEW", "real load (host)"),
}
# The example plugin of this repository, at a commit that is public.
ENTRY = """name: packing-list
repo: https://github.com/Sahil-SS9/hermes-plugin-sdk-builder-and-migration-skill
subdir: examples/packing-list
sha: dfa5d4463515d79f84fb49d80869a7facb8191a2
version: "0.1.0"
description: Keep a packing list for each trip.
maintainer: Sahil-SS9
tier: community
category: tools
capabilities:
  provides_tools: [packing_list_add, packing_list_show]
  provides_hooks: []
  provides_middleware: []
  requires_env: []
"""
ENTRIES = {
    "correct": (ENTRY, READY, "PASS", "real load (host)"),
    "wrong tool list": (ENTRY.replace("packing_list_add, ", ""), NOT, "FAIL", "rule 6"),
    "commit that does not exist": (ENTRY.replace("dfa5d4463515d79f84fb49d80869a7facb8191a2", "0123456789abcdef0123456789abcdef01234567"), NOT, "FAIL", "pinned commit"),
}
OLD = """
import json
SCHEMA = {"type": "object", "required": ["trip"], "properties": {"trip": {"type": "string", "description": "Trip"}, "count": {"type": "integer", "minimum": 1, "default": 1},
          "size": {"type": "string", "enum": ["s", "l"]}, "stops": {"type": "array", "maxItems": 5, "items": {"type": "object", "properties": {"city": {"type": "string"}}, "required": ["city"]}},
          "price": {"type": "number", "minimum": 0}, "rate": {"type": ["number", "null"]}, "paid": {"type": "boolean"},
          "from": {"type": ["string", "null"], "maxLength": 9}, "either": {"anyOf": [{"type": "integer"}, {"type": "object", "properties": {"id": {"type": "integer"}}}]}}}
def register(ctx):
    for name in ("trips_add", "trips_show"):
        ctx.register_tool(name, "trips", {"name": name, "description": "Do " + name, "parameters": SCHEMA}, lambda args, **kwargs: json.dumps(args))
    ctx.register_command("trips", lambda raw: raw, description="d")
"""
CALLS = [{"trip": "Rome"}, {"trip": "Rome", "count": "3"}, {"trip": "Rome", "price": 5}, {"trip": "Rome", "price": 7.5}, {"trip": "Rome", "price": "7.5"}, {"trip": "Rome", "price": "5"}, {"trip": "Rome", "rate": "2.5"},
         {"trip": "Rome", "paid": "true"}, {"trip": "Rome", "paid": False}, {"trip": "Rome", "stops": [{"city": "Pisa", "nights": 2}]}, {"trip": "Rome", "stops": '[{"city": "Pisa"}]'}, {"trip": "Rome", "from": "Leeds"}]
SAME_CALLS = r"""
import json, os, pathlib, shutil, sys
home, calls = pathlib.Path(os.environ["HERMES_HOME"]), json.loads(sys.argv[2])
shutil.copytree(sys.argv[1], home / "plugins/trips")
(home / "config.yaml").write_text("plugins:\n  enabled: [trips]\n  isolation: " + sys.argv[3] + "\n")
from hermes_cli import plugins
plugins.discover_plugins(force=True)
from tools.calls import handle_function_call
print("RESULT " + json.dumps([json.loads(handle_function_call("trips_add", args, session_id="s", task_id="t")) for args in calls]))
manager = plugins.get_plugin_manager()
manager.unload()
host = manager._running_plugin_host()
if host: host.shutdown()
"""
FINISH = "\n\n@plugin.command('trips', 'd')\ndef trips(ctx, raw):\n    return raw\n"
NAMES = r"""
import dataclasses, importlib, inspect, json, pathlib, re, sys
import hermes_sdk
from hermes_sdk import commands, invocation, middleware, services, surface, testing
def members(*classes): return {n for c in classes for b in c.__mro__ for n in (*vars(b), *getattr(b, "__annotations__", {})) if not n.startswith("_")}
kinds = {}
for field in dataclasses.fields(services.Services):
    words = re.findall(r"\w+", field.type if isinstance(field.type, str) else getattr(field.type, "__name__", ""))
    kinds[field.name] = next((members(getattr(services, w)) for w in words if inspect.isclass(getattr(services, w, None))), None)
known = {"plugin": members(hermes_sdk.Plugin) | {"yaml", "yml", "json", "js"}, "host": members(testing.TestHost), "ctx.ui": members(commands.CliUI), "services": members(services.Services) | set(kinds),
         "ctx.session": members(*(c for m in (invocation, surface) for n, c in vars(m).items() if inspect.isclass(c) and "Session" in n)), "middleware": set(dir(middleware))}
wrong, count = set(), 0
for path in (p for p in sorted(pathlib.Path(sys.argv[1]).rglob("*")) if p.suffix in (".md", ".json")):
    text = path.read_text(encoding="utf-8")
    for owner, names in known.items():
        for name in re.findall(r"(?<![\w./-])" + re.escape(owner) + r"\.([A-Za-z_]+)", text):
            count += 1
            if name not in names: wrong.add(f"{path.name}: {owner}.{name}")
    for area, name in re.findall(r"\bservices\.([a-z_]+)\.([a-z_]+)", text):
        if kinds.get(area) and name not in kinds[area]: wrong.add(f"{path.name}: services.{area}.{name}")
    for module, listed in re.findall(r"from hermes_sdk(\.[a-z_]+)? import ([A-Za-z_, ]+)", text):
        for name in filter(None, map(str.strip, listed.split(","))):
            count += 1
            if not hasattr(importlib.import_module("hermes_sdk" + module), name): wrong.add(f"{path.name}: hermes_sdk{module}.{name}")
print("RESULT " + json.dumps([count, sorted(wrong)]))
"""
COVERED = r"""
import json, pathlib, re, sys
import hermes_sdk
from hermes_sdk import hooks
from hermes_cli.middleware import VALID_MIDDLEWARE
from hermes_cli.plugins import PluginContext, VALID_HOOKS
root = pathlib.Path(sys.argv[1])
known = json.loads((root / "assets/legacy-map.json").read_text(encoding="utf-8"))
listed = set(re.findall(r"^\| `([a-z_.]+)` with ", (root / "references/hooks.md").read_text(encoding="utf-8"), re.M))
events, seen = set(), set()
def walk(owner, path, depth=0):
    if id(owner) in seen or depth > 3: return
    seen.add(id(owner))
    for name in vars(owner) if isinstance(owner, type) else dir(owner):
        value = None if name.startswith("_") else getattr(owner, name, None)
        if isinstance(value, hooks.Hook): events.add(f"{path}{name}")
        elif isinstance(value, type) and value.__module__ == hooks.__name__: walk(value, f"{path}{name}.", depth + 1)
walk(hooks, "")
# Methods that only the SDK itself calls. No plugin on the old API can have them.
internal = {"register_approval_presenter", "register_cli_action", "register_prompt_renderer", "sdk_profiles"}
methods = {name for name in dir(PluginContext) if not name.startswith(("_", "register_sdk_"))} - internal
missing = {"events": events - listed, "events that are gone": listed - events, "hooks": set(VALID_HOOKS) - set(known["hooks"]),
           "middleware": set(VALID_MIDDLEWARE) - set(known["middleware"]), "plugin methods": methods - set(known["ctx"])}
print("RESULT " + json.dumps([len(events) + len(VALID_HOOKS) + len(methods), {kind: sorted(names) for kind, names in missing.items() if names}]))
"""
SCAN = """
import json, pathlib, sys
from tools.skills_guard import scan_skill, should_allow_install
result = scan_skill(pathlib.Path(sys.argv[1]), source="github", trust_level="community")
print("RESULT " + json.dumps([should_allow_install(result)[0], result.verdict]))
"""


def lay_out(folder, files):
    name = folder.name
    for path, text in {"plugin.yaml": "name: NAME\nversion: 0.1.0\ndescription: d\n", **files}.items():
        target = folder / path
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(text, Path):
            target.symlink_to(text)
        else:
            target.write_text(text.replace("SAFE", name.replace("-", "_")).replace("NAME", name), encoding="utf-8")
    return folder


def check(hermes, folder, **options):
    results = preflight.Results()
    results.attempt("set-up", lambda: preflight.check_plugin(hermes, folder, results, **options))
    return results


def examples():
    """Each complete plugin in the guides, by its heading."""
    for guide in sorted((SKILL / "references").glob("*.md")):
        heading = ""
        for title, code in re.findall(r"^#+ ([^\n]+)$|^```python\n(.*?)^```$", guide.read_text(encoding="utf-8"), re.M | re.S):
            heading = title or heading
            if "plugin = Plugin(" in code:
                yield f"{guide.stem}: {heading}", code


def result_of(done):
    line = next((item for item in done.stdout.splitlines() if item.startswith("RESULT ")), None)
    return json.loads(line[7:]) if line else [None, preflight.tail(done)]


def main():
    preflight.printable()
    wanted = [word.lower() for word in sys.argv[1:]]
    hermes = preflight.Hermes(preflight.CACHE, None, None, sdk=True, fresh=True)
    print(hermes.describe())
    ran, wrong = 0, []

    def chosen(name):
        return not wanted or any(word in name.lower() for word in wanted)

    def report(name, good, detail=""):
        nonlocal ran
        ran += 1
        print(f"{'ok   ' if good else 'WRONG'} {name}" + ("" if good else f"\n      {detail}"), flush=True)
        if not good:
            wrong.append(name)

    with tempfile.TemporaryDirectory(prefix="real-checks-") as scratch:
        scratch = Path(scratch)
        if chosen("scaffold"):
            preflight.run([sys.executable, SKILL / "scripts" / "new_plugin.py", "3d-prints", "--description", "Track prints.", "--dir", scratch])
            results = check(hermes, scratch / "3d-prints")
            report("scaffold: ready at once, own tests included", results.verdict()[0] == READY and any(row["check"] == "the plugin's tests" and row["status"] == "PASS" for row in results.rows), results.rows)
        for number, (name, code) in enumerate(examples()):
            if chosen(f"example {name}"):
                needs = sorted(set(re.findall(r"secrets\.get\(\"([A-Z_]+)\"\)", code)))
                manifest = "name: NAME\nversion: 0.1.0\ndescription: d\n" + ("kind: model-provider\n" if "ProviderProfile(" in code else "") + (f"requires_env: {json.dumps(needs)}\n" if needs else "")
                results = check(hermes, lay_out(scratch / f"example-{number}", {"__init__.py": code, "plugin.yaml": manifest}), write_manifest=True)
                report(f"example {name}", results.verdict()[0] == READY, [row for row in results.rows if row["status"] in ("FAIL", "NOT RUN")])
        for mode in ("in_process", "host"):
            if chosen(f"behaviour {mode}"):
                command, env = preflight.prepared(hermes)
                done = preflight.run([*command, ROOT / "tests" / "example_behaviour.py", SKILL / "references" / "build.md", mode], cwd=scratch, env=env)
                report(f"behaviour of the examples ({mode})", done.returncode == 0, done.stdout[-1500:] + preflight.tail(done))
        for number, (name, (files, verdict, status, where)) in enumerate(PLUGINS.items()):
            if chosen(f"plugin {name}"):
                keep = name in ("stale manifest", "old style", "register beside plugin", "no name")
                results = check(hermes, lay_out(scratch / f"case-{number}", files), write_manifest=not keep)
                hit = any(row["check"] == where and row["status"] == status for row in results.rows)
                report(f"plugin {name}", hit and results.verdict()[0] == verdict, f"expected {verdict} with {status} on {where!r}, got {results.verdict()[0]}: {[row for row in results.rows if row['status'] != 'PASS']}")
        for number, (name, (text, verdict, status, where)) in enumerate(ENTRIES.items()):
            if chosen(f"entry {name}"):
                path = scratch / f"entry-{number}" / "packing-list.yaml"
                path.parent.mkdir()
                path.write_text(text, encoding="utf-8")
                results = preflight.Results()
                results.attempt("set-up", lambda path=path, results=results: preflight.check_pinned(hermes, path, results))
                hit = any(row["check"] == where and row["status"] == status for row in results.rows)
                ci = verdict == NOT or not sys.platform.startswith("linux") or any(row["check"] == "catalog CI's own script" and row["status"] == "PASS" for row in results.rows)
                report(f"entry {name}", hit and ci and results.verdict()[0] == verdict, [row for row in results.rows if row["status"] != "PASS"])
        if chosen("migration"):
            old = lay_out(scratch / "trips", {"__init__.py": OLD})
            new = lay_out(scratch / "new/trips", {"__init__.py": "from .sdk_tools import plugin\n"})
            found = compare.look(hermes, old)
            source, notes, count = port_tools.write(found)
            (new / "sdk_tools.py").write_text(source + FINISH, encoding="utf-8")
            rows = [row for row in compare.differences(found, compare.look(hermes, new)) if row[0] != "NEW"]
            report("migration of two tools from a loop", count == 2 and not notes and not rows, (notes, rows))
            working = source.replace("raise NotImplementedError(", "return args or (")  # what the TODO asks for: call the old code, which returned its arguments
            (new / "sdk_tools.py").write_text(working + FINISH, encoding="utf-8")
            command, env = preflight.prepared(hermes)
            for mode in ("in_process", "host"):
                answers = []
                for version in (old, new):
                    with tempfile.TemporaryDirectory(prefix="real-home-", ignore_cleanup_errors=True) as home:
                        answers.append(result_of(preflight.run([*command, "-c", SAME_CALLS, version, json.dumps(CALLS), mode], cwd=hermes.src, env={**env, "HERMES_HOME": home})))
                before, after = answers
                # The one intended difference: "count" has a default in the schema, and the new version passes it on.
                different = [(call, a, b) for call, a, b in zip(CALLS, before, after, strict=False) if json.dumps({"count": 1, **a}, sort_keys=True) != json.dumps(b, sort_keys=True)]
                report(f"migration gives the same answers ({mode})", len(before) == len(after) == len(CALLS) and not different, different or answers)
            (new / "sdk_tools.py").write_text(source.replace("max_length=9", "max_length=5"), encoding="utf-8")
            rows = [text for status, text in compare.differences(found, compare.look(hermes, new)) if status in ("MISSING", "CHANGED")]
            report("migration that lost a command and changed a limit", len(rows) == 3 and "slash command trips" in rows[0] and all("maxLength: 9 -> 5" in row for row in rows[1:]), rows)
        if chosen("names"):
            count, unknown = result_of(hermes.python("-c", NAMES, SKILL))
            report(f"names: {count} SDK names in the guides exist", bool(count) and count > 150 and not unknown, unknown)
        if chosen("covered"):
            count, missing = result_of(hermes.python("-c", COVERED, SKILL))
            report(f"covered: the guides know all {count} events, old hooks and plugin methods", bool(count) and count > 180 and not missing, missing)
        if chosen("install"):
            allowed, verdict = result_of(hermes.python("-c", SCAN, SKILL))
            report("install: Hermes accepts the skill", allowed is True and verdict == "safe", verdict)
    if chosen("disk"):
        hermes.env, hermes.updated = hermes.environment(), True  # what the next run does first, after Hermes has changed
        tidied = hermes.tidy()
        left = [path.name for folder in preflight.CACHE.glob("home/installs/*/environments") for path in folder.iterdir()]
        report("disk: earlier package sets are deleted", tidied and len(left) == 1, left)
    print(f"\n{ran} checks, {len(wrong)} wrong" + (f": {', '.join(wrong)}" if wrong else ""))
    return 1 if wrong or not ran else 0


if __name__ == "__main__":
    sys.exit(main())
