"""cdexp stable-20261211b (14dd905b): the evidence seal's reserved names, and kind crypto-inventory."""

import pytest

import clouddiskexplorer_mcp.server as srv
from clouddiskexplorer_mcp import export
from conftest import CDEXP_SRC


@pytest.mark.parametrize("name", ["cdexp-manifest.csv.seal.json", "CDEXP-Manifest.CSV.Seal.JSON",
                                  "cdexp-manifest.csv.seal-20261211T120000Z.json"])
def test_a_range_file_may_not_take_a_seals_name(name):
    with pytest.raises(export.ExportError, match="manifest's seal"):
        export.file_name(name)


@pytest.mark.parametrize("name", ["cdexp-manifest.csv.seal.json.bin", "seal.json", "cdexp-manifest.csv.sealed.json"])
def test_other_names_near_a_seals_pass(name):
    assert export.file_name(name) == name


def test_the_seal_pattern_is_cdexps_own():
    source = (CDEXP_SRC / "cdexp" / "files.py").read_text(encoding="utf-8")
    if "SEAL_NAME = re.compile(" not in source:
        pytest.skip("this cdexp has no seal (before 14dd905b's line)")
    assert f"SEAL_NAME = re.compile(r\"{export.SEAL_NAME.pattern}\", re.IGNORECASE)" in source


def test_crypto_inventory_is_a_kind_with_no_options_required_by_its_feature():
    assert srv.ANALYSIS_OPTIONS["crypto-inventory"] == frozenset()
    assert srv.NEWER_KINDS["crypto-inventory"] == "14dd905b"
    assert srv.RESULT_FORMATS["crypto-inventory"] == ["csv", "json"]
    help_ = srv.ANALYSIS_HELP["crypto-inventory"]
    for word in ("quantum-vulnerable", "post-quantum", "type only", "untrusted"):
        assert word in help_, word


async def test_crypto_inventory_is_refused_without_its_feature(call, monkeypatch):
    async def features():
        return ["webapps"]
    monkeypatch.setattr(srv, "_features", features)
    with pytest.raises(Exception, match="crypto-inventory"):
        await call("cdexp_run_analysis", disk="d", volume="0", kind="crypto-inventory")


def test_recycle_bins_help_names_other_names():
    help_ = srv.ANALYSIS_HELP["recycle-bin"]
    assert "other_names" in help_ and "last_seen" in help_ and "not wholly recycled" in help_
    source = (CDEXP_SRC / "cdexp" / "ops.py").read_text(encoding="utf-8")
    if "other_names" not in source:
        pytest.skip("this cdexp has no other_names (before cdexp's recycle-bin change)")
    assert '"other_names"' in source
