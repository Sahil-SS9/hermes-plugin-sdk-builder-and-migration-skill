"""The parts of preflight.py that need no Hermes. tests/real_checks.py covers the rest."""

import shutil
import subprocess
import sys
import time
from pathlib import Path

import preflight
import pytest
from conftest import SKILL

SDK = "from hermes_sdk import Plugin\nplugin = Plugin()\n"


@pytest.mark.parametrize(("statuses", "word", "code"), [
    (["PASS", "REVIEW"], "READY", 0), (["PASS", "NOT RUN"], "NOT CHECKED", 3), (["NOT RUN", "FAIL"], "NOT READY", 1), (["PASS"], "READY", 0)])
def test_only_a_complete_run_can_be_ready(statuses, word, code):
    results = preflight.Results()
    for status in statuses:
        results.add(status, "x")
    assert results.verdict() == (word, code)


def test_a_run_without_any_result_is_not_ready():
    assert preflight.Results().verdict() == ("NOT CHECKED", 3)


@pytest.mark.parametrize(("files", "expected"), [
    ({"__init__.py": SDK}, True), ({"__init__.py": "from .parts import plugin\n", "parts.py": SDK}, True), ({"__init__.py": "def register(ctx): pass\n"}, False),
    ({"__init__.py": SDK + "def register(ctx): pass\n"}, False), ({"__init__.py": "def broken(:\n"}, False), ({}, False)])
def test_which_plugins_count_as_sdk_plugins(tmp_path, files, expected):
    for name, text in files.items():
        (tmp_path / name).write_text(text, encoding="utf-8")
    assert preflight.uses_sdk(tmp_path) is expected


def test_it_checks_what_git_would_ship(tmp_path):
    plugin = tmp_path / "repo/plugin"
    plugin.mkdir(parents=True)

    def git(*words):
        subprocess.run(["git", "-C", str(tmp_path / "repo"), *words], check=True, capture_output=True)

    git("init", "-q")
    for name, text in {".gitignore": "secret.txt\n", "secret.txt": "x", "kept.py": "x", "new.py": "x"}.items():
        (plugin / name).write_text(text, encoding="utf-8")
    git("add", "plugin/kept.py", "plugin/.gitignore")
    copy = preflight.export(plugin, tmp_path / "copy")
    assert sorted(p.name for p in copy.iterdir()) == [".gitignore", "kept.py", "new.py"]
    assert preflight.uncommitted(plugin) == "there are uncommitted changes"


def test_a_missing_program_is_reported_as_not_run():
    results = preflight.Results()
    results.attempt("x", lambda: preflight.run(["no-such-program-here"]))
    assert results.rows[0]["status"] == "NOT RUN" and "not installed" in results.rows[0]["detail"]


def test_a_second_run_waits_for_the_first(tmp_path):
    first = preflight.wait_for_turn(tmp_path)
    code = f"import sys; sys.path.insert(0, {str(SKILL / 'scripts')!r}); import pathlib, preflight; preflight.wait_for_turn(pathlib.Path({str(tmp_path)!r})); print('mine')"
    second = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    time.sleep(2)
    assert second.poll() is None
    first.close()
    out, said = second.communicate(timeout=20)
    assert out.strip() == "mine" and "Waiting" in said


def test_one_hermes_version_is_kept_while_somebody_works(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(preflight, "git", lambda *words, **_: calls.append(words[0]) or "")
    (tmp_path / "hermes-agent/.git").mkdir(parents=True)
    hermes = object.__new__(preflight.Hermes)
    hermes.cache, hermes.src = tmp_path, tmp_path / "hermes-agent"
    for against, sdk, fresh, fetches in ((None, True, False, True), (None, True, False, False), (None, True, True, True), (None, False, False, True), ("v1.2", False, False, True)):
        calls.clear()
        hermes.update(against, sdk, fresh)
        assert ("fetch" in calls) is fetches, (against, sdk, fresh)


def test_programs_are_found_in_the_path_they_run_with(tmp_path):
    assert preflight.run(["git", "--version"], env={"PATH": str(Path(shutil.which("git")).parent)}).returncode == 0
    with pytest.raises(preflight.Blocked):
        preflight.run(["no-such-program-here"], env={"PATH": str(tmp_path)})
