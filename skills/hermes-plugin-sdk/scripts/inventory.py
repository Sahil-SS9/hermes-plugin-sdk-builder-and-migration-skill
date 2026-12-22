#!/usr/bin/env python3
"""List what an existing Hermes plugin uses today, and what replaces it in hermes_sdk.

    python3 inventory.py PLUGIN_DIR [--json]

It reads the source and never runs it. Exit code 0: everything has a route. 1: something has none, or the
old and new forms are mixed. 2: this is not a Python plugin it can read.
"""

import argparse
import ast
import json
import re
import sys
from pathlib import Path

MAP = json.loads((Path(__file__).resolve().parent.parent / "assets" / "legacy-map.json").read_text(encoding="utf-8"))
# The SDK gate reads the same files: everything except tests, vendored code and hidden folders.
SKIPPED = {"tests", "test", "node_modules", "__pycache__", "venv", "site-packages"}
CONTEXT_NAMES = {"ctx", "_ctx", "context", "_context", "plugin_ctx", "plugin_context"}
ORDER = ("none", "unknown", "rewrite", "check", "same", "drop")
TITLES = {
    "none": "No SDK route",
    "unknown": "Not in this map: look it up in the SDK reference, and treat it as having no route if it is not there",
    "rewrite": "Needs a new shape",
    "check": "Has a route, but something changes",
    "same": "Rename only",
    "drop": "No longer needed",
}
LOWER_NAME = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}")


def manifest_text(root):
    for name in ("plugin.yaml", "plugin.yml"):
        if (root / name).is_file():
            return (root / name).read_text(encoding="utf-8-sig", errors="replace")
    return None


def scalar(text, key):
    found = re.search(rf"^{key}:[ \t]*(.*)$", text, re.M)
    if not found:
        return ""
    value = found[1].strip()
    quoted = re.match(r"""(["'])(.*?)\1""", value)
    return quoted[2] if quoted else value.split(" #")[0].strip()


def listed(text, key):
    """A top-level YAML list of plain names, written inline or as a block."""
    found = re.search(rf"^{key}:[ \t]*(.*)$", text, re.M)
    if not found:
        return []
    inline = found[1].split(" #")[0].strip()
    if inline.startswith("["):
        body = text[found.start(1):].partition("]")[0].lstrip("[")
        items = re.sub(r"#.*", "", body).replace("\n", " ").split(",")
    else:
        items = []
        for line in text[found.end():].splitlines()[1:]:
            entry = re.match(r"\s*-\s+(.*)$", line)
            if entry:
                items.append(entry[1].split(" #")[0])
            elif line.strip() and not line.lstrip().startswith("#") and not line.startswith((" ", "\t")):
                break
    names = (re.sub(r"^name:\s*", "", item.strip()).strip("\"' ") for item in items)
    return [name for name in names if name]


def python_files(root):
    for path in sorted(root.rglob("*.py")):
        rel = path.relative_to(root)
        if any(part in SKIPPED or part.startswith(".") for part in rel.parts[:-1]):
            continue
        if rel.name.startswith("test_") or rel.name.endswith("_test.py") or rel.name == "conftest.py":
            continue
        yield path, rel


def last_name(node):
    return node.id if isinstance(node, ast.Name) else node.attr if isinstance(node, ast.Attribute) else ""


def text_of(node, constants):
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return constants.get(node.id) if isinstance(node, ast.Name) else None


def makes_plugin(node):
    return (isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "plugin" for t in node.targets)
            and isinstance(node.value, ast.Call) and last_name(node.value.func) == "Plugin")


def import_rule(target):
    """The longest entry covering a dotted import, so one row can cover a whole module."""
    while target:
        if target in MAP["imports"]:
            return MAP["imports"][target]
        target = target.rpartition(".")[0]
    return None


class Reader:
    """Collects every use of the old API in one plugin as {(kind, name): row}."""

    def __init__(self, root, manifest):
        self.root, self.manifest = root, manifest
        self.rows, self.folders, self.problems = {}, [], []
        self.exports_sdk = self.legacy_register = None
        self.sdk_files = False  # whether any file says plugin = Plugin()

    def add(self, kind, name, rule, where, note=""):
        status, to, text = rule if rule else ("unknown", "", "")
        row = self.rows.setdefault((kind, name), {"kind": kind, "name": name, "status": status, "to": to, "note": text, "at": []})
        if note:
            row["note"] = f"{row['note']} {note}".strip() if note not in row["note"] else row["note"]
        if where not in row["at"]:
            row["at"].append(where)
        return row

    def file(self, tree, rel):
        nodes = list(ast.walk(tree))
        constants = {t.id: n.value.value for n in tree.body if isinstance(n, ast.Assign) and isinstance(n.value, ast.Constant)
                     and isinstance(n.value.value, str) for t in n.targets if isinstance(t, ast.Name)}
        contexts = self.context_names(nodes)
        own = {p.stem for p in self.root.glob("*.py")} | {p.name for p in self.root.iterdir() if (p / "__init__.py").is_file()}
        if rel.as_posix() == "__init__.py":
            self.entry_point(tree)
        for node in nodes:
            where = f"{rel.as_posix()}:{getattr(node, 'lineno', 0)}"
            if isinstance(node, ast.Import):
                for alias in node.names:
                    names = self.used_names(alias, nodes) if alias.name.partition(".")[0] in MAP["hermes_packages"] else []
                    for used in names or [""]:
                        self.hermes_import(alias.name, used, where, own)
            elif isinstance(node, ast.ImportFrom) and not node.level and node.module:
                for alias in node.names:
                    self.hermes_import(node.module, alias.name, where, own)
            elif isinstance(node, ast.Attribute):
                self.context_use(node, contexts, where)
            elif isinstance(node, ast.Call):
                self.call(node, nodes, constants, contexts, where)

    @staticmethod
    def used_names(alias, nodes):
        """What a plain `import module` is used for: the attributes read from it."""
        spelled = alias.asname or alias.name
        return sorted({n.attr for n in nodes if isinstance(n, ast.Attribute) and ast.unparse(n.value) == spelled})

    @staticmethod
    def context_names(nodes):
        names = set(CONTEXT_NAMES)
        for node in nodes:
            if isinstance(node, ast.FunctionDef) and node.name == "register" and node.args.args:
                names.add(node.args.args[0].arg)
        for node in nodes:  # self._api = ctx, or a module global that keeps it
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Name) and node.value.id in names:
                names.update(filter(None, map(last_name, node.targets)))
        return names

    def entry_point(self, tree):
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == "register" and not node.decorator_list:
                self.legacy_register = node.lineno
            elif isinstance(node, ast.ImportFrom) and any((a.asname or a.name) == "register" for a in node.names):
                self.legacy_register = node.lineno
            if makes_plugin(node) or (isinstance(node, ast.ImportFrom) and node.level and self.sdk_files
                                      and any((a.asname or a.name) == "plugin" for a in node.names)):
                self.exports_sdk = node.lineno

    def hermes_import(self, module, name, where, own):
        top = module.partition(".")[0]
        if top == "hermes_sdk" or top not in MAP["hermes_packages"]:
            return
        if top in own:
            self.add("import", module, ("check", f"from .{module} import ...", ""), where,
                     f"Your own module. The SDK gate reads '{top}' as Hermes' package, so import it relatively.")
            return
        target = f"{module}.{name}" if name and name != "*" else module
        self.add("import", target, import_rule(target), where)

    def context_use(self, node, contexts, where):
        name, receiver = node.attr, last_name(node.value)
        known = name in MAP["ctx"]
        if name in ("register_hook", "register_middleware"):
            return  # handled with their first argument in call()
        if name.startswith("register_") and known:
            self.add("ctx", name, MAP["ctx"][name], where)
        elif receiver in contexts and not self.exports_sdk:
            if known:
                self.add("ctx", name, MAP["ctx"][name], where)
            elif name.startswith("_") and not name.startswith("__") and receiver != "self":
                self.add("ctx", name, ("none", "", "A private part of Hermes. The SDK gate refuses it"), where)

    def call(self, node, nodes, constants, contexts, where):
        name = last_name(node.func)
        first = node.args[0] if node.args else next((k.value for k in node.keywords if k.arg in ("hook_name", "kind", "name")), None)
        if name in ("register_hook", "register_middleware") and isinstance(node.func, ast.Attribute):
            table = MAP["hooks"] if name == "register_hook" else MAP["middleware"]
            kind = "hook" if name == "register_hook" else "middleware"
            value = text_of(first, constants) if first is not None else None
            # A name from a loop or a table: take the known names this file mentions.
            names = [value] if value else sorted({n.value for n in nodes if isinstance(n, ast.Constant) and n.value in table})
            for found in names:
                self.add(kind, found, table.get(found), where)
        elif name == "register_tool" and isinstance(node.func, ast.Attribute):
            for keyword in node.keywords:
                on = isinstance(keyword.value, ast.Constant) and keyword.value.value is True
                if keyword.arg == "override" and on:
                    self.add("ctx", "register_tool(override=True)", ("none", "", "Replacing a built-in tool"), where)
                elif keyword.arg == "is_async" and on:
                    self.add("ctx", "register_tool(is_async=True)", ("check", "a plain def", "SDK tools are synchronous"), where)
        elif name in ("plugin_data_dir", "plugin_db"):
            self.folders.append((text_of(first, constants) if first is not None else None, where))
        elif name in ("import_module", "__import__") and first is not None and text_of(first, constants):
            self.hermes_import(text_of(first, constants), "", where, set())
        elif name in ("getenv", "get") and first is not None:
            source = node.func.value if isinstance(node.func, ast.Attribute) else None
            if name == "getenv" or (isinstance(source, ast.Attribute) and source.attr == "environ"):
                self.environment(text_of(first, constants), where)

    def environment(self, name, where):
        if name and name in {*listed(self.manifest, "requires_env"), *listed(self.manifest, "optional_env")}:
            self.add("environment", name, ("check", f"services.secrets.get(\"{name}\")",
                                           "A direct read can pick up another profile's value (admission rule 11)."), where)

    def saved_data(self):
        """Whether the SDK's data folder is the one the old version wrote to."""
        name = scalar(self.manifest, "name")
        lines = []
        plain = bool(LOWER_NAME.fullmatch(name)) and ".." not in name and not name.endswith(".") and not name.startswith("agent-plugin-")
        for folder, where in self.folders:
            used = folder or name
            if used == name and plain:
                lines.append((True, f"plugin-data/{used} stays the same folder", where))
            else:
                reason = "it is not the plugin's name" if used != name else "the name is not all lower case"
                lines.append((False, f"plugin-data/{used} is NOT where services.data_dir points, because {reason}. "
                                     f"Keep reading services.profile_home / \"plugin-data\" / \"{used}\", or users lose their data", where))
        return lines


def inspect(root):
    manifest = manifest_text(root)
    if manifest is None or not (root / "__init__.py").is_file():
        raise SystemExit("Expected a folder with plugin.yaml and __init__.py. The SDK covers Python plugins only.")
    reader = Reader(root, manifest)
    parsed = []
    for path, rel in python_files(root):
        try:
            parsed.append((ast.parse(path.read_text(encoding="utf-8-sig", errors="replace")), rel))
        except (SyntaxError, ValueError) as exc:
            reader.problems.append(f"{rel.as_posix()}: cannot be read ({exc})")
    reader.sdk_files = any(makes_plugin(node) for tree, _ in parsed for node in tree.body)
    dashboard = Path("dashboard/plugin_api.py")
    shared = any(rel != dashboard and "plugin_api" in ast.dump(tree) for tree, rel in parsed)
    for tree, rel in sorted(parsed, key=lambda item: item[1].as_posix() != "__init__.py"):
        if rel == dashboard and not shared:
            continue  # Hermes loads this file on its own, so the SDK import rule skips it
        reader.file(tree, rel)
    if not reader.rows and not reader.exports_sdk:  # hooks registered in a way the reader cannot follow
        for hook in listed(manifest, "provides_hooks"):
            reader.add("hook", hook, MAP["hooks"].get(hook), "plugin.yaml")
    return reader


def verdict(reader):
    rows = reader.rows.values()
    blocked = [r["name"] for r in rows if r["status"] in ("none", "unknown")]
    if reader.exports_sdk and reader.legacy_register:
        return "MIXED", f"__init__.py has both plugin = Plugin() and register (line {reader.legacy_register}). Hermes uses register and ignores the SDK part."
    if reader.exports_sdk and not blocked and not [r for r in rows if r["kind"] == "import"]:
        return "DONE", "Already on hermes_sdk."
    if blocked:
        return "STAY", (f"Keep register(ctx) for now: {len(blocked)} of these have no known SDK route. "
                        "A plugin that is already in the catalog may stay on it.")
    return "MOVE", "Everything has a route. Work through references/migrate.md."


def show(reader, word, reason):
    rows = sorted(reader.rows.values(), key=lambda r: (ORDER.index(r["status"]), r["kind"], r["name"]))
    print(f"{scalar(reader.manifest, 'name') or reader.root.name}: {len(rows)} parts of the old plugin API in use\n")
    for status in ORDER:
        group = [r for r in rows if r["status"] == status]
        if group:
            print(f"{TITLES[status]} ({len(group)})")
        for row in group:
            label = {"ctx": "ctx." + row["name"], "hook": "hook " + row["name"], "middleware": "middleware " + row["name"]}.get(row["kind"], row["name"])
            at = ", ".join(row["at"][:4]) + (f" and {len(row['at']) - 4} more" if len(row["at"]) > 4 else "")
            print(f"  {label}" + (f"  ->  {row['to']}" if row["to"] else "") + f"\n      at {at}" + (f"\n      {row['note']}" if row["note"] else ""))
        if group:
            print()
    for safe, text, where in dict.fromkeys(reader.saved_data()):
        print(f"{'Saved data' if safe else 'SAVED DATA AT RISK'}: {text} ({where})")
    for problem in reader.problems:
        print(f"Not read: {problem}")
    print(f"\n{word}: {reason}")


def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")  # a terminal that cannot show a character prints "?"
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("plugin", type=Path)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    if not args.plugin.is_dir():
        parser.error(f"{args.plugin} is not a folder")
    try:
        reader = inspect(args.plugin.resolve())
    except SystemExit as stop:
        print(stop, file=sys.stderr)
        return 2
    word, reason = verdict(reader)
    if args.json:
        print(json.dumps({"verdict": word, "reason": reason, "uses": list(reader.rows.values()), "not_read": reader.problems,
                          "saved_data": [{"kept": k, "detail": d, "at": w} for k, d, w in reader.saved_data()]}, indent=2))
    else:
        show(reader, word, reason)
    return 1 if word in ("STAY", "MIXED") else 0


if __name__ == "__main__":
    sys.exit(main())
