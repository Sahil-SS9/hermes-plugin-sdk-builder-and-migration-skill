#!/usr/bin/env python3
"""Start a Hermes plugin on the Python SDK that passes every catalog check from the first commit.

    python3 new_plugin.py packing-list --description "Keep a packing list per trip." [--dir FOLDER]

It writes plugin.yaml, __init__.py, tests, README.md and .gitignore. Existing files are never overwritten.
"""

import argparse
import re
import sys
from pathlib import Path

# Lower case keeps the plugin's data folder the same for the old API and the SDK.
NAME = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
# Folder names Hermes uses for its own kinds of plugin.
TAKEN = {"browser", "computer_use", "config_backends", "context_engine", "cron_providers", "delegation", "image_gen", "memory", "model-providers",
         "platforms", "secret_sources", "terminal_env", "transcription", "tts", "video_gen", "web"}

MANIFEST = """\
name: {name}
version: 0.1.0
description: {description}
{floor}provides_tools:
- {tool}_add
- {tool}_show
"""

CODE = '''\
"""{title}: {description}"""

import json
from typing import Annotated

from pydantic import Field

from hermes_sdk import Plugin, ToolCall, ToolError

plugin = Plugin()


def _items(ctx: ToolCall) -> list[str]:
    path = ctx.services.data_dir / "items.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else []


@plugin.tool
def {tool}_add(
    ctx: ToolCall, item: Annotated[str, Field(description="What to add", min_length=1, max_length=200)]
) -> dict[str, object] | ToolError:
    """Add one item to the saved list. Use it when the user asks to remember an item."""
    items = _items(ctx)
    if item in items:
        return ToolError("That item is already on the list", {{"item": item}})
    items.append(item)
    folder = ctx.services.data_dir
    folder.mkdir(parents=True, exist_ok=True)  # Hermes does not create it
    (folder / "items.json").write_text(json.dumps(items), encoding="utf-8")
    return {{"added": item, "count": len(items)}}


@plugin.tool
def {tool}_show(ctx: ToolCall) -> dict[str, object]:
    """Show every saved item."""
    return {{"items": _items(ctx)}}
'''

TESTS = '''\
"""Offline tests: hermes_sdk.testing needs no profile, no network and no running Hermes."""

import importlib.util
import sys
from pathlib import Path

import pytest

pytest.importorskip("hermes_sdk")
from hermes_sdk.testing import TestHost

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def host():
    spec = importlib.util.spec_from_file_location("{module}", ROOT / "__init__.py", submodule_search_locations=[str(ROOT)])
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # so relative imports of your other files work
    spec.loader.exec_module(module)
    with TestHost(module.plugin) as running:
        yield running


def test_added_items_are_saved(host):
    assert host.call_tool("{tool}_show", {{}}) == {{"items": []}}
    assert host.call_tool("{tool}_add", {{"item": "passport"}}) == {{"added": "passport", "count": 1}}
    assert host.call_tool("{tool}_show", {{}}) == {{"items": ["passport"]}}


def test_a_duplicate_is_reported_to_the_model(host):
    host.call_tool("{tool}_add", {{"item": "passport"}})
    refused = host.call_tool("{tool}_add", {{"item": "passport"}})
    assert refused.message == "That item is already on the list"
'''

README = """\
# {title}

{description}

## Install

```bash
hermes plugins install OWNER/{name}
```

## What it accesses

- **Network:** none.
- **Files:** its own data folder only.
- **Commands and background work:** none.
- **Credentials:** none.
- **Usage reporting:** none.
"""

IGNORE = "__pycache__/\n.pytest_cache/\n.venv/\n*.pyc\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("name", help="lower-case letters, digits, - and _")
    parser.add_argument("--description", required=True, help="one sentence saying what the user gets")
    parser.add_argument("--dir", type=Path, default=Path(), help="where to create the plugin folder (default: here)")
    parser.add_argument("--requires-hermes", metavar="VERSION", default="1.1.0",
                        help="the oldest Hermes release to support (default: %(default)s, the first with hermes_sdk)")
    args = parser.parse_args()
    if not NAME.fullmatch(args.name):
        parser.error("the name must be 1 to 64 lower-case letters, digits, '-' or '_', starting with a letter or digit")
    if args.name in TAKEN:
        parser.error(f"Hermes uses {args.name!r} for its own plugin folders; pick a more specific name")
    description = " ".join(args.description.split())
    if not description or '"' in description or ": " in description or description[0] in "-?:,[]{}#&*!|>'%@`":
        parser.error("write the description as one plain sentence without quotes or ': '")
    if not re.fullmatch(r"\d+(\.\d+)*", args.requires_hermes):
        parser.error("--requires-hermes takes a plain version such as 1.1")
    folder = (args.dir.expanduser() / args.name).resolve()
    if folder.is_relative_to(Path(__file__).resolve().parents[1]):
        parser.error("use --dir to choose a folder outside this skill, which is replaced when the skill is updated")
    if folder.exists() and any(folder.iterdir()):
        parser.error(f"{folder} already has files in it")
    tool = args.name.replace("-", "_")
    tool = tool if tool[0].isalpha() else f"tool_{tool}"
    values = {"name": args.name, "tool": tool, "module": tool, "title": args.name.replace("-", " ").replace("_", " ").capitalize(),
              "description": description, "floor": f'requires_hermes: ">={args.requires_hermes}"\n'}
    for name, text in {"plugin.yaml": MANIFEST, "__init__.py": CODE, "tests/test_plugin.py": TESTS, "README.md": README}.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text.format(**values), encoding="utf-8", newline="\n")
    (folder / ".gitignore").write_text(IGNORE, encoding="utf-8", newline="\n")
    print(f"Created {folder}\nNext: change __init__.py to do your job, then run preflight.py {folder}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
