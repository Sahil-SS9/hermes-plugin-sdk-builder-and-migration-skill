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


@pytest.fixture
def repo(tmp_path):
    """A repository with a plugin in a subfolder, and files elsewhere in it."""
    root = tmp_path / "repo"
    for name, text in {"plugin/.gitignore": "secret.txt\n", "plugin/secret.txt": "x", "plugin/plugin.yaml": "name: x\n", "plugin/new.py": "x", "shared.py": "x", "holiday.jpg": "x"}.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")
    git(root, "init", "-q")
    git(root, "add", "plugin/plugin.yaml", "plugin/.gitignore", "shared.py")
    return root


def git(root, *words):
    subprocess.run(["git", "-C", str(root), *words], check=True, capture_output=True)


def files(folder):
    return sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file())


def test_it_checks_what_git_would_ship(repo, tmp_path):
    """New files count in the plugin's own folder only: the repository around it can be somebody's home folder."""
    copy = preflight.export(repo / "plugin", tmp_path / "copy")
    assert files(tmp_path / "copy") == ["plugin/.gitignore", "plugin/new.py", "plugin/plugin.yaml", "shared.py"]
    assert copy == tmp_path / "copy/plugin"
    assert preflight.uncommitted(repo / "plugin") == "there are uncommitted changes"


@pytest.mark.skipif(sys.platform == "win32", reason="links need extra rights on Windows")
def test_a_folder_with_two_spellings(repo, tmp_path):
    """Temporary folders have two on Mac (/var, /private/var) and Windows (RUNNER~1, runneradmin). Git answers with the other one."""
    (tmp_path / "other").symlink_to(repo)
    assert preflight.export(tmp_path / "other/plugin", tmp_path / "copy") == tmp_path / "copy/plugin"
    assert files(tmp_path / "copy") == ["plugin/.gitignore", "plugin/new.py", "plugin/plugin.yaml", "shared.py"]


def test_a_plugin_in_a_folder_that_a_repository_ignores(repo, tmp_path):
    """Such as ~/.hermes/plugins/x, when ~/.hermes is a repository for settings."""
    (repo / ".gitignore").write_text("plugin/\n", encoding="utf-8")
    git(repo, "rm", "-rq", "--cached", "plugin")
    copy = preflight.export(repo / "plugin", tmp_path / "copy")
    assert files(copy) == [".gitignore", "new.py", "plugin.yaml", "secret.txt"]
    assert preflight.uncommitted(repo / "plugin") == "git does not track this folder"


def test_a_manifest_that_git_ignores_is_said_plainly(repo, tmp_path):
    (repo / "plugin/.gitignore").write_text("*.yaml\n", encoding="utf-8")
    git(repo, "rm", "-q", "--cached", "plugin/plugin.yaml")
    with pytest.raises(preflight.Blocked, match=r"git ignores plugin\.yaml"):
        preflight.export(repo / "plugin", tmp_path / "copy")


def test_a_plugin_without_git(tmp_path):
    (tmp_path / "plugin/__pycache__").mkdir(parents=True)
    (tmp_path / "plugin/plugin.yaml").write_text("name: x\n", encoding="utf-8")
    (tmp_path / "plugin/__pycache__/x.pyc").write_text("x", encoding="utf-8")
    assert files(preflight.export(tmp_path / "plugin", tmp_path / "copy")) == ["plugin.yaml"]
    assert preflight.uncommitted(tmp_path / "plugin") == "git does not track this folder"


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
    for against, fresh, fetches in ((None, False, True), (None, False, False), (None, True, True), ("v1.2", False, True)):
        calls.clear()
        hermes.update(against, fresh)
        assert ("fetch" in calls) is fetches, (against, fresh)
    assert not hasattr(preflight, "SDK_PREVIEW")  # the SDK is on main; there is no pull request to fall back to


@pytest.mark.parametrize("annotated", [(), ("-a", "-m", "release")])
def test_an_update_brings_release_tags_made_after_the_download(tmp_path, annotated):
    """Hermes reads its version from release tags: without the new ones it refuses plugins that require them."""
    origin, copy = tmp_path / "origin", tmp_path / "cache" / "hermes-agent"

    def git(*words, cwd=origin):
        subprocess.run(["git", "-c", "user.email=test@example.invalid", "-c", "user.name=test", "-c", "commit.gpgsign=false",
                        "-c", "tag.gpgsign=false", *words], cwd=cwd, check=True, capture_output=True)

    origin.mkdir()
    git("init", "--quiet", "--initial-branch=main")
    git("commit", "--quiet", "--allow-empty", "--message=one")
    git("clone", "--quiet", "--no-checkout", origin.as_uri(), str(copy), cwd=tmp_path)
    git("tag", *annotated, "v9.9.9")
    hermes = object.__new__(preflight.Hermes)
    hermes.cache, hermes.src = tmp_path / "cache", copy
    hermes.update(None, True)
    assert preflight.git("tag", "--merged", "HEAD", cwd=copy) == "v9.9.9"


def test_programs_are_found_in_the_path_they_run_with(tmp_path):
    assert preflight.run(["git", "--version"], env={"PATH": str(Path(shutil.which("git")).parent)}).returncode == 0
    with pytest.raises(preflight.Blocked):
        preflight.run(["no-such-program-here"], env={"PATH": str(tmp_path)})
