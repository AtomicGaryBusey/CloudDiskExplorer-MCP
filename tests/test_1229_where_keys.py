"""Round r1229: a where key with a space at its end was refused as if it were the column itself."""

import pytest

import clouddiskexplorer_mcp.server as srv


@pytest.mark.parametrize("key", ["reasons ", " reasons", "reasons\t", " "])
@pytest.mark.parametrize("test", [None, "x", {"any": ["a"]}])
def test_a_key_with_an_outer_space_is_shown_quoted(key, test):
    with pytest.raises(srv.ToolError) as refused:
        srv._where_tests({"reasons": "a", key: test})
    assert f"the column name {srv.json.dumps(key)} begins or ends with a space" in str(refused.value)


def test_a_null_test_names_the_one_for_rows_with_no_value():
    with pytest.raises(srv.ToolError) as refused:
        srv._where_tests({"reasons": None})
    assert 'for the rows with no value there: {"exists": false} (given null)' in str(refused.value)
    with pytest.raises(srv.ToolError) as refused:
        srv._where_tests({"reasons": ["a"]})
    assert "with no value there" not in str(refused.value)
    assert srv._where_tests({"reasons": {"exists": False}})["reasons"].exists is False


def test_a_space_inside_a_key_is_left_to_the_column_check():
    assert "a b" in srv._where_tests({"a b": "x"})
