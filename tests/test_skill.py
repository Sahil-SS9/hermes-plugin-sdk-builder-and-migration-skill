"""The skill as a package: it installs completely, and its files agree with each other."""

import json
import re
import subprocess
import sys

import pytest
from conftest import SKILL

import preflight

PAGE = (SKILL / "SKILL.md").read_text(encoding="utf-8")
FILES = sorted(p.relative_to(SKILL).as_posix() for p in SKILL.rglob("*") if p.is_file() and "__pycache__" not in p.parts)
REFERENCES = {name: (SKILL / name).read_text(encoding="utf-8") for name in FILES if name.startswith("references/")}
MAP = json.loads((SKILL / "assets/legacy-map.json").read_text(encoding="utf-8"))
SDK_ROUTES = {"same", "check", "rewrite", "none", "drop"}


def slugs(text):
    return {re.sub(r"[^a-z0-9 -]", "", title.lower()).replace(" ", "-") for title in re.findall(r"^#+ (.+)$", text, re.M)}


def test_front_matter():
    front = re.match(r"---\n(.*?)\n---\n", PAGE, re.S)[1]
    fields = dict(re.findall(r"^(\w+): (.+)$", front, re.M))
    assert {"name", "description", "version", "author", "license", "platforms"} <= fields.keys()
    assert fields["name"] == SKILL.name
    assert len(fields["description"]) <= 60 and fields["description"].endswith(".")


def test_hermes_installs_every_file():
    """`hermes skills install` copies SKILL.md and only the files it names, by this pattern."""
    named = re.findall(r"(?:\]\(|`|(?:^|[\s\"']))((?:references|templates|scripts|assets|examples)/[^\s)`\"'<>]+)", PAGE, re.M)
    assert sorted(set(FILES) - {name.rstrip(".,;:") for name in named}) == ["SKILL.md"]


@pytest.mark.parametrize("name", ["SKILL.md", *REFERENCES])
def test_links_and_file_names_lead_somewhere(name):
    text = PAGE if name == "SKILL.md" else REFERENCES[name]
    for target in re.findall(r"\]\(#([^)]+)\)", text):
        assert target in slugs(text), target
    for path in re.findall(r"`((?:references|scripts|assets)/[\w./-]+)`", text):
        assert path in FILES, path
    for path in re.findall(r"`([a-z_]+\.(?:md|py))`", text):
        assert path in ("__init__.py", "plugin_api.py", "utils.py", "tools.py") or any(f.endswith("/" + path) for f in FILES), path


def test_every_problem_leads_to_a_section():
    source = (SKILL / "scripts/preflight.py").read_text(encoding="utf-8")
    sections = slugs(REFERENCES["references/gates.md"])
    named = set(preflight.FIXES.values()) | set(re.findall(r"results\.add\(.*\"([a-z]+(?:-[a-z]+)*)\"\)$", source, re.M))
    assert len(named) > 12 and named <= sections, named - sections


def test_the_map_and_the_event_list_agree():
    events = dict(re.findall(r"^\| `([a-z_.]+)` with .*\| `([a-z_]+)` \|$", REFERENCES["references/hooks.md"], re.M))
    assert len(events) > 45
    routes = {old: route for old, (_, route, _) in MAP["hooks"].items() if route}
    assert set(routes.values()) <= events.keys()
    assert set(events.values()) == routes.keys()


def test_the_map_is_complete():
    for table in ("ctx", "hooks", "middleware", "imports"):
        for name, (status, route, note) in MAP[table].items():
            assert status in SDK_ROUTES, name
            assert route or status in ("none", "drop"), name
            assert note or status not in ("none", "rewrite"), name


@pytest.mark.parametrize("script", [name for name in FILES if name.endswith(".py")])
def test_help(script):
    done = subprocess.run([sys.executable, str(SKILL / script), "--help"], capture_output=True, text=True, check=False)
    assert done.returncode == 0 and "usage:" in done.stdout


def test_no_private_paths():
    for name in FILES:
        assert not re.search(r"/home/\w+/|/Users/\w+/|C:\\\\Users", (SKILL / name).read_text(encoding="utf-8")), name
