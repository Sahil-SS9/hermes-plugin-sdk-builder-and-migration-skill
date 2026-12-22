#!/usr/bin/env python3
"""Write the typed hermes_sdk version of every tool an existing plugin registers.

    python3 port_tools.py OLD_PLUGIN_DIR --out sdk_tools.py

It loads the old plugin in the private Hermes that preflight.py sets up and reads the tools it really registered,
so it does not matter whether they come from a list, a loop or JSON files. For each one it writes a typed function
with the same name, toolset, description, arguments, limits and choices, then checks the result against the
original. You connect the functions to your code in one place, marked TODO.

Exit code 0: written, and the same as the original. 1: written, but some arguments need a look. 3: nothing written.
"""

import argparse
import json
import keyword
import re
import sys
import tempfile
import textwrap
from pathlib import Path

from compare import arguments, changes, look
from preflight import CACHE, Blocked, Hermes, printable, tail

NUMBER = {"minimum": "ge", "maximum": "le", "exclusiveMinimum": "gt", "exclusiveMaximum": "lt", "multipleOf": "multiple_of"}
LIMITS = {"integer": NUMBER, "number": NUMBER, "string": {"minLength": "min_length", "maxLength": "max_length", "pattern": "pattern"},
          "array": {"minItems": "min_length", "maxItems": "max_length"}}
SIMPLE = {"string": "str", "integer": "int", "number": "float", "boolean": "bool", "null": "None"}


def camel(*parts):
    return "".join(word.capitalize() for part in parts for word in re.split(r"[^A-Za-z0-9]+", part) if word)


def takes_null(schema):
    kinds = schema.get("type")
    return ("null" in kinds if isinstance(kinds, list) else kinds == "null") or None in (schema.get("enum") or []) or any(
        isinstance(option, dict) and takes_null(option) for word in ("anyOf", "oneOf") for option in schema.get(word) or [])


def repaired_before(schema):
    """Decimals and yes/no values that models send as text. Hermes repairs those for old tools, and for SDK tools only with strict=False."""
    kinds = schema.get("type") if isinstance(schema.get("type"), list) else [schema.get("type")]
    return [kind for kind in kinds if kind != "null"] in (["number"], ["boolean"]) and "enum" not in schema


def python_name(name, taken):
    """A legal parameter name. The model keeps seeing the original through an alias."""
    plain = re.sub(r"\W", "_", name).lstrip("_") or "value"
    plain = f"n{plain}" if plain[0].isdigit() else plain
    while keyword.iskeyword(plain) or plain in taken:
        plain += "_"
    return plain


class Writer:
    def __init__(self):
        self.classes, self.choices, self.look = {}, {}, []

    def fresh(self, name):
        """A class or alias name nobody has used yet in this file."""
        taken, number = {*self.classes, *self.choices.values()}, 2
        while (candidate := name if number == 2 else f"{name}{number - 1}") in taken:
            number += 1
        return candidate

    def kind(self, schema, label):
        """The Python type for one JSON schema."""
        if not isinstance(schema, dict) or not schema:
            return "Any"
        for word in ("$ref", "allOf", "not", "if", "patternProperties"):
            if word in schema:
                self.look.append(f"{label}: '{word}' has no typed form here, so it accepts anything")
                return "Any"
        if "const" in schema:
            return f"Literal[{schema['const']!r}]"
        if "enum" in schema:
            values = [value for value in schema["enum"] if value is not None]
            if not values or not all(isinstance(value, (str, int, bool)) for value in values):
                self.look.append(f"{label}: these choices have no typed form: {schema['enum']!r}")
                return "Any"
            return self.literal(values, label) + (" | None" if None in schema["enum"] else "")
        for word in ("anyOf", "oneOf"):
            if word in schema:
                return " | ".join(dict.fromkeys(self.annotated(option, label) for option in schema[word]))
        kind = schema.get("type")
        if isinstance(kind, list):
            return " | ".join(dict.fromkeys(self.annotated({**schema, "type": one, "description": ""}, label) for one in kind))
        if kind == "array" or (kind is None and "items" in schema):
            return f"list[{self.annotated(schema.get('items') or {}, label + ' item')}]"
        if kind == "object" or (kind is None and "properties" in schema):
            if schema.get("properties"):
                return self.typed_dict(schema, label)
            extra = schema.get("additionalProperties")
            return f"dict[str, {self.annotated(extra, label + ' value') if isinstance(extra, dict) else 'Any'}]"
        if kind not in SIMPLE:
            if kind is not None:
                self.look.append(f"{label}: unknown type {kind!r}, so it accepts anything")
            return "Any"
        return SIMPLE[kind]

    def literal(self, values, label):
        text = f"Literal[{', '.join(map(repr, values))}]"
        if len(text) < 60:
            return text
        if text not in self.choices:
            self.choices[text] = self.fresh(camel(label.split(".")[-1], "choice"))
        return self.choices[text]

    def typed_dict(self, schema, label):
        name = self.fresh(camel(*re.split(r"[. ]", label)))
        self.classes[name] = ""  # taken before the fields are read: they can hold objects too
        required, rows = schema.get("required") or [], []
        for key, value in schema["properties"].items():
            kind = self.annotated(value, f"{label}.{key}")
            rows.append(f"    {key!r}: {kind if key in required else f'NotRequired[{kind}]'},")
        del self.classes[name]  # back in at the end, after the objects it uses
        self.classes[name] = (f"{name} = TypedDict({name!r}, {{\n" + "\n".join(rows) + "\n})\n"
                              f"{name}.__pydantic_config__ = {{'extra': 'allow'}}  # as before: unlisted keys reach your code")
        return name

    def annotated(self, schema, label, extra=(), nullable=False, argument=False):
        """The type with its description and limits attached, when it has any."""
        kind = self.kind(schema, label)
        if nullable and kind != "Any" and not (isinstance(schema, dict) and takes_null(schema)):
            kind += " | None"
        fields = [*extra]
        if isinstance(schema, dict):
            if schema.get("description"):
                fields.append(f"description={schema['description']!r}")
            limits = LIMITS.get(schema["type"], {}) if isinstance(schema.get("type"), str) and "enum" not in schema else {}
            fields += [f"{ours}={schema[theirs]!r}" for theirs, ours in limits.items() if theirs in schema]
            fields += ["strict=False"] if argument and repaired_before(schema) else []
        return f"Annotated[{kind}, Field({', '.join(fields)})]" if fields else kind

    def tool(self, name, details, available):
        schema = details["parameters"] or {}
        required, taken, signature, passed = schema.get("required") or [], {"ctx"}, [], []
        for word in ("anyOf", "oneOf", "allOf", "dependentRequired", "if"):
            if word in schema:
                self.look.append(f"{name}: a rule across several arguments ('{word}'). Check it in your code and return ToolError")
        properties = sorted((schema.get("properties") or {}).items(), key=lambda item: item[0] not in required)
        for key, value in properties:
            here = python_name(key, taken)
            taken.add(here)
            alias = [f"alias={key!r}"] if here != key else []
            optional = key not in required
            kind = self.annotated(value, f"{name}.{key}", alias, nullable=optional, argument=True)
            default = f" = {value.get('default') if isinstance(value, dict) else None!r}" if optional else ""
            signature.append(f"    {here}: {kind}{default},")
            passed.append(f"{here}={here}" if here == key else f"**{{{key!r}: {here}}}")
        options = [f"toolset={details['toolset']!r}"]
        options += [f"summary={details['summary']!r}"] if details["summary"] and "\n" not in details["summary"] else []
        options += [f"emoji={details['emoji']!r}"] if details["emoji"] else []
        options += [f"requires_env={tuple(details['requires_env'])!r}"] if details["requires_env"] else []
        options += ["available=available"] if available else []
        text = details["description"].strip() or name
        doc = repr(text) if "\\" in text or '"""' in text or text.endswith('"') else '"""' + textwrap.indent(text, "    ").strip() + '"""'
        return (f"@plugin.tool({', '.join(options)})\ndef {name}(\n    ctx: ToolCall,\n" + "".join(line + "\n" for line in signature)
                + f") -> Any:\n    {doc}\n    return _run({name!r}, ctx{''.join(', ' + item for item in passed)})\n")


def write(old):
    writer = Writer()
    tools = old["parts"].get("tool", {})
    checked = any(details["checked"] for details in tools.values())
    bodies = []
    for name, details in tools.items():
        if not name.isidentifier() or keyword.iskeyword(name):
            writer.look.append(f"{name}: not a legal Python function name, so the SDK cannot offer it under this name")
            continue
        bodies.append(writer.tool(name, details, details["checked"]))
    waiting = [name for name, details in tools.items() if details["is_async"]]
    if waiting:
        writer.look.append(f"{len(waiting)} old handlers are async and SDK tools are not. Call them with asyncio.run(...) in _run: {', '.join(waiting)}")
    secrets = list(old["parts"].get("secret", {}))
    lines = [f'"""The tools of {old["name"]}, written by port_tools.py from version {old["version"]}."""', "",
             "from typing import Annotated, Any, Literal", "", "from pydantic import Field"]
    if writer.classes:
        lines.append("from typing_extensions import NotRequired, TypedDict")
    lines += ["", "from hermes_sdk import Plugin, " + ("Services, " if checked else "") + "ToolCall", "", "plugin = Plugin()", ""]
    lines += [f"{alias} = {text}" for text, alias in writer.choices.items()]
    lines += ["", *(f"{text}\n" for text in writer.classes.values())]
    lines += ["", "def _run(tool: str, ctx: ToolCall, /, **arguments: Any) -> Any:",
              '    """Every tool ends up here with the arguments the model sent."""',
              "    # As before: an argument without a value is missing, and 5 stays 5 where decimals are allowed.",
              "    args = {name: int(value) if isinstance(value, float) and value.is_integer() else value for name, value in arguments.items() if value is not None}",
              "    # TODO: call your code for this tool. Return the value itself, not json.dumps(...), and ToolError(message)",
              "    # for a failure. Take settings, keys and folders from ctx.services.",
              '    raise NotImplementedError(f"{tool} with {args}")', "", ""]
    if checked:
        guess = " and ".join(f"services.secrets.get({name!r})" for name in secrets)
        lines += ["def available(services: Services) -> bool:", '    """The old version hid its tools until a check passed."""',
                  "    # TODO: compare this with the old check_fn." if guess else "    # TODO: rewrite the old check_fn.",
                  f"    return bool({guess})" if guess else '    raise NotImplementedError("the old check_fn")', "", ""]
    source = "\n".join(lines) + "\n\n" + "\n\n".join(bodies)
    used = [name for name in ("Annotated", "Any", "Literal") if re.search(rf"\b{name}\b", source.partition("\nplugin = ")[2])]
    source = source.replace("from typing import Annotated, Any, Literal", f"from typing import {', '.join(used)}", 1)
    source = source if "Field(" in source else source.replace("from pydantic import Field\n", "", 1)
    return re.sub(r"\n{4,}", "\n\n\n", source).rstrip() + "\n", writer.look, len(bodies)


READ = """
import importlib.util, json, sys
spec = importlib.util.spec_from_file_location("ported", sys.argv[1])
module = importlib.util.module_from_spec(spec); sys.modules["ported"] = module; spec.loader.exec_module(module)
print("READ " + json.dumps({t.name: {**t.schema, "toolset": t.toolset} for t in module.plugin.tools}))
"""


def main():
    printable()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("old", type=Path)
    parser.add_argument("--out", type=Path, required=True, help="the Python file to write; it must not exist")
    parser.add_argument("--against", metavar="REF", help="hermes-agent branch, tag or commit (default: as preflight.py)")
    parser.add_argument("--hermes-src", type=Path, metavar="DIR", help="use this hermes-agent checkout as it is")
    parser.add_argument("--cache", type=Path, default=CACHE, metavar="DIR")
    args = parser.parse_args()
    if args.out.exists():
        parser.error(f"{args.out} already exists")
    try:
        hermes = Hermes(args.cache.expanduser().resolve(), args.hermes_src.expanduser().resolve() if args.hermes_src else None, args.against, sdk=True)
        if not hermes.has_sdk:
            raise Blocked("this Hermes has no hermes_sdk")
        old = look(hermes, args.old.resolve())
        if not old["parts"].get("tool"):
            raise Blocked(f"{old['name']} registers no tools")
        source, notes, count = write(old)
        with tempfile.TemporaryDirectory(prefix="port-", ignore_cleanup_errors=True) as scratch:
            draft = Path(scratch) / "ported.py"
            draft.write_text(source, encoding="utf-8")
            done = hermes.python("-c", READ, draft)
        line = next((item for item in done.stdout.splitlines() if item.startswith("READ ")), None)
        if line is None:
            raise Blocked(f"the written file does not load: {tail(done, 600)}")
    except Blocked as exc:
        print(f"NOTHING WRITTEN: {exc}")
        return 3
    new = json.loads(line[5:])
    for name, details in old["parts"]["tool"].items():
        if name in new:
            notes += [text for status, text in changes(name, {"arguments": arguments(details["parameters"]), "description": details["description"], "toolset": details["toolset"]},
                                                       {"arguments": arguments(new[name]["parameters"]), "description": new[name]["description"], "toolset": new[name]["toolset"]})
                      if status != "NEW"]
    args.out.write_text(source, encoding="utf-8", newline="\n")
    print(f"Wrote {count} of {len(old['parts']['tool'])} tools to {args.out}")
    for note in dict.fromkeys(notes):
        print(f"LOOK AT  {note}")
    print("\nNext: fill in _run" + (" and available" if "def available" in source else "") + ", then import plugin from this file in __init__.py.")
    return 1 if notes else 0


if __name__ == "__main__":
    sys.exit(main())
