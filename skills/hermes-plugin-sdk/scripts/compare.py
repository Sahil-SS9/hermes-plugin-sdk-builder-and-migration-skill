#!/usr/bin/env python3
"""Compare two versions of a Hermes plugin, so a move to hermes_sdk loses nothing.

    python3 compare.py OLD_DIR NEW_DIR

It loads each version in the private Hermes that preflight.py sets up and compares what they register: tools
with their arguments, hooks, commands, skills, providers and settings. It does not run your tools, so also
try the main ones by hand. Get the old version with: git -C NEW_DIR worktree add OLD_DIR v1.2.0

Exit code 0: nothing missing or changed. 1: differences to fix or explain. 3: the two could not be compared.
"""

import argparse
import json
import sys
import tempfile
from pathlib import Path

from preflight import CACHE, Blocked, Hermes, export, prepared, printable, run, tail

DUMP = """
import argparse, json, pathlib, shutil, sys
plugin, home = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
import hermes_yaml, providers
manifest = next(plugin / n for n in ("plugin.yaml", "plugin.yml") if (plugin / n).is_file())
data = hermes_yaml.safe_load(manifest.read_text(encoding="utf-8-sig"))
name = str(data.get("name") or plugin.name)
before = {p.name: p for p in providers.list_providers()}
shutil.copytree(plugin, home / "plugins" / name)
(home / "config.yaml").write_text(hermes_yaml.safe_dump({"plugins": {"enabled": [name], "isolation": "in_process"}, "memory": {"provider": name}}))
from hermes_cli import plugins
plugins.discover_plugins(force=True)
manager = plugins.get_plugin_manager()
key, loaded = next(((k, p) for k, p in manager._plugins.items() if p.manifest.name == name), (name, None))
parts, problem = {}, "" if loaded else "Hermes did not find the plugin"
def put(kind, item, detail=None): parts.setdefault(kind, {})[str(item)] = detail
for entry in manager._ownership_ledger.get(key, []):
    if entry.kind not in ("on_unload", "background_task", "tool_override_policy", "tool", "cli_command"):
        put({"command": "slash command"}.get(entry.kind, entry.kind.replace("_", " ")), entry.key)
from tools.registry import registry
for tool in getattr(loaded, "tools_registered", None) or []:
    entry = registry.get_entry(tool)
    label = entry.description if entry.description != entry.schema.get("description") else ""
    put("tool", tool, {"toolset": entry.toolset, "parameters": entry.schema.get("parameters") or {}, "description": entry.schema.get("description") or "",
                       "summary": label or "", "emoji": entry.emoji or "", "requires_env": list(entry.requires_env or ()), "checked": entry.check_fn is not None, "is_async": bool(entry.is_async)})
def walk(parser, path):
    plain = [a for a in parser._actions if not isinstance(a, (argparse._HelpAction, argparse._SubParsersAction))]
    subs = [a for a in parser._actions if isinstance(a, argparse._SubParsersAction)]
    if plain or not subs: put("CLI command", path, {"options": {"/".join(a.option_strings) or a.dest: bool(a.required) for a in plain}})
    for action in subs:
        for sub, child in action.choices.items(): walk(child, f"{path} {sub}")
for command, entry in manager._cli_commands.items():
    if entry.get("plugin") in (name, key, None):
        parser = argparse.ArgumentParser(prog=command)
        try:
            entry["setup_fn"](parser)
            walk(parser, command)
        except Exception:  # its arguments cannot be listed, but the command is there
            put("CLI command", command, {"options": {}})
if loaded and loaded.manifest.kind == "exclusive":
    from plugins import memory
    provider = memory.load_memory_provider(name) if memory.find_provider_dir(name) else None
    if provider is not None:
        put("memory provider", provider.name)
        for schema in provider.get_tool_schemas(): put("memory tool", schema["name"], {"parameters": schema.get("parameters") or {}, "description": schema.get("description") or ""})
elif loaded and loaded.error: problem = loaded.error
providers.refresh_bound_home()
for p in providers.list_providers():
    if before.get(p.name) is not p: put("model provider", p.name, {"options": {f"alias {a}": False for a in p.aliases}})
for field in ("requires_env", "optional_env"):
    for item in data.get(field) or []: put("secret", item.get("name") if isinstance(item, dict) else item)
for setting in data.get("config_schema") or {}: put("setting", setting)
print("DUMP " + json.dumps(default=str, obj={"name": name, "version": str(data.get("version") or "?"), "parts": parts, "problem": str(problem or "")}))
"""


def look(hermes, plugin):
    with tempfile.TemporaryDirectory(prefix="compare-", ignore_cleanup_errors=True) as scratch:
        copy = export(plugin, Path(scratch) / "repo")
        hermes.cli("plugins", "validate", "--json", "--install-deps", copy, timeout=1200)  # installs the plugin's own packages
        command, env = prepared(hermes)
        home = Path(scratch) / "home"
        home.mkdir()
        done = run([*command, "-c", DUMP, copy, home], cwd=hermes.src, env={**env, "HERMES_HOME": str(home)}, timeout=300)
    line = next((item for item in done.stdout.splitlines() if item.startswith("DUMP ")), None)
    if line is None:
        raise Blocked(f"{plugin} could not be loaded: {tail(done)}")
    found = json.loads(line[5:])
    if found["problem"]:
        raise Blocked(f"{plugin} does not load: {found['problem']}")
    return found


COMPARED = ("type", "enum", "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "multipleOf", "minLength", "maxLength", "minItems", "maxItems", "pattern")


def resolved(schema, defs):
    """The schema with a "$ref" to one of the shared definitions filled in."""
    if not isinstance(schema, dict):
        return {}
    name = str(schema.get("$ref", "")).rpartition("/")[2]
    return {**defs.get(name, {}), **{key: value for key, value in schema.items() if key != "$ref"}} if name else schema


def plain(schema, defs, optional=False):
    """One argument's schema in a form that is the same for a hand-written and a generated schema."""
    schema = resolved(schema, defs)
    for word in ("anyOf", "oneOf"):
        if word in schema:
            options = [option for option in schema[word] if not (optional and option.get("type") == "null")]
            rest = {key: value for key, value in schema.items() if key != word}
            if len(options) > 1:
                return {"description": rest.get("description", ""), "one of": sorted(json.dumps(plain(option, defs), sort_keys=True) for option in options)}
            schema = {**resolved(options[0], defs), **rest} if options else rest
    kind = schema.get("type")
    if isinstance(kind, list):
        kinds = sorted(one for one in kind if not (optional and one == "null"))
        if len(kinds) > 1:
            return {"description": schema.get("description", ""), "one of": sorted(json.dumps(plain({**schema, "type": one, "description": ""}, defs), sort_keys=True) for one in kinds)}
        schema = {**schema, "type": kinds[0]} if kinds else schema
    found = {key: schema[key] for key in COMPARED if key in schema}
    if "const" in schema:
        found["enum"] = [schema["const"]]
    if "enum" in found:
        found["enum"] = sorted((value for value in found["enum"] if not (optional and value is None)), key=repr)
        found.pop("type", None)
    if schema.get("items"):
        found["items"] = plain(schema["items"], defs)
    if schema.get("properties"):
        found["properties"] = {name: [name in (schema.get("required") or []), plain(value, defs, name not in (schema.get("required") or []))] for name, value in schema["properties"].items()}
    if isinstance(schema.get("additionalProperties"), dict) and schema["additionalProperties"]:
        found["values"] = plain(schema["additionalProperties"], defs)
    return {**found, "description": " ".join(str(schema.get("description") or "").split())}


def arguments(parameters):
    """{name: (required, plain schema)} for one tool."""
    parameters = parameters or {}
    defs, required = {**parameters.get("definitions", {}), **parameters.get("$defs", {})}, parameters.get("required") or []
    return {name: (name in required, plain(value, defs, name not in required)) for name, value in (parameters.get("properties") or {}).items()}


def differences(old, new):
    """Rows of (status, text). MISSING and CHANGED need a reason; NOTE and NEW are for information."""
    if old["name"] != new["name"]:
        yield "CHANGED", f"the plugin's name: {old['name']} -> {new['name']}. Saved data, settings and the enabled list all use the name"
    for kind in sorted({*old["parts"], *new["parts"]}):
        before, after = old["parts"].get(kind, {}), new["parts"].get(kind, {})
        for item in sorted(before.keys() - after.keys()):
            yield "MISSING", f"{kind} {item}"
        for item in sorted(after.keys() - before.keys()):
            yield "NEW", f"{kind} {item}"
        for item in sorted(before.keys() & after.keys()):
            yield from changes(f"{kind} {item}", before[item] or {}, after[item] or {})


def changes(label, before, after):
    if before.get("toolset") != after.get("toolset"):
        yield "CHANGED", f"{label}: toolset {before['toolset']} -> {after['toolset']}, so users' tool settings no longer match"
    for name in before.get("options") or {}:
        if name not in after["options"]:
            yield "CHANGED", f"{label}: {name} is gone"
    old = before.get("arguments") or arguments(before.get("parameters"))
    new = after.get("arguments") or arguments(after.get("parameters"))
    for name in sorted(old.keys() - new.keys()):
        yield "CHANGED", f"{label}: {name} is gone"
    for name in sorted(new.keys() - old.keys()):
        yield "CHANGED" if new[name][0] else "NEW", f"{label}: {name} was added" + (" and is required" if new[name][0] else "")
    for name in sorted(old.keys() & new.keys()):
        (was_required, was), (is_required, now) = old[name], new[name]
        if is_required != was_required:
            yield "CHANGED", f"{label}: {name} is {'now' if is_required else 'no longer'} required"
        for part in sorted({*was, *now} - {"description"}):
            if was.get(part) != now.get(part):
                yield "CHANGED", f"{label}: {name}, {part}: {json.dumps(was.get(part))[:120]} -> {json.dumps(now.get(part))[:120]}"
        if was.get("description", "") != now.get("description", ""):
            yield "NOTE", f"{label}: the description of {name} is different"
    if " ".join(before.get("description", "").split()) != " ".join(after.get("description", "").split()):
        yield "NOTE", f"{label}: the description the model reads is different"


def main():
    printable()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("old", type=Path)
    parser.add_argument("new", type=Path)
    parser.add_argument("--against", metavar="REF", help="hermes-agent branch, tag or commit (default: as preflight.py)")
    parser.add_argument("--hermes-src", type=Path, metavar="DIR", help="use this hermes-agent checkout as it is")
    parser.add_argument("--cache", type=Path, default=CACHE, metavar="DIR")
    args = parser.parse_args()
    for folder in (args.old, args.new):
        if not any((folder / name).is_file() for name in ("plugin.yaml", "plugin.yml")):
            parser.error(f"{folder} has no plugin.yaml")
    try:
        hermes = Hermes(args.cache.expanduser().resolve(), args.hermes_src.expanduser().resolve() if args.hermes_src else None, args.against, sdk=True)
        old, new = look(hermes, args.old.resolve()), look(hermes, args.new.resolve())
    except Blocked as exc:
        print(f"NOT COMPARED: {exc}")
        return 3
    print(f"{old['name']} {old['version']} against {new['name']} {new['version']}, on {hermes.describe()}\n")
    rows = list(differences(old, new))
    for status, text in rows:
        print(f"{status:<8} {text}")
    kept = {kind: len(old["parts"][kind].keys() & new["parts"].get(kind, {}).keys()) for kind in sorted(old["parts"])}
    print(("\n" if rows else "") + "In both: " + (", ".join(f"{count} {kind}" for kind, count in kept.items() if count) or "nothing"))
    bad = sum(status in ("MISSING", "CHANGED") for status, _ in rows)
    print(f"\n{'DIFFERENT' if bad else 'SAME'}: {bad} missing or changed. " + ("Fix each one, or tell users in the release notes." if bad else "Everything the old version registered is still there."))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
