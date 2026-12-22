"""Generated tools and the comparison, without Hermes: both work on plain data."""

import ast

import compare
import port_tools
import pytest


def tool(parameters, **changes):
    return {"toolset": "trips", "parameters": parameters, "description": "Do it.", "summary": "", "emoji": "", "requires_env": [], "checked": False, "is_async": False, **changes}


def write(**tools):
    source, notes, count = port_tools.write({"name": "trips", "version": "1", "parts": {"tool": tools}})
    ast.parse(source)
    return source, notes, count


def obj(required=(), **properties):
    return {"type": "object", "properties": properties, "required": list(required)}


def test_types_limits_and_defaults():
    source, notes, _ = write(go=tool(obj(["name"], name={"type": "string", "description": "Who", "maxLength": 9}, count={"type": "integer", "minimum": 1, "default": 3}, size={"type": "string", "enum": ["s", "l"]})))
    assert "name: Annotated[str, Field(description='Who', max_length=9)]," in source
    assert "count: Annotated[int | None, Field(ge=1)] = 3," in source and "size: Literal['s', 'l'] | None = None," in source
    assert not notes


def test_names_python_cannot_use_keep_their_name_for_the_model():
    source, _, _ = write(go=tool(obj(["from"], **{"from": {"type": "string"}, "user-id": {"type": "string"}, "ctx": {"type": "string"}})))
    assert "from_: Annotated[str, Field(alias='from')]" in source and "**{'user-id': user_id}" in source and "ctx_: " in source


def test_two_object_shapes_for_one_argument_stay_apart():
    shapes = [obj(["a"], a={"type": "string"}), obj(["b"], b={"type": "integer"})]
    source, _, _ = write(go=tool(obj(["item"], item={"anyOf": shapes})))
    assert "GoItem = TypedDict" in source and "GoItem2 = TypedDict" in source and "item: GoItem | GoItem2" in source


def test_what_has_no_typed_form_is_reported():
    _, notes, count = write(**{"go": tool({**obj(a={"$ref": "#/x"}), "anyOf": [{"required": ["a"]}]}, is_async=True), "bad-name": tool(obj())})
    assert count == 1 and [any(word in note for note in notes) for word in ("$ref", "across several arguments", "async", "not a legal Python function name")] == [True] * 4


def test_a_generated_schema_equals_the_old_one():
    """pydantic spells an optional argument differently. That is not a change."""
    old = obj(["a"], a={"type": "string"}, b={"type": "integer", "minimum": 1}, c={"type": "object", "properties": {"x": {"type": "string"}}})
    new = {"type": "object", "required": ["a"], "additionalProperties": False, "$defs": {"C": {"type": "object", "properties": {"x": {"type": "string", "title": "X"}}}},
           "properties": {"a": {"type": "string"}, "b": {"anyOf": [{"type": "integer", "minimum": 1}, {"type": "null"}], "default": None}, "c": {"anyOf": [{"$ref": "#/$defs/C"}, {"type": "null"}], "default": None}}}
    assert list(compare.changes("t", {"parameters": old}, {"parameters": new})) == []


@pytest.mark.parametrize(("new", "text"), [
    (obj(["a", "b"], a={"type": "string"}, b={"type": "integer", "minimum": 1}), "b is now required"),
    (obj(["a"], a={"type": "string"}), "b is gone"),
    (obj(["a"], a={"type": "string"}, b={"type": "string", "minimum": 1}), "b, type"),
    (obj(["a"], a={"type": "string"}, b={"type": "integer", "minimum": 5}), "b, minimum: 1 -> 5"),
])
def test_real_changes_are_found(new, text):
    old = obj(["a"], a={"type": "string"}, b={"type": "integer", "minimum": 1})
    assert [row for row in compare.changes("t", {"parameters": old}, {"parameters": new}) if row[0] == "CHANGED" and text in row[1]]


def test_a_renamed_plugin_and_lost_parts():
    old = {"name": "trips", "parts": {"slash command": {"trips": None}, "tool": {"go": tool(obj())}}}
    new = {"name": "Trips", "parts": {"tool": {"go": tool(obj(), toolset="x"), "more": tool(obj())}}}
    rows = list(compare.differences(old, new))
    assert [row[0] for row in rows] == ["CHANGED", "MISSING", "NEW", "CHANGED"] and "Saved data" in rows[0][1]


def test_values_sent_as_text_are_still_repaired():
    """Hermes repairs decimals and yes/no values for old tools. SDK tools need strict=False for that."""
    numbers = {"price": {"type": "number", "minimum": 0}, "rate": {"type": ["number", "null"]}, "paid": {"type": "boolean"}, "count": {"type": "integer"}, "size": {"type": "number", "enum": [1, 2]}}
    source, _, _ = write(go=tool(obj(["price"], **numbers)))
    assert "price: Annotated[float, Field(ge=0, strict=False)]," in source and "paid: Annotated[bool | None, Field(strict=False)] = None," in source
    assert "rate: Annotated[float | None, Field(strict=False)] = None," in source and "count: int | None = None," in source
    assert source.count("strict=False") == 3


def test_only_what_is_used_is_imported():
    plain, _, _ = write(go=tool(obj(["name"], name={"type": "string"})))
    assert "from typing import Any\n" in plain and "import Field" not in plain
    full, _, _ = write(go=tool(obj(["name"], name={"type": "string", "description": "d", "enum": ["a"]})))
    assert "from typing import Annotated, Any, Literal\n" in full and "from pydantic import Field\n" in full
