"""The scaffold. tests/real_checks.py proves that Hermes accepts what it writes."""

import ast
from pathlib import Path

import new_plugin
import pytest
from conftest import SKILL

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "packing-list"


def run(monkeypatch, tmp_path, *arguments):
    monkeypatch.setattr("sys.argv", ["new_plugin.py", *arguments, "--dir", str(tmp_path)])
    return new_plugin.main()


def test_it_writes_a_complete_plugin(monkeypatch, tmp_path):
    assert run(monkeypatch, tmp_path, "packing-list", "--description", "Keep a list.", "--requires-hermes", "1.2") == 0
    folder = tmp_path / "packing-list"
    assert {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()} == {"plugin.yaml", "__init__.py", "README.md", ".gitignore", "tests/test_plugin.py"}
    for path in folder.rglob("*.py"):
        ast.parse(path.read_text(encoding="utf-8"))
    manifest = (folder / "plugin.yaml").read_text(encoding="utf-8")
    assert "- packing_list_add\n" in manifest and 'requires_hermes: ">=1.2"' in manifest


@pytest.mark.parametrize("arguments", [
    ("Packing", "--description", "x"), ("memory", "--description", "x"), ("-x", "--description", "x"), ("a" * 65, "--description", "x"),
    ("ok", "--description", 'Says "hi"'), ("ok", "--description", "key: value"), ("ok", "--description", " "), ("ok", "--description", "x", "--requires-hermes", ">=1"),
])
def test_input_that_would_break_the_manifest_is_refused(monkeypatch, tmp_path, arguments):
    with pytest.raises(SystemExit):
        run(monkeypatch, tmp_path, *arguments)
    assert not list(tmp_path.iterdir())


def test_a_plugin_is_never_created_inside_the_skill(monkeypatch, capsys):
    """Updating the skill would delete it. The scripts run from the skill's folder, so this is the easy mistake."""
    monkeypatch.chdir(SKILL)
    monkeypatch.setattr("sys.argv", ["new_plugin.py", "trips", "--description", "x"])
    with pytest.raises(SystemExit):
        new_plugin.main()
    assert "--dir" in capsys.readouterr().err and not (SKILL / "trips").exists()


def test_existing_work_is_never_overwritten(monkeypatch, tmp_path):
    (tmp_path / "trips").mkdir()
    (tmp_path / "trips/notes.txt").write_text("mine")
    with pytest.raises(SystemExit):
        run(monkeypatch, tmp_path, "trips", "--description", "x")
    assert [p.name for p in (tmp_path / "trips").iterdir()] == ["notes.txt"]


def test_the_example_in_the_repository_is_what_the_script_writes(monkeypatch, tmp_path):
    run(monkeypatch, tmp_path, "packing-list", "--description", "Keep a packing list for each trip.")
    ours, theirs = ({p.relative_to(folder).as_posix(): p.read_text(encoding="utf-8") for p in folder.rglob("*") if p.is_file() and "cache" not in p.relative_to(folder).as_posix()}
                    for folder in (tmp_path / "packing-list", EXAMPLE))
    assert ours == theirs
