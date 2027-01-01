# Move an existing plugin to hermes_sdk

The goal is a plugin that does exactly what it did before, with users' settings and data untouched. Work through the steps in order.

1. [Decide whether to move](#1-decide-whether-to-move)
2. [Record what it does today](#2-record-what-it-does-today)
3. [Convert it](#3-convert-it)
4. [Handle what changes silently](#4-handle-what-changes-silently)
5. [Compare old and new](#5-compare-old-and-new)
6. [Pass the checks](#6-pass-the-checks)
7. [Release it](#7-release-it)

## 1. Decide whether to move

Run `inventory.py PLUGIN_DIR`. It reads the code, lists every part of the old API with its replacement, and ends with one word.

| Result | Meaning | What to do |
|---|---|---|
| `MOVE` | Every part has a replacement | Move when it suits you. Listed plugins may stay on `register(ctx)` |
| `STAY` | Something has no replacement | Keep `register(ctx)`. Fix what `preflight.py PLUGIN_DIR --listed` reports, and [open an issue](https://github.com/NousResearch/hermes-agent/issues) for the missing part |
| `MIXED` | It has both `register` and `plugin = Plugin()` | Finish the move or undo it. Hermes uses `register` and ignores the rest |
| `DONE` | Already on the SDK | Go to step 6 |

- The catalog is moving to `hermes_sdk` in every **new** Python plugin: since 22 December 2026 CI warns for one week about a new plugin on `register(ctx)` (or until a release ships the SDK), then rejects it. If such a plugin gets `STAY`, tell the user before you write any code. The choice is to leave that feature out or to wait. A workaround gets the plugin declined.
- Move the whole plugin at once. The two styles do not work side by side.
- "Not in this map" means the name is unknown, not that it is impossible. Look in the SDK reference (`SKILL.md` says where it is). If it is not there, treat it as having no replacement.

Never drop a feature without asking the user.

## 2. Record what it does today

```bash
git -C PLUGIN_DIR worktree add OLD_DIR HEAD
python3 scripts/preflight.py PLUGIN_DIR --listed
```

`PLUGIN_DIR` is the folder with `plugin.yaml`. `OLD_DIR` is a new folder next to it, which keeps the old version unchanged while you work. Write both paths in full. If the plugin is in a subfolder of its repository, use the same subfolder of `OLD_DIR` in the commands below.

Write down which checks fail now, so you can tell old problems from new ones. If the plugin has tests, run them. If it has none, call its main tools and commands once and keep the output.

## 3. Convert it

Go file by file, in this order. `build.md` has a complete example of each part, and `hooks.md` lists every event.

### The entry point

```python
# before
def register(ctx):
    ctx.register_tool("trips_add", "trips", SCHEMA, add_trip)
```

```python
# after
from hermes_sdk import Plugin

plugin = Plugin()
```

Delete `register`. Everything it registered becomes a declaration next to the function it belongs to. If your functions are in other files, create `plugin = Plugin()` in one small file, import it from there with a dot, and import every file that declares something from `__init__.py`. A file nobody imports registers nothing.

### Tools

The schema and the handler become one typed function. For more than one or two tools, or tools that are registered in a loop or from a table, let the script write them:

```bash
python3 scripts/port_tools.py OLD_DIR --out PLUGIN_DIR/sdk_tools.py
```

It loads the old plugin, reads every tool it registered, and writes the typed functions with the same names, toolsets, descriptions, arguments, limits and choices. Then it compares them with the original and lists anything to look at. Finish it in three steps:

1. Fill in `_run`, where every tool ends up, so that it calls your existing code. If there is an `available` function, compare it with the old `check_fn`.
2. Make `__init__.py` offer the result: `from .sdk_tools import plugin`. Declare the hooks and commands on that same `plugin`.
3. Pass `ctx.services` down to code that reads a key, a setting or a folder.

SDK tools are plain functions. Call an old `async` handler with `asyncio.run(handler(args))`.

This is what one tool looks like before and after:

```python
# before
SCHEMA = {
    "name": "trips_add",
    "description": "Add an item to a trip.",
    "parameters": {
        "type": "object",
        "properties": {
            "trip": {"type": "string", "description": "Trip name"},
            "count": {"type": "integer", "description": "How many", "minimum": 1},
            "size": {"type": "string", "enum": ["small", "large"]},
        },
        "required": ["trip"],
    },
}


def add_trip(args, **kwargs):
    if not args["trip"].strip():
        return json.dumps({"error": "Give the trip a name"})
    return json.dumps({"trip": args["trip"], "count": args.get("count", 1), "session": kwargs.get("session_id")})
```

```python
# after
from typing import Annotated, Literal

from pydantic import Field

from hermes_sdk import Plugin, ToolCall, ToolError

plugin = Plugin()


@plugin.tool(toolset="trips")
def trips_add(
    ctx: ToolCall,
    trip: Annotated[str, Field(description="Trip name")],
    count: Annotated[int | None, Field(description="How many", ge=1)] = None,
    size: Literal["small", "large"] | None = None,
) -> dict[str, object] | ToolError:
    """Add an item to a trip."""
    if not trip.strip():
        return ToolError("Give the trip a name")
    return {"trip": trip, "count": count or 1, "session": ctx.session_id}
```

- Keep the tool's name, its toolset and its description exactly. Users' settings and the model depend on them.
- `required` arguments have no default. Give every other argument a default, and allow `None` if the old code coped with it.
- Return the value itself instead of `json.dumps(...)`, and `ToolError` instead of a JSON error.
- `kwargs["session_id"]` is `ctx.session_id`, and `kwargs["task_id"]` is `ctx.task_id`.

### Hooks

One old hook can become several, because the SDK separates watching from changing and deciding.

```python
# before
def guard(tool_name="", args=None, **kwargs):
    if tool_name == "terminal" and "shutdown" in args.get("command", ""):
        return {"action": "block", "message": "Refused"}
    if tool_name == "web_search":
        return {"action": "modify", "args": {"limit": 5}}


def register(ctx):
    ctx.register_hook("pre_tool_call", guard)
    ctx.register_hook("pre_llm_call", lambda **kwargs: {"context": "Be brief."})
```

```python
# after
from hermes_sdk import HookContext, Plugin, tool, turn
from hermes_sdk.hooks import AddContext, ModifyArgs, ToolBlock, ToolProposed, TurnInput

plugin = Plugin()


@plugin.on(tool.before_call)
def guard(ctx: HookContext, event: ToolProposed) -> ToolBlock | None:
    command = str((event.args or {}).get("command", ""))
    return ToolBlock("Refused") if event.tool_name == "terminal" and "shutdown" in command else None


@plugin.on(tool.edit_args)
def limit(ctx: HookContext, event: ToolProposed) -> ModifyArgs | None:
    return ModifyArgs({"limit": 5}) if event.tool_name == "web_search" else None


@plugin.on(turn.before_start)
def brief(ctx: HookContext, event: TurnInput) -> AddContext:
    return AddContext("Be brief.")
```

- Events are copies. Changing one does nothing, so return the change.
- `on_session_end` becomes `turn.end`, because it always ran after every turn. If the old code meant "the conversation is over", use `session.close`.
- Some fields have new names. Live objects such as `gateway`, `session_store` and `error` are not passed. Compare your code with the fields in `hooks.md`.

### Settings, keys and files

| Before | After |
|---|---|
| `ctx.get_config("tone", "calm")` | `services.settings.get("tone", "calm")` |
| `get_secret("TRIPS_KEY")`, or reading it straight from the environment | `services.secrets.get("TRIPS_KEY")`, with the name in `requires_env` or `optional_env` |
| `ctx.state.get(...)`, `ctx.state.set(...)` | `services.state.get(...)`, `services.state.set(...)` |
| `plugin_data_dir("trips")` | `services.data_dir`, then `mkdir(parents=True, exist_ok=True)` before the first write |
| `ctx.llm.complete(...).text` | `services.llm.complete(...)`, which returns the text |

Get `services` from the `ctx` of the call you are in: `ctx.services` in tools, hooks, commands and set-up. Do not keep one in a global variable. Code that ran in `register` and opened files, connections or threads moves to `@plugin.setup`, with `ctx.on_cleanup(...)` to close them.

**Saved data.** `services.data_dir` is `plugin-data/<plugin name>`, which is the old folder if the name is all lower case and the plugin used its own name. If `inventory.py` prints `SAVED DATA AT RISK`, keep reading the old folder through `services.profile_home / "plugin-data" / "<old folder>"`. Never rename the plugin during the move: settings, saved data and the user's list of enabled plugins all use the name.

### Commands

`ctx.register_command` becomes `@plugin.command`. `ctx.register_cli_command` becomes one `@plugin.cli_command("name sub", arguments=...)` per subcommand, without an argparse parser. `args.name` becomes `args["name"]`, and a printed line becomes `ctx.echo(...)` or the returned text.

### Tests

Old tests usually build a fake `ctx`, call `register(ctx)` and replace `get_secret`. None of that exists any more. Keep what each test expects and change how it gets there:

```python
from hermes_sdk.testing import FakeServices, TestHost

services = FakeServices(secrets={"TRIPS_KEY": "test-key"}, settings={"tone": "calm"})
with TestHost(plugin, services=services) as host:
    assert host.call_tool("trips_add", {"trip": "Rome"})["trip"] == "Rome"
```

`host.fire_hook(event, payload)` does the same for hooks, and `host.run_command(name, arguments)` for slash commands and CLI commands.

### Everything else

`inventory.py` names the replacement for each part it finds. The full list is in `assets/legacy-map.json`.

## 4. Handle what changes silently

These are the differences between a plugin and a faithful copy of it on the SDK. Check each one against your code.

| Case | Before | After |
|---|---|---|
| The model sends an argument you did not list | Your code received it | Refused before your code runs |
| An argument is missing or has the wrong type | Your code raised an error | Refused, with a message the model can act on |
| The model leaves out an argument that has a `default` in the schema | The argument was missing | Your code receives the default |
| `null` for an argument with a default | Your code received `None` | Refused, unless the type allows it: `int \| None = None` |
| A decimal or a yes/no value sent as text: `"7.5"`, `"true"` | Hermes repaired it | Refused, unless the argument has `Field(strict=False)`. `port_tools.py` adds it |
| An object sent as text: `"{\"a\": 1}"` | Hermes repaired it | Refused, with a message. The model can try again |
| `5` for an argument that allows decimals | `5` | `5.0`, which can matter in a web address. `port_tools.py` turns it back into `5` |
| `4.0` for a whole number | `4.0` | `4` |
| Your code changes `event.args` or a list in it | Sometimes changed the real call | Changes only your copy |
| The plugin runs in its own process (`isolation: host`) | `hermes <name>` commands were missing | They work |
| An optional input typed `T \| None` | The model saw the plain type | It sees "type or null". To keep the schema, type it `Any` with `json_schema_extra={"type": ...}` and convert in the handler |
| A docstring on your `ToolParams` class | Not sent | The model sees it as the parameters' description. Use a comment |
| Calling a tool from a hook or a command (`ctx.dispatch_tool`) | Worked anywhere | `services.tools.call` works only inside a running tool. Elsewhere it returns an error |
| A group added with `plugin.include` that declares `setup` | — | Refused. Declare setup on the exported `plugin` |
| A CLI positional taking one or more values (`nargs="+"`) | Any number | No such argument. Use optional positionals up to a limit, and say so in the release notes |
| Your package is installed and also imported by name | Your folder's copy or the installed one | An old installed copy can load after an update. Import the folder's own (a relative import, or its `src` first on `sys.path`) |

If your old handler read arguments that were not in the schema, add them now. The model was using them.

## 5. Compare old and new

```bash
python3 scripts/compare.py OLD_DIR PLUGIN_DIR
```

It loads both versions in a real Hermes and lists everything that went missing or changed. `SAME` means nothing did. Fix each line, or agree it with the user and put it in the release notes.

Then call the main tools and commands in both versions with the same input, and compare the answers. `compare.py` does not run your code.

## 6. Pass the checks

```bash
python3 scripts/preflight.py PLUGIN_DIR --write-manifest
```

Fix every `FAIL` using the section of `gates.md` it names, and run it again until it says `READY`. Commit `plugin.yaml` with the code.

Your own tests and CI need `hermes_sdk` too: sparse-checkout `hermes_sdk` from the oldest Hermes you support, install `pydantic`, and put that checkout on `sys.path`. Pytest will also try to import the repository's `__init__.py` as a test package. In the conftest inside your tests folder, register a plugin object from `pytest_configure` whose `pytest_collect_directory` returns `pytest.Dir` for the repository root. A conftest at the root cannot do this, because it is imported as part of that package.

## 7. Release it

1. Raise `version`. Moving to the SDK needs a newer Hermes, so treat it as a big release.
2. Set `requires_hermes` to the first release with the SDK. Users on an older Hermes then keep the version they have.
3. Say what changed in the README or release notes, including every difference from step 5.
4. Follow `submit.md` to update the catalog entry.
5. Remove the copy of the old version: `git -C PLUGIN_DIR worktree remove OLD_DIR`.
