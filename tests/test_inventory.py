"""inventory.py reads old plugins without running them."""

import json

import inventory
import pytest


def plugin(tmp_path, code, manifest="", **files):
    (tmp_path / "plugin.yaml").write_text("name: trips\nversion: 1.0.0\ndescription: d\n" + manifest, encoding="utf-8")
    for name, text in {"__init__": code, **files}.items():
        (tmp_path / f"{name}.py").write_text(text, encoding="utf-8")
    return tmp_path


def read(folder):
    reader = inventory.inspect(folder)
    return reader, inventory.verdict(reader)[0], {row["name"]: row for row in reader.rows.values()}


def test_a_plugin_with_a_route_for_everything_can_move(tmp_path):
    _, word, rows = read(plugin(tmp_path, """
from agent.secret_scope import get_secret
def register(api):
    api.register_tool("trips_add", "trips", {}, print)
    api.register_hook("pre_llm_call", print)
    api.get_config("tone")
"""))
    assert word == "MOVE"
    assert rows["register_tool"]["to"] == "@plugin.tool" and rows["pre_llm_call"]["to"] == "turn.before_start"
    assert rows["agent.secret_scope.get_secret"]["status"] == rows["get_config"]["status"] == "same"


def test_a_missing_route_means_stay(tmp_path):
    _, word, rows = read(plugin(tmp_path, "def register(ctx):\n    ctx.subscribe('x', print)\n    ctx._manager.secret()\n"))
    assert word == "STAY" and rows["subscribe"]["status"] == rows["_manager"]["status"] == "none"


def test_an_unknown_hermes_import_is_reported_not_guessed(tmp_path):
    _, word, rows = read(plugin(tmp_path, "from gateway.brand_new import thing\ndef register(ctx): pass\n"))
    assert word == "STAY" and rows["gateway.brand_new.thing"]["status"] == "unknown"


def test_hooks_registered_in_a_loop_are_found(tmp_path):
    _, _, rows = read(plugin(tmp_path, "HOOKS = {'on_session_end': print, 'post_tool_call': print}\ndef register(ctx):\n    for name, fn in HOOKS.items():\n        ctx.register_hook(name, fn)\n"))
    assert rows["on_session_end"]["to"] == "turn.end" and rows["post_tool_call"]["to"] == "tool.finished"


def test_both_styles_are_mixed_and_the_sdk_alone_is_done(tmp_path):
    sdk = "from hermes_sdk import Plugin\nplugin = Plugin()\n"
    assert read(plugin(tmp_path, sdk))[1] == "DONE"
    assert read(plugin(tmp_path, sdk + "def register(ctx): pass\n"))[1] == "MIXED"
    assert read(plugin(tmp_path, "from .parts import plugin\n", parts=sdk))[1] == "DONE"


def test_a_file_named_like_a_hermes_package(tmp_path):
    _, _, rows = read(plugin(tmp_path, "import utils\ndef register(ctx): utils.go()\n", utils="def go(): pass\n"))
    assert "import it relatively" in rows["utils"]["note"]


@pytest.mark.parametrize(("folder", "kept"), [("trips", True), ("old-trips", False)])
def test_saved_data_that_would_be_lost(tmp_path, folder, kept):
    reader, _, _ = read(plugin(tmp_path, f"from plugins.plugin_storage import plugin_data_dir\ndef register(ctx): plugin_data_dir({folder!r})\n"))
    assert [row[0] for row in reader.saved_data()] == [kept]


def test_exit_codes_and_json(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("sys.argv", ["inventory.py", str(plugin(tmp_path, "def register(ctx): ctx.subscribe('x', print)\n")), "--json"])
    assert inventory.main() == 1 and json.loads(capsys.readouterr().out)["verdict"] == "STAY"
    (tmp_path / "__init__.py").unlink()
    assert inventory.main() == 2
