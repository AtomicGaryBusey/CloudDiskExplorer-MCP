"""Runs over a disk whose web source really stops answering (HTTP 503), not cdexp's documented shapes: what an analysis
and an export say of it, and what the export's logs keep. cdexp's waits between tries are set to zero in a wrapper."""

from __future__ import annotations

import http.server
import io
import json
import re
import subprocess
import sys
import tarfile
import threading

import pytest
from conftest import CDEXP
from test_export import _finished, export_root  # noqa: F401 - the fixture

import clouddiskexplorer_mcp.server as srv
from clouddiskexplorer_mcp import export
from clouddiskexplorer_mcp.process import CdexpServer

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the wrapper that sets cdexp's waits to zero is a script")

SIZE, MIDDLE = 2 << 20, 1 << 20  # each file on its own megabytes: a failed request takes what it read ahead with it


class Source:
    """A web server of one tar of 8 files. `bad`: byte ranges answered 503; `last`: once it is asked for, all are."""

    def __init__(self):
        out = io.BytesIO()
        with tarfile.open(fileobj=out, mode="w") as tar:
            for n in range(8):
                info = tarfile.TarInfo(f"f{n}.txt")
                info.size = SIZE
                tar.addfile(info, io.BytesIO((b"needle %d\n" % n).ljust(SIZE, b".")))
        self.data, self.bad, self.last, self.gone = out.getvalue(), [], None, False
        self.at = [self.data.index(b"needle %d\n" % n) for n in range(8)]
        source = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def answer(self, status, data=b"", length=None):
                self.send_response(status)
                self.send_header("Content-Length", str(len(data) if length is None else length))
                self.send_header("ETag", '"one"')
                self.end_headers()
                self.wfile.write(data)

            def do_HEAD(self):
                self.answer(200, length=len(source.data))

            def do_GET(self):
                first, last = map(int, re.match(r"bytes=(\d+)-(\d+)", self.headers["Range"]).groups())
                source.gone = source.gone or source.last is not None and first <= source.last <= last
                if source.gone or any(first < end and start <= last for start, end in source.bad):
                    self.answer(503)
                else:
                    self.answer(206, source.data[first:last + 1])

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}/disk.tar"


@pytest.fixture
def quick(cdexp_server, cdexp_env, tmp_path, monkeypatch):
    """A cdexp gui of its own, which waits for nothing between its tries of a read."""
    python = (CDEXP.parent / "python").absolute()
    if not python.exists():
        pytest.skip("cdexp's Python is not beside its command")
    wrapper = tmp_path / "cdexp"
    wrapper.write_text(f"#!{python} -I\nimport sys\nfrom cdexp import blob, cli\n"
                       "blob.STATUS_WAITS, blob.PATIENT_WAITS = (0, 0, 0, 0), ()\nsys.exit(cli.main())\n")
    wrapper.chmod(0o700)
    server = CdexpServer(executable=str(wrapper), env=cdexp_env)
    monkeypatch.setattr(srv.client, "server", server)
    source = Source()
    yield source
    server.stop()
    source.httpd.shutdown()
    source.httpd.server_close()


@pytest.mark.parametrize("how", ["one file", "gone"])
async def test_a_source_that_stops_answering_is_said_first_and_logged(call, cdexp_env, export_root, quick, how):  # noqa: F811
    if srv.SOURCE_FAILURES_FEATURE not in (await srv._features() or []):
        pytest.skip("this cdexp does not say what its source did not give")
    disk = "live" + how[:3]
    subprocess.run([str(CDEXP), "add", disk, quick.url], env=cdexp_env, check=True, capture_output=True)
    await call("cdexp_index_volume", disk=disk, volume="0", wait_seconds=60)
    if how == "gone":
        quick.last = quick.at[3] + MIDDLE
    else:
        quick.bad = [(quick.at[3] + MIDDLE, quick.at[3] + MIDDLE + 512)]
    ended = {"ended_early": True, "stopped_reason": "source-gone"} if how == "gone" else {}
    read = [0, 1, 2] if how == "gone" else [0, 1, 2, 4, 5, 6, 7]

    started = await call("cdexp_run_analysis", disk=disk, volume="0", kind="grep", options={"text": ["needle"]}, wait_seconds=60)
    page = await call("cdexp_job_results", job_id=started["job"]["id"])
    for said in (started, page):
        assert said["source_failures"] == {"reads": 1, "files": 1, **ended, "paths": ["/f3.txt"]}
        assert said["source_failures_note"].startswith("source_failures: INCOMPLETE") and ("ended_early:" in said["source_failures_note"]) == bool(ended)
    assert [row["path"] for row in page["rows"]] == [f"/f{n}.txt" for n in read]
    flag = next(f for f in (await call("cdexp_flagged"))["flagged"] if f["flag"] == "source_failures")
    assert flag["files"] == 1 and flag.get("ended_early", False) == bool(ended)

    out = (await _finished(call, await call("cdexp_export", disk=disk, volume="0", paths=[f"/f{n}.txt" for n in range(8)],
                                            purpose="a source that fails", folder="live", wait_seconds=60)))["export"]
    missing = [f"/f{n}.txt" for n in range(8) if n not in read]
    assert out["files"] == out["verified"] == len(read) and [x["path"] for x in out["not_exported"]] == missing
    assert "503" in out["not_exported"][0]["reason"] and all("not tried" in x["reason"] for x in out["not_exported"][1:])
    for log in (export_root / "live" / export.LOG_NAME, export_root / export.PRIVATE / export.LOG_NAME):
        end = json.loads(log.read_text().splitlines()[-1])
        assert (end["record"], end["files"], end["not_exported"]) == ("end", len(read), len(missing))
        assert end["source_failures"] == {"reads": 1, "files": 1, **ended, "paths": ["/f3.txt"]}
