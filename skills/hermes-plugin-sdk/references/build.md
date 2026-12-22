# Build a plugin with hermes_sdk

Every example is a complete `__init__.py` that passes the catalog checks. Copy the nearest one and change it.

- [The rules that trip people up](#the-rules-that-trip-people-up)
- [Tools](#tools)
- [Hooks](#hooks)
- [Slash commands and CLI commands](#slash-commands-and-cli-commands)
- [Settings, secrets and saved data](#settings-secrets-and-saved-data)
- [Calling the internet](#calling-the-internet)
- [Asking the user's model](#asking-the-users-model)
- [Set-up, clean-up and background work](#set-up-clean-up-and-background-work)
- [Changing requests](#changing-requests)
- [Speech, search, images and other providers](#speech-search-images-and-other-providers)
- [Model providers](#model-providers)
- [Memory](#memory)
- [Chat platforms](#chat-platforms)
- [Offline tests](#offline-tests)
- [What the SDK does not cover](#what-the-sdk-does-not-cover)

## The rules that trip people up

1. **Import Hermes only through `hermes_sdk`.** The check reads every Python file outside `tests/`, including helper scripts, type-only imports and `try` fallbacks.
2. **Import your own files relatively** (`from .helpers import x`). A file of yours called `utils.py` or `tools.py`, imported as `import utils`, is read as Hermes' own package and refused.
3. **Export one object called `plugin`** from `__init__.py`: `plugin = Plugin()`. A function called `register` beside it takes over, and Hermes ignores the SDK part.
4. **Never write `provides_tools`, `provides_hooks` or `provides_middleware` by hand.** `preflight.py PLUGIN_DIR --write-manifest` fills them in.
5. **Keep the plugin's name in lower case.** Capital letters change where its data is stored.
6. **Work that needs a resource goes in `@plugin.setup`**, not at the top of the file. The top of the file also runs during the checks.
7. **Create `services.data_dir` before writing to it.** Hermes does not.

## Tools

```python
from typing import Annotated, Literal

from pydantic import Field

from hermes_sdk import Plugin, ToolCall, ToolError

plugin = Plugin()


@plugin.tool(toolset="weather", summary="Look up the weather")
def weather_now(
    ctx: ToolCall,
    city: Annotated[str, Field(description="City name, such as Leeds", min_length=1)],
    units: Annotated[Literal["metric", "imperial"], Field(description="Units to answer in")] = "metric",
) -> dict[str, object] | ToolError:
    """Get the current weather for one city. Use it when the user asks about the weather now."""
    known = {"leeds": 11}
    if city.lower() not in known:
        return ToolError(f"No weather station for {city}", {"city": city})
    return {"city": city, "temperature": known[city.lower()], "units": units}
```

- The function's name is the tool's name. Pick one no built-in tool uses, and start it with your plugin's name.
- The docstring is what the model reads. Say what the tool does and when to use it. `summary` is the short label in lists.
- `ctx: ToolCall` must come first, and can be left out. `ctx.session_id`, `ctx.session.cwd`, `ctx.interrupted` and `ctx.services` come from it.
- Hermes refuses unknown and mistyped arguments before your code runs. Add limits with `Field(ge=1, le=50)`.
- Models sometimes send a value as text. Hermes repairs whole numbers and lists. For `float` and `bool` arguments, add `Field(strict=False)` to accept `"7.5"` and `"true"` as well.
- Return a string, or anything JSON can hold. Return `ToolError(message, details)` for a failure the model can act on. Raise only for bugs.
- Tools are plain functions. `async def` is refused, and so are `bytes` arguments: take base64 text instead.
- `available=check` hides the tool until `check()` or `check(services)` returns `True`, for example until a key is set.

## Hooks

```python
from hermes_sdk import HookContext, Plugin, model, tool, turn
from hermes_sdk.hooks import AddContext, ModifyArgs, ModelOutput, ToolBlock, ToolFinished, ToolProposed, TurnInput

plugin = Plugin()


@plugin.on(turn.before_start)
def add_context(ctx: HookContext, event: TurnInput) -> AddContext | None:
    """Add text for the model before it answers."""
    return AddContext("The user prefers short answers.") if event.is_first_turn else None


@plugin.on(tool.before_call)
def guard(ctx: HookContext, event: ToolProposed) -> ToolBlock | None:
    """Stop a tool call. Return None for no opinion."""
    if event.tool_name == "terminal" and "shutdown" in str((event.args or {}).get("command", "")):
        return ToolBlock("Shutting the machine down is not allowed.")
    return None


@plugin.on(tool.edit_args)
def cap_results(ctx: HookContext, event: ToolProposed) -> ModifyArgs | None:
    """Change some arguments. List only the ones that change."""
    if event.tool_name == "web_search" and int((event.args or {}).get("limit") or 5) > 10:
        return ModifyArgs({"limit": 10})
    return None


@plugin.on(tool.finished)
def watch(ctx: HookContext, event: ToolFinished) -> None:
    """Observe only: the return value is ignored."""
    ctx.services.state.set("last_tool", event.tool_name)


@plugin.on(model.output, hold_stream=True)
def sign(ctx: HookContext, event: ModelOutput) -> str | None:
    """Rewrite the reply. hold_stream waits for the whole reply, so the user sees the new text."""
    return f"{event.response_text}\n\n(checked)" if event.response_text else None
```

- `references/hooks.md` lists every event with its fields and the answers it takes.
- `turn.end` runs at the end of **every turn**. For the end of a conversation use `session.close`.
- Fields can be missing. Treat every field of an event as optional.
- If a `tool.before_call` or `tool.edit_args` handler raises, Hermes refuses that tool call. A bug there can block every tool, so test it with odd input. Errors in events that only watch are logged, and the call goes on.
- Two plugins can edit the same reply. Test yours alone, then together with another one, in both orders.

## Slash commands and CLI commands

```python
from collections.abc import Mapping

from hermes_sdk import Choice, CliArgument, CliContext, CliResult, CommandContext, Plugin

plugin = Plugin()


@plugin.command("notes", "Show or clear your notes", args_hint="[clear]")
def notes(ctx: CommandContext, raw_args: str) -> str:
    """/notes in any chat."""
    if raw_args.strip() == "clear":
        answer = ctx.ask_choice("Delete every note?", (Choice("yes", "Delete"), Choice("no", "Keep")))
        if answer != "yes":  # None: cancelled, or this surface has no picker
            return "Kept your notes."
        ctx.services.state.delete("notes")
        return "Deleted your notes."
    return str(ctx.services.state.get("notes", "No notes yet."))


@plugin.cli_command(
    "notes export",
    "Print the notes",
    arguments=(CliArgument("format", choices=("text", "json")), CliArgument("--limit", kind=int, default=20), CliArgument("--quiet", flag=True)),
)
def export(ctx: CliContext, args: Mapping[str, object]) -> CliResult:
    """hermes notes export text --limit 5"""
    if not args["quiet"]:
        ctx.echo(f"Exporting up to {args['limit']} notes")
    return CliResult(str(ctx.services.state.get("notes", "")), 0)
```

- A command that keeps running loops on `while not ctx.wait(seconds):`, which ends on Ctrl-C.
- `ctx.ui` asks questions in the terminal with `ask`, `confirm`, `choose` and `checklist`. When nobody is there to answer, `confirm` returns `False` and the others return `None`. Treat both as "no". In `TestHost`, `ctx.ui` is `None` unless you supply one.

## Settings, secrets and saved data

| What | Where | Notes |
|---|---|---|
| A choice the user makes | `services.settings.get(key, default)` | Describe it under `config_schema` in `plugin.yaml` and Hermes Desktop draws the form |
| An API key | `services.secrets.get(NAME)` | List `NAME` under `requires_env` or `optional_env`. Never read the environment or a file |
| Small values | `services.state` | JSON only, saved at once |
| Files and databases | `services.data_dir` | Create the folder first |
| Files the user should receive | `services.media_dir("audio")` | Put `MEDIA:<path>` on its own line in the reply |

```python
import json
import sqlite3
from contextlib import closing

from hermes_sdk import Plugin, Services, ToolCall, ToolError

plugin = Plugin()


def database(services: Services) -> sqlite3.Connection:
    folder = services.data_dir
    folder.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(folder / "data.db", check_same_thread=False)
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("CREATE TABLE IF NOT EXISTS trips (name TEXT PRIMARY KEY, items TEXT NOT NULL)")
    return connection


@plugin.tool
def trips_save(ctx: ToolCall, name: str, items: list[str]) -> str | ToolError:
    """Save the packing list of one trip."""
    limit = ctx.services.settings.get("max_items", 50)
    if isinstance(limit, int) and len(items) > limit:
        return ToolError("Too many items", {"limit": limit})
    with closing(database(ctx.services)) as connection, connection:
        connection.execute("INSERT OR REPLACE INTO trips VALUES (?, ?)", (name, json.dumps(items)))
    return f"Saved {len(items)} items for {name}"
```

Ask for the folder, settings and secrets inside each call. Hermes can serve several profiles at once, and a value kept from an earlier call may belong to another one.

## Calling the internet

```python
from urllib.parse import quote

from hermes_sdk import HttpError, Plugin, ToolCall, ToolError

plugin = Plugin()


@plugin.tool
def books_find(ctx: ToolCall, title: str) -> object:
    """Find a book by its title."""
    key = ctx.services.secrets.get("BOOKS_API_KEY")
    if not key:
        return ToolError(f"Set BOOKS_API_KEY in {ctx.services.secrets.location()}")
    try:
        answer = ctx.services.http.request(
            "GET", f"https://api.example.com/books?q={quote(title)}", headers={"Authorization": f"Bearer {key}"}, timeout=20
        )
    except HttpError as exc:
        return ToolError(str(exc), {"reason": exc.reason})
    return answer.json() if answer.status == 200 else ToolError("The book service refused the request", {"status": answer.status})
```

`services.http` refuses private addresses and never follows redirects. For a sign-in with OAuth, declare the client under `oauth:` in `plugin.yaml` and use `services.oauth`: Hermes keeps the token, and your code never sees it.

## Asking the user's model

```python
from hermes_sdk import Plugin, ToolCall

plugin = Plugin()
plugin.auxiliary_task("titles", display_name="Note titles", description="Writes a title for each note")


@plugin.tool
def notes_title(ctx: ToolCall, text: str) -> str:
    """Write a short title for a note."""
    messages = [{"role": "user", "content": f"Write a title of at most six words for:\n\n{text}"}]
    return ctx.services.llm.complete(messages, task="titles", max_tokens=2048, timeout=60).strip()
```

`complete` returns the text itself. Leave room in `max_tokens`: reasoning models spend it before they answer. For JSON, use `services.llm.structured(instructions, [text], schema=...)`.

## Set-up, clean-up and background work

```python
import asyncio

from hermes_sdk import Plugin, SetupContext

plugin = Plugin()


@plugin.setup
def start(ctx: SetupContext) -> None:
    """Runs once when a profile switches the plugin on."""
    folder = ctx.services.data_dir
    folder.mkdir(parents=True, exist_ok=True)
    log = (folder / "log.txt").open("a", encoding="utf-8")
    ctx.on_cleanup(log.close)  # straight after opening, so a later error still closes it

    async def heartbeat() -> None:
        while True:
            print("still running", file=log, flush=True)
            await asyncio.sleep(3600)

    ctx.spawn(heartbeat())


@plugin.idle_task("tidy", interval_hours=24)
def tidy(services, run) -> str:
    """Runs now and then while Hermes is idle."""
    return "Nothing to tidy"
```

- `ctx.spawn(coroutine)` starts background work. Hermes runs it, and cancels it when the plugin is switched off or reloaded.
- `ctx.on_cleanup(callback)` runs at the same moments.
- The catalog checks never run `@plugin.setup`. `preflight.py` does.

## Changing requests

```python
import json

from hermes_sdk import Plugin, middleware

plugin = Plugin()
recent: dict[str, object] = {}


@plugin.middleware(middleware.tool_request)
def fewer_results(ctx: middleware.MiddlewareContext, event: middleware.ToolRequest) -> middleware.ReplaceArgs | None:
    """Replace a tool's arguments before Hermes checks them. Give the full set."""
    return middleware.ReplaceArgs({**event.args, "limit": 5}) if event.tool_name == "web_search" else None


@plugin.middleware(middleware.tool_execution)
def cache(ctx: middleware.MiddlewareContext, event: middleware.ToolExecution, next_call: middleware.Next) -> object:
    """Wrap a tool that has already been checked. Call next_call() at most once."""
    if event.tool_name != "weather_now":
        return next_call()
    key = json.dumps([ctx.services.profile, dict(event.args)], sort_keys=True)  # one Hermes can serve several profiles
    if key in recent:
        return middleware.Return(recent[key])
    result = next_call()
    if not result.lossy:  # lossy: .value is only a preview
        recent[key] = result.value
    return result
```

- `next_call()` returns a wrapper around the tool's answer. Read `.value`, and return the wrapper itself to pass the answer on unchanged.
- Use `middleware.Return(value)` to give an answer of your own.
- Prefer a hook when one fits. Middleware runs on every call, so keep it quick.

## Speech, search, images and other providers

```python
from typing import Any
from urllib.parse import quote

from hermes_sdk import HttpError, Plugin, Services
from hermes_sdk.providers import WebSearchProvider

plugin = Plugin()


class Library(WebSearchProvider):
    name = "library"

    def __init__(self, services: Services) -> None:
        self.services = services

    def is_available(self) -> bool:
        return bool(self.services.secrets.get("LIBRARY_KEY"))

    def supports_search(self) -> bool:
        return True

    def search(self, query: str, limit: int = 5) -> dict[str, Any]:
        key = self.services.secrets.get("LIBRARY_KEY")
        try:
            answer = self.services.http.request("GET", f"https://library.example.com/search?q={quote(query)}", headers={"Authorization": f"Bearer {key}"})
        except HttpError as exc:
            return {"success": False, "error": str(exc)}
        if answer.status != 200:
            return {"success": False, "error": f"The library answered with status {answer.status}"}
        found = answer.json()
        rows = found if isinstance(found, list) else []
        return {"success": True, "data": {"web": [{"title": r["title"], "url": r["url"], "description": ""} for r in rows[:limit]]}}


def library(services: Services) -> WebSearchProvider:
    """Hermes calls this with the profile's services."""
    return Library(services)


plugin.provider(library)
```

`hermes_sdk.providers` has the base classes for speech, transcription, images, video, browsers, terminals, web search, delegation, context engines, `@` references and secret stores. Pass an instance when the provider needs no settings or secrets, and a function taking `Services` when it does. Speech can also use `plugin.speech(factory)`. Call `provider`, `memory` and `speech` as shown. They are not decorators.

## Model providers

A model provider is its own package with `kind: model-provider` in `plugin.yaml`.

```python
from hermes_sdk import Plugin
from hermes_sdk.providers import ProviderProfile

plugin = Plugin()
plugin.provider(
    ProviderProfile(
        name="example-ai",
        display_name="Example AI",
        base_url="https://api.example.com/v1",
        env_vars=("EXAMPLE_AI_API_KEY",),
        fallback_models=("example-large",),
    )
)
```

To ship one inside another plugin, put it in a direct subfolder and list that folder under `provides_model_providers` in the parent. Name the folder after your provider. Both packages are checked.

## Memory

```python
from typing import Any

from hermes_sdk import Plugin
from hermes_sdk.memory import MemoryProvider

plugin = Plugin()


class Notebook(MemoryProvider):
    name = "notebook"

    def __init__(self) -> None:
        self.lines: list[str] = []

    def is_available(self) -> bool:
        return True

    def initialize(self, session_id: str, **kwargs: Any) -> None:
        self.lines = []

    def prefetch(self, query: str, *, session_id: str = "") -> str:
        return "\n".join(self.lines[-5:])

    def sync_turn(self, user_content: str, assistant_content: str, **kwargs: Any) -> None:
        self.lines.append(user_content[:200])

    def get_tool_schemas(self) -> list[dict[str, Any]]:
        return []


def notebook() -> MemoryProvider:
    """Build a new one each time: every session gets its own."""
    return Notebook()


plugin.memory(notebook)
```

Only one memory provider is active, and the user picks it. Tell them which name to put in `memory.provider`.

## Chat platforms

```python
from hermes_sdk import Plugin, Services
from hermes_sdk.platform import ChatInfo, Dispatch, Outbound, Platform, PlatformAdapter, Receipt, ReportFailure

plugin = Plugin()


class Adapter:
    def __init__(self, services: Services) -> None:
        self.services = services
        self.dispatch: Dispatch | None = None

    async def connect(self, dispatch: Dispatch, *, report_failure: ReportFailure, is_reconnect: bool) -> bool:
        self.dispatch = dispatch  # valid until this connection ends: await it with an Inbound for each message
        return True

    async def disconnect(self) -> None:
        self.dispatch = None

    async def send(self, message: Outbound) -> Receipt:
        return Receipt(success=True, message_id="1")

    async def get_chat_info(self, chat_id: str) -> ChatInfo:
        return ChatInfo(name=chat_id, kind="dm")


def available(services: Services) -> bool:
    return bool(services.secrets.get("PIGEON_TOKEN"))


def create(services: Services) -> PlatformAdapter:
    return Adapter(services)


plugin.platform(Platform(name="pigeon", label="Pigeon post", available=available, create=create))
```

Only return `success=True` when the whole message arrived. Call `report_failure(reason, retryable=True)` when the connection drops. Telegram buttons and API-server routes do not need a platform: use `@plugin.button(prefix)` and `@plugin.http_route(method, path)`.

## Offline tests

`hermes_sdk.testing` runs a plugin in memory. It needs no profile and no network, and anything you did not supply raises instead of reaching the real thing.

```python
from hermes_sdk import Plugin, ToolCall, tool
from hermes_sdk.hooks import ToolBlock, ToolProposed
from hermes_sdk.testing import FakeServices, TestHost

plugin = Plugin()


@plugin.tool
def greet(ctx: ToolCall, name: str) -> str:
    """Greet somebody."""
    return f"{ctx.services.settings.get('greeting', 'Hi')} {name}"


@plugin.on(tool.before_call)
def guard(ctx, event: ToolProposed) -> ToolBlock | None:
    return ToolBlock("not him") if (event.args or {}).get("name") == "Bob" else None


def check() -> None:
    with TestHost(plugin, services=FakeServices(settings={"greeting": "Hello"})) as host:
        assert host.call_tool("greet", {"name": "Ada"}) == "Hello Ada"
        assert host.fire_hook(tool.before_call, ToolProposed(tool_name="greet", args={"name": "Bob"})) == [{"action": "block", "message": "not him"}]


if __name__ == "__main__":
    check()
```

The scaffold's `tests/test_plugin.py` shows the same thing with pytest. Test through `host.call_tool`, never by calling the function yourself: only the first goes through argument checking. Use `async with TestHost(plugin)` when set-up starts background work. `TestHost` cannot call providers, so build those yourself: `Library(FakeServices(secrets={"LIBRARY_KEY": "test"}, http=your_fake).to_services())`, where `your_fake` has the same `request` method as `services.http`.

Offline tests do not replace a real run. `preflight.py` loads the plugin in a real Hermes, in both hosting modes.

## What the SDK does not cover

There is no SDK route for: events between plugins or to a plugin's own Desktop half, reactions and thread titles, raw platform handlers, dashboard sign-in providers, password-manager backends, replacing a built-in tool, reading or changing Hermes' own settings (only its language and terminal type can be read, through `services.host_settings`), and running an agent inside a plugin.

If your idea needs one of these, say so before building. Hermes asks for an [issue](https://github.com/NousResearch/hermes-agent/issues) describing the need rather than a workaround, and a plugin that patches around it is declined. Desktop screens use the separate [Desktop SDK](https://hermes-agent.nousresearch.com/docs/developer-guide/desktop-plugin-sdk).
