"""The user guide (docs/guide, the source of the documentation site): every tool and setting is in it, and its links and form hold."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

import clouddiskexplorer_mcp.server as srv

ROOT = Path(__file__).parent.parent
GUIDE = ROOT / "docs" / "guide"
PAGES = sorted(GUIDE.glob("*.md"))


def _text(name):
    return (GUIDE / name).read_text(encoding="utf-8")


async def test_every_tool_is_in_the_guide_and_in_the_readme():
    tools = {t.name for t in await srv.mcp.list_tools()}
    assert len(tools) > 40
    named = set(re.findall(r"`(cdexp_[a-z_]+)`", _text("tools.md")))
    assert named == tools
    table = "\n".join(line for line in (ROOT / "README.md").read_text(encoding="utf-8").splitlines() if line.startswith("| `cdexp_"))
    assert tools <= set(re.findall(r"`(cdexp_[a-z_]+)`", table))


def test_every_setting_is_in_the_guide():
    source = "".join(p.read_text(encoding="utf-8") for p in (ROOT / "src").rglob("*.py"))
    settings = set(re.findall(r'"(CDEXP_MCP_[A-Z_]+)"', source))
    assert len(settings) > 5
    assert set(re.findall(r"^\| `(CDEXP_MCP_[A-Z_]+)`", _text("settings.md"), re.M)) == settings


@pytest.mark.parametrize("page", PAGES, ids=lambda p: p.name)
def test_a_page_has_one_title_and_its_links_lead_somewhere(page):
    text = page.read_text(encoding="utf-8")
    prose = re.sub(r"```.*?```", "", text, flags=re.S)
    assert text.startswith("# ") and len(re.findall(r"^# ", prose, re.M)) == 1
    for link in re.findall(r"\]\(([^)#]+)[^)]*\)", prose):
        assert link.startswith("https://") or (page.parent / link).resolve().is_file(), link
    assert page.name == "README.md" or f"]({page.name})" in _text("README.md")


def test_the_logs_records_are_in_the_guide():
    source = (ROOT / "src" / "clouddiskexplorer_mcp" / "server.py").read_text(encoding="utf-8")
    kinds = {k for k in re.findall(r'"record": "([a-z_]+)"', source) if k.split("_")[0] not in ("carve",)} | {"export_request", "carve_request", "carve"}
    assert len(kinds) > 6
    table = "\n".join(line for line in _text("export.md").splitlines() if line.startswith("| `"))
    assert kinds <= set(re.findall(r"`([a-z_]+)`", table))


def test_the_keys_fingerprint_is_the_release_keys():
    import base64
    import hashlib
    key = (ROOT / "release" / "release-key.pub").read_text().split()[1]
    print_ = base64.b64encode(hashlib.sha256(base64.b64decode(key)).digest()).decode().rstrip("=")
    assert f"`SHA256:{print_}`" in _text("setup.md")
