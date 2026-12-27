"""A blind examination: the names of an image's own files are hidden whatever is in them, and hiding them takes time by the text's
length, not its square (security review of 2026-12-25, acf_f55851ed and acf_9a428572)."""

from __future__ import annotations

import subprocess
import sys

import pytest

import clouddiskexplorer_mcp.server as srv

PARTS, PARENT = srv.PARTS_HIDDEN, srv.PARENT_HIDDEN
TEXTS = [  # each name is NAME
    ("raw, split into 3 parts (NAME ...); more", f"raw, split into 3 parts {PARTS}; more"),
    ("INCOMPLETE: part NAME is missing and NAME is here, so only the 1 part before it is read",
     f"INCOMPLETE: a part is missing and a later one is here {PARTS}, so only the 1 part before it is read"),
    ("INCOMPLETE, most likely: volume 0 goes on past the last part that is here, so NAME and those after it can be missing",
     f"INCOMPLETE, most likely: volume 0 goes on past the last part that is here, so {PARTS} and those after it can be missing"),
    ("Hyper-V VHD Set, current file NAME, 2 snapshots; VHDX", f"Hyper-V VHD Set, current file {PARTS}, 2 snapshots; VHDX"),
    ("VHD Set: its current file NAME: not a VHDX", f"VHD Set: its current file {PARTS}: not a VHDX"),
    ("parent could not be opened (NAME: gone); it names 'x'; give", f"parent could not be opened ({PARENT}); it names {PARENT}; give"),
    ("parent could not be opened (NAME: gone (2))", f"parent could not be opened ({PARENT})"),
    ("the parent; it names a=NAME; give a folder", f"the parent; it names {PARENT}; give a folder"),
    ("its locator names a=NAME", f"its locator names {PARENT}")]


@pytest.fixture(autouse=True)
def blind(monkeypatch):
    monkeypatch.setenv(srv.HIDE_SOURCES_ENV, "1")
    monkeypatch.setattr(srv, "_saved_sources", {})


@pytest.mark.parametrize("text, shown", TEXTS)
@pytest.mark.parametrize("name", ["quokka.001", "a\nquokka.002", "\nquokka\r\n\n.003", "a\u2028quokka"])
def test_a_line_break_in_a_name_hides_no_less(text, shown, name):
    said = srv._scrub(text.replace("NAME", name))
    assert said == shown and srv._scrub(said) == said  # and a text hidden already stays as it is
    assert srv._scrub(f"{text} | {text}".replace("NAME", name)).count("quokka") == 0


@pytest.mark.parametrize("text", [
    "split into 3 parts (quokka", "INCOMPLETE: part quokka.001 is missing and quokka.0",
    "volume 0 goes on past the last part that is here, so quokka.0", "VHD Set: its current file quokka.av",
    "could not be opened (/m/quokka.vmdk: No su", "it names a=quokka"])
def test_a_text_cut_inside_a_name_is_hidden_to_its_end(text):
    said = srv._scrub("cannot open: " + text)
    assert "quokka" not in said and said.startswith("cannot open: ") and srv._scrub(said) == said


@pytest.mark.parametrize("text", [
    "INCOMPLETE: part of the log was not read", "a.txt could not be opened (No such file); skipped, 3 (three) more",
    "VHD Set, current file a/b.avhdx: no", "it names the key; see there", "it names ; x", "split into 3 parts of 2 GiB",
    "INCOMPLETE: part a is missing", "nothing of this kind", ""])
def test_other_words_stay(text):
    assert srv._scrub(text) == text


@pytest.mark.parametrize("name, said", [("a.001", True), ("a\nb.001", True)])
def test_a_set_with_a_part_missing_is_known(name, said):
    assert srv._incomplete_set(TEXTS[1][0].replace("NAME", name)) is said
    assert not srv._incomplete_set("raw image") and not srv._incomplete_set("INCOMPLETE: part x")


def test_a_reports_lines_hide_a_name_over_several():
    report = "image: split into 3 parts (a\nquokka\nb.001 ...)\nchunks: 12\nINCOMPLETE: part quokka\nx is missing and quokka is here, so only the 1 part before it is read\nlast"
    said = srv._blind_lines(b"", report.encode(), b"").decode().split("\n")
    assert "quokka" not in str(said) and "b.001" not in str(said) and said[3] == "chunks: 12" and said[-1] == "last" and len(said) == 7


    head = b"image: split into 3 parts (quo"
    assert srv._blind_lines(head, b"kka\nquokka.001 ...)\nchunks: 12", b"").decode() == f"{srv.HIDDEN_LABEL}\n{srv.HIDDEN_LABEL}\nchunks: 12"
    assert srv._blind_lines(b"", b"split into 3 parts (a\nquokka", b"").count(b"quokka") == 0  # the page ends inside the name
    assert srv._blind_lines(b"", b"INCOMPLETE: part of it\nchunks: 12", b"") == b"INCOMPLETE: part of it\nchunks: 12"


def test_a_reports_lines_hide_the_next_parts_name_over_several():
    report = b"incomplete: INCOMPLETE, most likely: volume 0 goes on past the last part that is here, so a\nquokka\nb.003 and those after it can be missing\nlast"
    said = srv._blind_lines(b"", report, b"").decode().split("\n")
    assert "quokka" not in str(said) and "b.003" not in str(said) and said[-1] == "last" and len(said) == 4
    at = report.index(b"quokka")
    assert b"quokka" not in srv._blind_lines(report[:at], report[at:], b"") and b"quokka" not in srv._blind_lines(b"", report[:at + 6], report[at + 6:])


HOSTILE = ["goes on past the last part that is here, so ", "INCOMPLETE: part ", "split into 1 parts (", "VHD Set, current file ", "VHD Set, current file a/", "could not be opened (", "it names x ",
           "could not be opened () ", "INCOMPLETE: part x is missing and ", "backing file '\\", "1 internal snapshot(s) ('a', ", "bytes 1-1 of ",
           "the extent '", "examiner '\\'"]
TIMED = """
import sys, time
import clouddiskexplorer_mcp.server as srv
srv._saved_sources = {}
for unit in HOSTILE:
    for end in ("", ";", "/: ", ") x"):
        text = unit * (400_000 // len(unit)) + end
        began = time.process_time()
        srv._scrub(text); srv._blind_image(text); srv._incomplete_set(text)
        print(round(time.process_time() - began, 2), repr(unit + end), flush=True)
"""


def test_a_crafted_text_takes_time_by_its_length():
    """400,000 characters: a pattern that looks for its end anew from each start takes minutes over them."""
    done = subprocess.run([sys.executable, "-c", TIMED.replace("HOSTILE", repr(HOSTILE))], capture_output=True, text=True, timeout=100)
    assert done.returncode == 0, done.stderr[-500:]
    spent = [float(line.split(" ", 1)[0]) for line in done.stdout.splitlines()]
    assert len(spent) == 4 * len(HOSTILE) and max(spent) < 5, done.stdout
