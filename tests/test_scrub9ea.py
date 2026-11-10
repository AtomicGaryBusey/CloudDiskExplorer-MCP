"""Review of 9ea2e5c's row-cell scrub (automated commit security review, 4 findings): cdexp_job_result_text scrubs each
window with the bytes around it, so a form cut by the window's edge never passes in part; where and distinct read
scrubbed cells, so a where's count is no oracle for hidden text and distinct cuts a value only after its scrub; and a
decimal or hex cell is exempt only from a blind source's forms, never from a secret's."""
from __future__ import annotations

import json

import pytest
from test_r1104 import HOST, NOTE, URL, _blind
from test_round26 import _job

import clouddiskexplorer_mcp.server as srv

SECRET = "https://store.example.net/share/0123456789abcdef0123/disk.vhd?sig=SECRETSIG123456"
TOKEN = "0123456789abcdef0123"


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in ("_runs", "_has_cache", "_has_facts", "_job_wanted", "_burn_noted", "_job_options", "_burn_seen",
                 "_burn_files_cache", "_flag_checked", "_results_read", "_row_counts_cache", "_offers", "_job_offers",
                 "_secret_urls", "_retired_secrets", "_secret_disks", "_scrub_memo", "_where_matched"):
        monkeypatch.setattr(srv, name, {})
    monkeypatch.setattr(srv, "_saved_sources", None)
    monkeypatch.delenv(srv.HIDE_SOURCES_ENV, raising=False)


def _secret(monkeypatch):
    monkeypatch.setattr(srv, "_secret_urls", {"vault": SECRET})
    monkeypatch.setattr(srv, "_secret_disks", {"vault": "op://Agents/disk/url"})


def _text_job(monkeypatch, data: bytes):
    async def job_in(job_id):
        return "1"

    async def job(job_id):
        return {"id": job_id, "analysis": "exif", "status": "done", "kind": "analysis"}

    async def post(*segments, body=None):
        return {"ticket": "t"}

    async def download(segments, ticket, offset, max_bytes):
        return data[offset:offset + max_bytes], offset + max_bytes < len(data)

    monkeypatch.setattr(srv, "_job_in", job_in)
    monkeypatch.setattr(srv, "_job", job)
    monkeypatch.setattr(srv.client, "post", post)
    monkeypatch.setattr(srv.client, "download", download)


# -- 1: a window's edge cuts no form --------------------------------------------------------------------------------------

def _pieces(out: dict) -> str:
    return out.get("data", "")


@pytest.mark.parametrize("cut", range(1, len("001Win10")))  # the stem is the form here
async def test_a_form_cut_by_the_windows_end_never_shows_in_part(call, monkeypatch, cut):
    _blind(monkeypatch)
    prefix = "x" * 50
    data = (prefix + "/…/001Win10.E14 failed\n").encode()
    end = len((prefix + "/…/").encode()) + cut
    _text_job(monkeypatch, data)
    first = await call("cdexp_job_result_text", job_id="1-1", format="json", max_bytes=end)
    shown = _pieces(first)
    assert "001Win10"[:cut] not in shown
    assert shown == prefix + "/…/" + srv.HIDDEN_SOURCE and first["next_offset"] == end
    second = await call("cdexp_job_result_text", job_id="1-1", format="json", offset=end)
    rest = _pieces(second)
    assert rest == srv.HIDDEN_SOURCE + " failed\n"  # r1109: the stem with its extension is one form in a row


async def test_a_form_cut_by_the_windows_start_is_its_placeholder(call, monkeypatch):
    _blind(monkeypatch)
    data = f"head,{NOTE}\n".encode()
    at = data.index(b"Win10.E14")  # inside "001Win10.E14"
    _text_job(monkeypatch, data)
    out = await call("cdexp_job_result_text", job_id="1-1", format="csv", offset=at)
    assert "Win10" not in out["data"] and out["data"].startswith(srv.HIDDEN_SOURCE)
    assert out["bytes"] == len(data) - at


async def test_a_window_of_txt_cut_to_whole_lines_still_reads_its_context(call, monkeypatch):
    _blind(monkeypatch)
    data = ("a\n" + "y" * 20 + f" {HOST}/x\nlast\n").encode()
    _text_job(monkeypatch, data)
    out = await call("cdexp_job_result_text", job_id="1-1", format="txt", max_bytes=len(data) - 3)
    assert HOST[:5] not in out["data"] and out["data"].endswith("\n")


async def test_a_window_with_no_hidden_source_is_read_as_before(call, monkeypatch):
    data = f"path,note\n/a.jpg,{NOTE}\n".encode()
    _text_job(monkeypatch, data)
    out = await call("cdexp_job_result_text", job_id="1-1", format="csv", max_bytes=20)
    assert out["data"] == data[:10].decode() and out["truncated"] is True and out["next_offset"] == 10


def test_a_failed_window_check_gives_its_placeholder(monkeypatch):
    _blind(monkeypatch)

    def broken(_secrets):
        raise RuntimeError("no")

    monkeypatch.setattr(srv, "_scrubber_full", broken)
    scrub, _ = srv._window_scrubber()
    assert scrub(b"", HOST.encode(), b"") == srv.SCRUB_FAILED.encode()


def test_the_window_scrub_keeps_bytes_that_are_not_utf8_and_a_disks_name(monkeypatch):
    _blind(monkeypatch)
    scrub, margin = srv._window_scrubber()
    assert margin >= 4 * len(URL)
    assert scrub(b"\xff", b"\xfe w10 \x80 " + HOST.encode() + b" \xc3", b"\xa9") == \
        b"\xfe w10 \x80 " + srv.HIDDEN_SOURCE.encode() + b" \xc3"


# -- 2, 3: where and distinct read scrubbed cells -------------------------------------------------------------------------

ROWS = [{"path": "/a.jpg", "note": NOTE}, {"path": "/b.jpg", "note": "fine"}]


async def test_a_where_on_hidden_text_matches_nothing(call, monkeypatch):
    _blind(monkeypatch)
    _job(monkeypatch, ROWS, "exif", ["exif"])
    out = await call("cdexp_job_results", job_id="1-1", where={"note": {"contains": "001Win10"}}, count_only=True)
    assert out["matched"] == 0
    out = await call("cdexp_job_results", job_id="1-1", where={"note": {"contains": HOST}}, count_only=True)
    assert out["matched"] == 0


async def test_a_where_matches_the_placeholder_and_shows_it(call, monkeypatch):
    _blind(monkeypatch)
    _job(monkeypatch, ROWS, "exif", ["exif"])
    out = await call("cdexp_job_results", job_id="1-1", where={"note": {"contains": "source hidden"}})
    assert out["matched"] == 1 and HOST not in json.dumps(out)


async def test_without_hiding_a_where_reads_the_cells_as_they_are(call, monkeypatch):
    _job(monkeypatch, ROWS, "exif", ["exif"])
    out = await call("cdexp_job_results", job_id="1-1", where={"note": {"contains": "001Win10"}}, count_only=True)
    assert out["matched"] == 1


async def test_distinct_cuts_a_value_only_after_its_scrub(call, monkeypatch):
    _blind(monkeypatch)
    lead = "e" * (srv.DISTINCT_VALUE_MAX - 4)
    rows = [{"note": lead + "001Win10.E01 tail" + "z" * 50}]
    _job(monkeypatch, rows, "exif", ["exif"])
    out = await call("cdexp_job_results", job_id="1-1", distinct="note")
    value = out["distinct"]["values"][0]["value"]
    assert "001W" not in value and value.startswith(lead + "(sou")


# -- 4: a decimal or hex cell is exempt from a blind source's forms only ---------------------------------------------------

def test_a_secrets_hex_token_is_scrubbed_from_a_whole_cell(monkeypatch):
    _secret(monkeypatch)
    rows = srv._scrub_cells([{"token": TOKEN, "n": "12"}])
    assert TOKEN not in json.dumps(rows) and rows[0]["n"] == "12"


def test_a_blind_sources_hex_stem_is_still_kept_in_a_hash_cell(monkeypatch):
    monkeypatch.setenv(srv.HIDE_SOURCES_ENV, "1")
    monkeypatch.setattr(srv, "_saved_sources", {"d": "https://h.example.net/x/0123456789abcdef.E01"})
    rows = srv._scrub_cells([{"sha": "0123456789abcdef"}])
    assert rows[0]["sha"] == "0123456789abcdef"


def test_the_window_scrub_replaces_only_forms_that_reach_into_the_piece(monkeypatch):
    _blind(monkeypatch)
    scrub, _ = srv._window_scrubber()
    place = srv.HIDDEN_SOURCE.encode()
    assert scrub(HOST.encode() + b" ", b"abc", b" " + HOST.encode()) == b"abc"
    assert scrub(b"", b"ab " + HOST[:3].encode(), HOST[3:].encode() + b" " + HOST.encode()) == b"ab " + place
    assert scrub(HOST[:3].encode(), HOST[3:].encode() + b" x " + HOST.encode() + b" y", b"") == \
        place + b" x " + place + b" y"


def test_a_window_scrub_that_fails_while_matching_gives_its_placeholder(monkeypatch):
    _blind(monkeypatch)

    class Broken:
        def finditer(self, _text):
            raise RuntimeError("no")

    monkeypatch.setattr(srv, "_scrubber_full", lambda _secrets, **_kw: (Broken(), [], 10))
    scrub, _ = srv._window_scrubber()
    assert scrub(b"", HOST.encode(), b"") == srv.SCRUB_FAILED.encode()


# -- automated review of e0e61f3 ---------------------------------------------------------------------------------------

async def test_a_blind_report_is_blinded_before_it_is_scrubbed(call, monkeypatch):
    # The placeholder holds an apostrophe: put in first, it would end a quoted parent name early and show its rest.
    _blind(monkeypatch)
    _text_job(monkeypatch, b"image: VMDK image, a snapshot of 'gold-001Win10-parentname.vmdk'\nmodel: Cruzer\n")

    async def job(job_id):
        return {"id": job_id, "analysis": "check-image", "status": "done", "kind": "analysis"}

    monkeypatch.setattr(srv, "_job", job)
    out = await call("cdexp_job_result_text", job_id="1-1", format="txt")
    assert "parentname" not in out["data"] and "001Win10" not in out["data"] and srv.PARENT_HIDDEN in out["data"]


async def test_a_json_cells_escaped_form_is_scrubbed_and_where_cannot_find_it(call, monkeypatch):
    monkeypatch.setenv(srv.HIDE_SOURCES_ENV, "1")
    monkeypatch.setattr(srv, "_saved_sources", {"d": "https://h.example.net/x/\u00e9t\u00e9-disk.E01"})
    cell = json.dumps({"Path": "C:\\\\\u00e9t\u00e9-disk.E01", "Other": "kept"})  # ensure_ascii: \u00e9
    assert "\\u00e9" in cell
    _job(monkeypatch, [{"data": cell, "n": 1}], "evtx", ["evtx"])
    out = await call("cdexp_job_results", job_id="1-1", where={"data.Path": {"contains": "\u00e9t\u00e9-disk"}},
                     count_only=True)
    assert out["matched"] == 0
    out = await call("cdexp_job_results", job_id="1-1")
    text = out["rows"][0]["data"]
    assert "00e9t" not in text and srv.HIDDEN_SOURCE in json.loads(text)["Path"]


def test_a_whole_urls_escaped_spelling_is_one_form(monkeypatch):
    # A URL with "/" and non-ASCII, as json.dumps writes it in a cell (\\u00e9, "/" as it is): the whole URL is one
    # placeholder, not its host and stem apart with the rest between them shown.
    monkeypatch.setenv(srv.HIDE_SOURCES_ENV, "1")
    url = "https://h.example.net/case/été-disk.E01"
    monkeypatch.setattr(srv, "_saved_sources", {"d": url})
    cell = json.dumps({"error": f"fetch {url} failed"})
    assert "\\u00e9" in cell and "/case/" in cell
    assert json.loads(srv._scrub_cells([{"data": cell}])[0]["data"])["error"] == f"fetch {srv.HIDDEN_SOURCE} failed"


# -- security review of 9ea2e5c: C1 (speed), C2 (cut URLs), C3 (one scrub) ------------------------------------------------

TRICKY = "aAsSſkKKßẞiIİıσςΣµμ/._- 0"


def _random_text(rng, n):
    return "".join(rng.choice(TRICKY) for _ in range(n))


def test_the_checked_pattern_matches_exactly_what_the_full_one_does():
    import random
    rng = random.Random(9)
    for _ in range(3000):
        forms = sorted({_random_text(rng, rng.randint(2, 5)) for _ in range(rng.randint(1, 6))}, key=len, reverse=True)
        pattern = srv._ScrubPattern([(srv.re.escape(f), f.casefold(), f"<{i}>") for i, f in enumerate(forms)])
        for _ in range(20):
            text = _random_text(rng, rng.randint(0, 30))

            def place(m):
                return pattern.items[int(m.lastgroup[1:])][2]

            assert pattern.sub(place, text) == pattern.full.sub(place, text), (forms, text)


def _many_disks(monkeypatch, n=6):
    monkeypatch.setenv(srv.HIDE_SOURCES_ENV, "1")
    monkeypatch.setattr(srv, "_saved_sources", {f"d{i}": f"https://host{i}.example.net/download/case-{i}-images/"
                                                         f"image{i}.E01" for i in range(n)})


def test_scrubbing_a_megabyte_with_many_hidden_sources_is_quick(monkeypatch):
    import time
    _many_disks(monkeypatch)
    pattern, _ = srv._scrubber({})
    assert len(pattern.items) > 60
    scrub = srv._cell_scrubber()
    text = ("an ordinary row of evidence text, nothing hidden in it. " * 20000)[:1 << 20]
    began = time.monotonic()
    assert scrub(text) == text
    assert scrub(text + " https://host3.example.net/x") .endswith(srv.HIDDEN_SOURCE)
    assert time.monotonic() - began < 2.0


@pytest.mark.parametrize("cut", [8, 20, 30, 45])
def test_a_url_cdexp_cut_short_is_hidden_whole(monkeypatch, cut):
    monkeypatch.setenv(srv.HIDE_SOURCES_ENV, "1")
    url = "https://archive.org/download/cfreds-case-leakage/001Win10.E01"
    monkeypatch.setattr(srv, "_saved_sources", {"w10": url})
    text = f"not read: Client error '404' for url '{url[:len('https://archive.org/') + cut]}"
    out = srv._scrub_cells([{"note": text}])[0]["note"]
    assert "download" not in out and "cfreds" not in out and out.endswith("url '" + srv.HIDDEN_SOURCE)


def test_a_sibling_segments_url_is_hidden_whole(monkeypatch):
    _blind(monkeypatch)
    out = srv._scrub_cells(["fetch https://archive.org/download/case-image/001Win10.E14 failed"])[0]
    assert out == f"fetch {srv.HIDDEN_SOURCE} failed"


def test_a_secrets_url_cut_inside_its_token_is_hidden_whole(monkeypatch):
    _secret(monkeypatch)
    text = "GET " + SECRET[:SECRET.index(TOKEN) + 16]
    out = srv._scrub_cells([{"e": text}])[0]["e"]
    assert TOKEN[:8] not in out and "share" not in out and out.startswith("GET (a secret held in memory")


def test_a_url_on_another_host_is_left_alone(monkeypatch):
    _blind(monkeypatch)
    text = "visited https://example.org/download/page"
    assert srv._scrub_cells([text]) == [text]


async def test_a_scanned_rows_placeholder_is_never_scrubbed_inside(call, monkeypatch):
    monkeypatch.setenv(srv.HIDE_SOURCES_ENV, "1")
    monkeypatch.setattr(srv, "_saved_sources", {"d": "/Volumes/cases/configuration.dd"})
    _job(monkeypatch, [{"note": "x configuration.dd y", "n": 1}], "exif", ["exif"])
    out = await call("cdexp_job_results", job_id="1-1", where={"n": 1})
    assert out["rows"][0]["note"] == f"x {srv.HIDDEN_SOURCE} y"
    out = await call("cdexp_job_results", job_id="1-1", distinct="note")
    assert out["distinct"]["values"][0]["value"] == f"x {srv.HIDDEN_SOURCE} y"


@pytest.mark.parametrize("form, text", [(" İ", "-σ ık"), ("ki", "Kİ"), ("aı", "xAI"), ("ai", "aı")])
def test_the_turkish_i_turns_the_check_off(form, text):
    pattern = srv._ScrubPattern([(srv.re.escape(form), form.casefold(), "<p>")])
    assert pattern.sub(lambda m: "<p>", text) == pattern.full.sub(lambda m: "<p>", text)
    assert pattern.full.search(text)


async def test_a_window_starting_deep_inside_a_long_url_hides_it(call, monkeypatch):
    _blind(monkeypatch)
    path = "p" * 1500
    data = f"x https://{HOST}/{path}/tail failed\n".encode()
    at = data.index(b"/tail") - 10
    _text_job(monkeypatch, data)
    out = await call("cdexp_job_result_text", job_id="1-1", format="csv", offset=at)
    assert "tail" not in out["data"] and out["data"] == srv.HIDDEN_SOURCE + " failed\n"


# -- automated review of bb90371 -----------------------------------------------------------------------------------------

@pytest.mark.parametrize("fill", ["a", "0f", "a.b-"])
def test_a_long_run_of_scheme_characters_holding_the_host_is_scrubbed_quickly(monkeypatch, fill):
    import time
    _blind(monkeypatch)
    scrub = srv._cell_scrubber()
    text = fill * (300_000 // len(fill)) + HOST + fill * (300_000 // len(fill))
    began = time.monotonic()
    out = scrub(text)
    assert time.monotonic() - began < 2.0 and HOST not in out


def test_a_url_token_still_takes_a_short_scheme_after_a_space(monkeypatch):
    _blind(monkeypatch)
    assert srv._scrub_cells(["x https://" + HOST + "/a/b y"]) == [f"x {srv.HIDDEN_SOURCE} y"]


async def test_a_value_decoded_with_other_escapes_is_scrubbed_where_and_distinct_read_it(call, monkeypatch):
    _blind(monkeypatch)
    cell = '{"Path": "\\u0030\\u0030\\u0031Win10.E05 copy"}'  # 001Win10.E05, every digit escaped
    assert json.loads(cell)["Path"] == "001Win10.E05 copy"
    _job(monkeypatch, [{"data": cell, "n": 1}], "evtx", ["evtx"])
    out = await call("cdexp_job_results", job_id="1-1", where={"data.Path": {"contains": "001Win10"}},
                     count_only=True)
    assert out["matched"] == 0
    out = await call("cdexp_job_results", job_id="1-1", distinct="data.Path")
    assert out["distinct"]["values"][0]["value"] == f"{srv.HIDDEN_SOURCE} copy"


def test_a_placeholder_is_never_scrubbed_inside(monkeypatch):
    monkeypatch.setenv(srv.HIDE_SOURCES_ENV, "1")
    monkeypatch.setattr(srv, "_saved_sources", {"d": "/Volumes/cases/configuration.dd"})
    once = srv._scrub("x configuration.dd y")
    assert once == f"x {srv.HIDDEN_SOURCE} y" and srv._scrub(once) == once
    assert srv._scrub_cells([once]) == [once]
    for placeholder in srv.PLACEHOLDERS:
        assert srv._scrub(placeholder) == placeholder


def test_a_url_glued_to_a_digit_is_hidden_whole(monkeypatch):
    _blind(monkeypatch)
    # "1" can start no scheme: the scheme starts at "h", with a scheme character before it.
    assert srv._scrub_cells([f"=1https://{HOST}/download/case-image/x y"]) == [f"=1{srv.HIDDEN_SOURCE} y"]


async def test_a_nested_objects_decoded_keys_are_scrubbed_too(call, monkeypatch):
    _blind(monkeypatch)
    cell = '{"Obj": {"\\u0030\\u0030\\u0031Win10.E05": 1, "k": "v"}}'
    assert "001Win10.E05" in json.loads(cell)["Obj"]
    _job(monkeypatch, [{"data": cell, "n": 1}], "evtx", ["evtx"])
    out = await call("cdexp_job_results", job_id="1-1", where={"data.Obj": {"contains": "001Win10"}}, count_only=True)
    assert out["matched"] == 0
    out = await call("cdexp_job_results", job_id="1-1", distinct="data.Obj")
    assert out["distinct"]["values"][0]["value"] == {srv.HIDDEN_SOURCE: 1, "k": "v"}


async def test_a_decoded_lists_items_are_scrubbed(call, monkeypatch):
    _blind(monkeypatch)
    _job(monkeypatch, [{"data": '{"L": ["\\u0030\\u0030\\u0031Win10.E05", "ok"]}', "n": 1}], "evtx", ["evtx"])
    out = await call("cdexp_job_results", job_id="1-1", distinct="data.L")
    assert out["distinct"]["values"][0]["value"] == [srv.HIDDEN_SOURCE, "ok"]
