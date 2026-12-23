"""The analysis help against cdexp's source: names it gave that cdexp does not have, or gave wrongly."""

import pytest

from clouddiskexplorer_mcp import server as srv


@pytest.mark.parametrize("kind", ["fat-orphans", "udf-history"])
def test_the_recovery_kinds_say_their_hash_option(kind):
    assert "hash" in srv.ANALYSIS_OPTIONS[kind]
    assert "hash: bool (default true; false skips sha256)" in srv.ANALYSIS_HELP[kind]
    assert "No options" not in srv.ANALYSIS_HELP[kind]
