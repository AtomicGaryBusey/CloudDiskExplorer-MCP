"""Offsets as JSON numbers (owner decision, 2026-12-02): a whole number from 0 to 2^53 is read as its decimal text;
anything above, negative, fractional or boolean is refused, never used. Text works as before."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from clouddiskexplorer_mcp import server as srv

TOOLS = {t.name: t for t in srv.mcp._tool_manager.list_tools()}
# Every tool argument typed Offset (directly, through RangeOffset, or in a TypeItem)
TEXT_ONLY_BEFORE = [("cdexp_read_bytes", {"disk": "d", "length": 1}, "offset"),
                    ("cdexp_hash_range", {"disk": "d", "length": 1}, "offset"),
                    ("cdexp_export_range", {"disk": "d", "length": 1, "purpose": "a test"}, "offset")]


def _validated(tool: str, args: dict):
    out = TOOLS[tool].fn_metadata.validate_arguments(args)
    return out if isinstance(out, dict) else dict(out)


@pytest.mark.parametrize("tool,base,key", TEXT_ONLY_BEFORE)
@pytest.mark.parametrize("given,read", [(0, "0"), (512, "512"), (srv.JSON_EXACT_MAX, str(srv.JSON_EXACT_MAX)),
                                        ("32256", "32256"), ("0x1be", "0x1be")])
def test_a_whole_number_is_read_as_its_text(tool, base, key, given, read):
    assert _validated(tool, {**base, key: given})[key] == read


@pytest.mark.parametrize("tool,base,key", TEXT_ONLY_BEFORE)
@pytest.mark.parametrize("given", [srv.JSON_EXACT_MAX + 1, 1 << 64, -1, 1.5, 512.0])
def test_other_numbers_are_refused_in_words(tool, base, key, given):
    with pytest.raises(ValidationError, match="2\\^53 .* give it as text"):
        _validated(tool, {**base, key: given})


@pytest.mark.parametrize("given", [True, False])
def test_a_boolean_is_no_offset(given):
    with pytest.raises(ValidationError):
        _validated("cdexp_hash_range", {"disk": "d", "length": 1, "offset": given})


def test_file_types_raw_item_takes_a_number():
    item = srv.TypeItem.model_validate({"offset": 4096, "name": "x.doc"})
    assert item.offset == "4096"
    with pytest.raises(ValidationError, match="give it as text"):
        srv.TypeItem.model_validate({"offset": srv.JSON_EXACT_MAX + 1})


@pytest.mark.parametrize("tool,key", [("cdexp_search_bytes", "start"), ("cdexp_owner", "offsets")])
def test_the_number_arms_that_were_there_stop_at_2_53(tool, key):
    base = {"cdexp_search_bytes": {"disk": "d", "pattern": "x"}, "cdexp_owner": {"disk": "d", "volume": "0"}}[tool]
    wrap = (lambda v: [v]) if key == "offsets" else (lambda v: v)
    _validated(tool, {**base, key: wrap(srv.JSON_EXACT_MAX)})
    with pytest.raises(ValidationError):
        _validated(tool, {**base, key: wrap(srv.JSON_EXACT_MAX + 1)})


def test_the_schema_names_both_forms():
    schema = TOOLS["cdexp_hash_range"].parameters["properties"]["offset"]
    forms = schema["anyOf"][0]["anyOf"]
    assert {"type": "integer", "minimum": 0, "maximum": srv.JSON_EXACT_MAX} in forms
    assert {"type": "string", "pattern": srv.OFFSET_PATTERN} in forms
