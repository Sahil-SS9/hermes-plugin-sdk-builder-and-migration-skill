"""Do the examples in build.md do what the text says? Loading is not enough: real_checks.py runs this in Hermes.

    example_behaviour.py path/to/build.md in_process|host
"""

import contextlib
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import threading
import time
import types
from http.server import BaseHTTPRequestHandler, HTTPServer

GUIDE, MODE = pathlib.Path(sys.argv[1]).read_text(), sys.argv[2]
code, heading = {}, ""
for title, block in re.findall(r"^#+ ([^\n]+)$|^```python\n(.*?)^```$", GUIDE, re.M | re.S):
    heading = title or heading
    if "plugin = Plugin(" in block:
        code[heading] = block
ran = bad = 0


@contextlib.contextmanager
def profile(plugins, manifests=None, config=""):
    """A throwaway Hermes home with these plugins switched on: {name: source of __init__.py}."""
    with tempfile.TemporaryDirectory(prefix="behaviour-", ignore_cleanup_errors=True) as folder:
        home = pathlib.Path(folder)
        os.environ["HERMES_HOME"] = str(home)
        for name, source in plugins.items():
            (home / "plugins" / name).mkdir(parents=True)
            manifest = (manifests or {}).get(name) or f"name: {name}\nversion: 1.0.0\ndescription: d\n"
            (home / "plugins" / name / "plugin.yaml").write_text(manifest, encoding="utf-8")
            (home / "plugins" / name / "__init__.py").write_text(source, encoding="utf-8")
        (home / "config.yaml").write_text(f"plugins:\n  enabled: [{', '.join(plugins)}]\n  isolation: {MODE}\n{config}", encoding="utf-8")
        from hermes_cli.plugins import discover_plugins, get_plugin_manager

        discover_plugins(force=True)
        manager = get_plugin_manager()
        if failed := [(p.manifest.name, p.error) for p in manager.failed_loads()]:
            raise SystemExit(f"did not load, so nothing was tested: {failed}")
        try:
            yield home, manager
        finally:
            manager.unload()
            if host := manager._running_plugin_host():
                host.shutdown()


def check(label, got, want):
    global ran, bad
    good = want(got) if callable(want) else got == want
    ran += 1
    bad += not good
    print(f"[{MODE}] {'ok   ' if good else 'WRONG'} {label}" + ("" if good else f"\n       got {str(got)[:400]}"))


def call(name, args):
    from tools.calls import handle_function_call
    text = handle_function_call(name, args, session_id="s", task_id="t", tool_call_id="c")
    try:
        return json.loads(text)
    except ValueError:
        return text


def cli(home, *argv):
    run = subprocess.run([sys.executable, "-m", "hermes_cli.main", *argv], capture_output=True, text=True, timeout=120, env={**os.environ, "HERMES_HOME": str(home)}, stdin=subprocess.DEVNULL)
    return run.returncode, run.stdout.strip()


def session(names, manifests=None, config=""):
    return profile({n: code[h] for n, h in names.items()}, manifests or {}, config)


common = {"session_id": "s", "task_id": "t", "turn_id": "u"}
with session({"weather": "Tools"}) as (home, manager):
    check("tool: normal result", call("weather_now", {"city": "Leeds"}), {"city": "Leeds", "temperature": 11, "units": "metric"})
    check("tool: ToolError reaches the model with details", call("weather_now", {"city": "Rome"}), {"error": "No weather station for Rome", "city": "Rome"})
    check("tool: a value outside the choices is refused", call("weather_now", {"city": "Leeds", "units": "x"}), lambda g: g.get("error_type") == "invalid_arguments")
    check("tool: an empty city is refused", call("weather_now", {"city": ""}), lambda g: g.get("error_type") == "invalid_arguments")
with session({"rules": "Hooks"}) as (home, manager):
    def hook(name, **fields):
        return manager.invoke_hook(name, **common, **fields)

    def start(first):
        return hook("pre_llm_call", user_message="hi", conversation_history=[], is_first_turn=first, model="m", platform="cli", sender_id="")

    check("hook: context on the first turn only", [start(True), start(False)], [[{"context": "The user prefers short answers."}], []])

    def ask(tool, args):
        return hook("pre_tool_call", tool_name=tool, args=args, tool_call_id="c")

    check("hook: the guard blocks a shutdown", str(ask("terminal", {"command": "shutdown now"})), lambda g: "not allowed" in g)
    check("hook: other commands pass", str(ask("terminal", {"command": "ls"})), lambda g: "not allowed" not in g)
    check("hook: a high limit is cut to 10", str(ask("web_search", {"query": "x", "limit": 50})), lambda g: "'limit': 10" in g)
    check("hook: a low limit stays", str(ask("web_search", {"query": "x", "limit": 5})), lambda g: "'limit': 10" not in g)
    check("hook: the reply is rewritten", hook("transform_llm_output", response_text="Done", model="m", platform="cli"), ["Done\n\n(checked)"])
with session({"notes": "Slash commands and CLI commands"}) as (home, manager):
    from hermes_cli.plugins import get_plugin_command_handler
    notes = get_plugin_command_handler("notes")
    check("slash command: default answer", str(notes("")), "No notes yet.")
    check("slash command: nobody to ask means keep", str(notes("clear")), "Kept your notes.")
    check("CLI: runs with a message", cli(home, "notes", "export", "text", "--limit", "5"), (0, "Exporting up to 5 notes"))
    check("CLI: quiet", cli(home, "notes", "export", "json", "--quiet"), (0, ""))
    check("CLI: a wrong choice is refused", cli(home, "notes", "export", "xml")[0], 2)
asking = """
from hermes_sdk import Choice, Plugin
plugin = Plugin()
@plugin.cli_command("asker ask")
def ask(ctx, args):
    return repr([ctx.ui.ask("Name?"), ctx.ui.confirm("Sure?"), ctx.ui.choose("Which?", (Choice("a", "A"),))])
"""
with profile({"asker": asking}) as (home, manager):
    check("CLI: nobody at the keyboard means no", cli(home, "asker", "ask")[1], lambda g: g.endswith("[None, False, None]"))
with session({"trips": "Settings, secrets and saved data"}, config="  entries:\n    trips:\n      settings: {max_items: 2}\n") as (home, manager):
    check("data: saved in the plugin's own folder", [call("trips_save", {"name": "Rome", "items": ["a", "b"]}), (home / "plugin-data/trips/data.db").is_file()], ["Saved 2 items for Rome", True])
    check("settings: the user's limit is used", call("trips_save", {"name": "Rome", "items": ["a", "b", "c"]}), {"error": "Too many items", "limit": 2})
with session({"books": "Calling the internet"}, manifests={"books": "name: books\nversion: 1.0.0\ndescription: d\nrequires_env: [BOOKS_API_KEY]\n"}) as (home, manager):
    check("network: without a key the model is told where to put it", call("books_find", {"title": "Emma"}), lambda g: "Set BOOKS_API_KEY in " in g.get("error", "") and ".env" in g["error"])
counted = code["Tools"].replace('    known = {"leeds": 11}\n', '    known = {"leeds": 11}\n    count = ctx.services.state.get("calls", 0) + 1\n    ctx.services.state.set("calls", count)\n').replace('"units": units}', '"units": units, "calls": count}')
with profile({"weather": counted, "faster": code["Changing requests"]}) as (home, manager):
    from hermes_cli.middleware import apply_tool_request_middleware
    got = apply_tool_request_middleware("web_search", {"query": "x", "limit": 40}, session_id="s", task_id="t")
    check("middleware: search results limited to 5", dict(getattr(got, "payload", got)), {"query": "x", "limit": 5})
    first, second, other = (call("weather_now", {"city": c}) for c in ("Leeds", "Leeds", "LEEDS"))
    check("middleware: the same question is answered from the cache", [first["calls"], second["calls"], other["calls"]], [1, 1, 2])
with session({"starter": "Set-up, clean-up and background work"}) as (home, manager):
    time.sleep(1)
    check("set-up: the background work is running", (home / "plugin-data/starter/log.txt").read_text(encoding="utf-8"), "still running\n")
with session({"notebook": "Memory"}, config="memory:\n  provider: notebook\n") as (home, manager):
    from plugins.memory import load_memory_provider
    memory = load_memory_provider("notebook")
    memory.initialize("s")
    memory.sync_turn("I like tea", "Noted", session_id="s")
    check("memory: what was said comes back", memory.prefetch("drinks", session_id="s"), "I like tea")
asked = []


class Model(BaseHTTPRequestHandler):
    def do_POST(self):
        asked.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        reply = {"message": {"role": "assistant", "content": "  Milk and bread \n"}, "index": 0, "finish_reason": "stop"}
        body = json.dumps({"id": "1", "object": "chat.completion", "created": 1, "model": "m", "choices": [reply], "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        pass


server = HTTPServer(("127.0.0.1", 0), Model)
threading.Thread(target=server.serve_forever, daemon=True).start()
model = f"model:\n  provider: custom\n  default: m\n  base_url: http://127.0.0.1:{server.server_port}/v1\n  api_key: k\n"
with session({"titles": "Asking the user's model"}, config=model) as (home, manager):
    check("model: the user's model writes the title", call("notes_title", {"text": "Buy milk and bread"}), "Milk and bread")
    check("model: it was asked about the note", json.dumps(asked), lambda g: "Buy milk and bread" in g)
server.shutdown()

# services.http refuses local addresses, so this one gets a stand-in for the web.
sent, example = [], {}


class Web:
    def request(self, method, url, **options):
        sent.append([method, url, options.get("headers")])
        return types.SimpleNamespace(status=200, json=lambda: [{"title": "Dune", "url": "https://library.example.com/1"}])


from hermes_sdk.testing import FakeServices  # noqa: E402

exec(compile(code["Speech, search, images and other providers"], "example", "exec"), example)
found = example["library"](FakeServices(secrets={"LIBRARY_KEY": "k"}, http=Web()).to_services()).search("desert planet")
check("search: the words and the key are sent", sent, [["GET", "https://library.example.com/search?q=desert%20planet", {"Authorization": "Bearer k"}]])
exec(compile(code["Offline tests"], "example", "exec"), {"__name__": "__main__"})  # its own assertions
migrate = (pathlib.Path(sys.argv[1]).parent / "migrate.md").read_text(encoding="utf-8")
section = {title: migrate.split(f"### {title}\n")[1].split("\n### ")[0] for title in ("Tools", "Tests")}
exec(compile(re.findall(r"```python\n# after\n(.*?)```", section["Tools"], re.S)[0] + re.findall(r"```python\n(.*?)```", section["Tests"], re.S)[0], "example", "exec"), {"__name__": "example"})
check("offline tests: the examples in both guides pass", True, True)
check("search: the answer has the shape Hermes wants", found, {"success": True, "data": {"web": [{"title": "Dune", "url": "https://library.example.com/1", "description": ""}]}})
print(f"[{MODE}] {ran} checks, {bad} wrong")
sys.exit(bool(bad) or not ran)
