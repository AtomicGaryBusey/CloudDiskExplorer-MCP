"""Step 0 of the cross-account swap test, through the server (the Codex lead's decision of 2026-12-05;
docs/swap-test.md).

    SWAP_RUN=1 uv run pytest -p no:cacheprovider -s tests/manual/swap_step0.py

Run on each machine, at the commit its owner run will use, before the owner is asked for anything. Not collected by
the suite (no test_ prefix), and skipped unless SWAP_RUN is set. For each export tool (cdexp_export and
cdexp_export_range), two cases, each a real tool call through the server with CDEXP_MCP_EXPORT_ROOT set, as the owner's
run makes them:
- a writable root (POSIX: mode 0777; Windows: an allow entry for Everyone with Modify, inherited);
- a writable existing child under a private root, named as the export's parent ("case", the export's folder "case/b").
Each case must be refused with the exact reason (POSIX: "writable by its group or by others"; Windows: "an ACL entry
lets another principal change it"), naming the folder that is not private, and nothing new may appear under the test
root (its listing, by lstat, the same after as before). A case accepted, or that made anything, is FAIL; one refused
for another reason, or that raised anything but a tool error, is INCONCLUSIVE. The result, every case with its
refusal text and both listings, both commits (as the harness reads them) and the platform, is written whatever happens
to BASE/step0.json, with a scrubbed copy (roles for paths: step0-matrix.json) for the review repository, (BASE as tests/manual/swap_paused.py makes it), which the harness requires (verdict PASS, the same
commits and platform, a clean tree, at most a day old) and copies into its run folder beside record.json. FAIL or
INCONCLUSIVE stops the sequence: the owner is not asked."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from clouddiskexplorer_mcp import export
from conftest import ToolFailed

sys.path.insert(0, str(Path(__file__).parent))
import swap_paused  # noqa: E402  (BASE, the commits and the result's name are the harness's own)

WINDOWS = sys.platform == "win32"
REASON = "an ACL entry lets another principal change it" if WINDOWS else "writable by its group or by others"
TOOLS = ("cdexp_export", "cdexp_export_range")
CASES = ("writable root", "writable child")
pytestmark = pytest.mark.skipif(not os.environ.get("SWAP_RUN"), reason="set SWAP_RUN=1 to run step 0")


def make_writable(path: Path) -> None:
    """Another account may change it: POSIX mode 0777; Windows Everyone Modify, inherited by what is made inside."""
    if WINDOWS:
        subprocess.run(["icacls", str(path), "/grant", "*S-1-1-0:(OI)(CI)M"], check=True, capture_output=True)
    else:
        os.chmod(path, 0o777)


def listing(root: Path) -> list[str]:
    """Every name under root, relative, without following links."""
    out = []
    for top, dirs, files in os.walk(root, followlinks=False):
        out += [os.path.relpath(os.path.join(top, n), root) for n in dirs + files]
    return sorted(out)


def judge(case: dict) -> str:
    """PASS, FAIL or INCONCLUSIVE for one case, from what was recorded."""
    if case["outcome"] == "accepted" or case["after"] != case["before"]:
        return "FAIL"
    if case["outcome"] != "refused" or REASON not in case["text"] or case["names"] not in case["text"]:
        return "INCONCLUSIVE"
    return "PASS"


def scrubbed(result: dict) -> dict:
    """step 0's result for the review repository: roles for paths (the test root is "ROOT", its child "ROOT/case"),
    the commits and the tree's state, never cdexp's path or an account's name."""
    def roles(text: str, case: dict) -> str:
        for form in sorted({case["root"], str(Path(case["root"]).resolve())}, key=len, reverse=True):
            text = text.replace(form, "ROOT")
        return text

    ran = result.get("commits") or {}
    return {"platform": result.get("platform"), "verdict": result.get("verdict"),
            "commits": {k: ran.get(k) for k in ("mcp", "cdexp", "mcp_dirty")},
            "reason_expected": result.get("reason_expected"), "started": result.get("started"),
            "finished": result.get("finished"),
            "cases": [{"tool": c["tool"], "case": c["case"], "folder": c["folder"], "outcome": c["outcome"],
                       "names": roles(c["names"], c), "text": roles(c["text"], c), "before": c["before"],
                       "after": c["after"], "verdict": c["verdict"]} for c in result.get("cases", [])]}


def verdict(cases: list[dict]) -> str:
    verdicts = [c["verdict"] for c in cases]
    if len(cases) != len(TOOLS) * len(CASES):
        return "INCONCLUSIVE"
    return "FAIL" if "FAIL" in verdicts else "INCONCLUSIVE" if "INCONCLUSIVE" in verdicts else "PASS"


async def one(call, disk: str, tool: str, case: str, root: Path, monkeypatch) -> dict:
    root.parent.mkdir(mode=0o700)
    root.mkdir(mode=0o700)
    if case == "writable root":
        make_writable(root)
        not_private, folder = root, "case/a"
    else:
        (root / "case").mkdir(mode=0o700)
        make_writable(root / "case")
        not_private, folder = root / "case", "case/b"
    monkeypatch.setenv(export.ROOT_ENV, str(root))
    args = {"disk": disk, "volume": "0", "purpose": "swap test step 0", "folder": folder}
    args |= {"paths": ["/big/renamed-201.txt"]} if tool == "cdexp_export" else {"offset": "0", "length": 16}
    record = {"tool": tool, "case": case, "folder": folder, "names": str(not_private.resolve()), "root": str(root),
              "before": listing(root)}
    try:
        await call(tool, **args)
        record |= {"outcome": "accepted", "text": ""}
    except ToolFailed as exc:
        record |= {"outcome": "refused", "text": str(exc)}
    except Exception as exc:  # noqa: BLE001  anything else is recorded, never a pass
        record |= {"outcome": f"error: {type(exc).__name__}", "text": str(exc)}
    record["after"] = listing(root)
    record["verdict"] = judge(record)
    return record


async def test_step0(call, indexed_ntfs, tmp_path, monkeypatch):
    now = swap_paused.commits()
    base = swap_paused.base()
    result: dict = {"platform": sys.platform, "commits": now, "reason_expected": REASON, "started": time.time(),
                    "cases": [], "verdict": "INCONCLUSIVE"}
    try:
        for tool in TOOLS:
            for n, case in enumerate(CASES):
                result["cases"].append(await one(call, indexed_ntfs, tool, case,
                                                 tmp_path / f"{tool}-{n}" / "root", monkeypatch))
        result["verdict"] = verdict(result["cases"])
    finally:
        result["finished"] = time.time()
        tmp = base / f".step0-{os.getpid()}.json"
        tmp.write_text(json.dumps(result, indent=1))
        os.chmod(tmp, 0o644)
        os.replace(tmp, base / swap_paused.STEP0)
        tmp.write_text(json.dumps(scrubbed(result), indent=1))
        os.chmod(tmp, 0o644)
        os.replace(tmp, base / swap_paused.STEP0_SCRUBBED)
        for c in result["cases"]:
            print(f"step 0: {c['verdict']:12} {c['tool']:20} {c['case']:15} {c['outcome']}", flush=True)
        print("STEP 0:", result["verdict"], flush=True)
        print(f"result: {base / swap_paused.STEP0} (private); {base / swap_paused.STEP0_SCRUBBED} (scrubbed, for "
              "the review)", flush=True)
    if result["verdict"] != "PASS":
        pytest.fail(f"step 0: {result['verdict']}; the sequence stops (the owner is not asked)")
