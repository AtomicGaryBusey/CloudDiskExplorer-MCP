"""Approving a secret on Windows (Windows Hello) and on a Linux desktop (polkit): the owner's decisions of 2026-12-31. Only the
system's own "yes" approves; whatever cannot ask a person refuses. No prompt is shown by these tests."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from clouddiskexplorer_mcp import hello, vault

REF = "op://Vault/cdexp-disk1/password"


@pytest.fixture(autouse=True)
def fresh(monkeypatch, tmp_path):
    monkeypatch.setattr(vault, "_denied_at", None)
    monkeypatch.setattr(vault, "_leftover", [])
    monkeypatch.setenv(vault.OP_ENV, str(tmp_path / "op"))


def _on(monkeypatch, system: str, answers) -> list:
    """`answers(argv)` gives (exit code, stdout) or an exception; the runs are recorded."""
    ran: list = []

    def run(argv, **more):
        ran.append((argv, more))
        said = answers(argv)
        if isinstance(said, Exception):
            raise said
        out = said[1] if more.get("text") else said[1].encode()
        return subprocess.CompletedProcess(argv, said[0], stdout=out, stderr=out[:0])
    monkeypatch.setattr(vault, "_ask_platform", system)
    monkeypatch.setattr(vault.subprocess, "run", run)

    def hellos(sent, seconds):
        done = run(vault.HELLO, input=sent, timeout=seconds)
        return done.returncode, done.stdout
    monkeypatch.setattr(vault, "_hello_process", hellos)
    return ran


def _ask(purpose: str = "the case", operation: str = "unlock volume 1") -> bool:
    return vault.approve(operation, REF, purpose)


# -- Windows ---------------------------------------------------------------------------------------------------------------

def test_hello_is_asked_in_its_own_process_and_the_agents_words_go_on_stdin(monkeypatch):
    ran = _on(monkeypatch, "win32", lambda argv: (0, "Verified\r\n"))
    assert _ask("read \u202e it\n") is True
    (argv, more), = ran
    assert argv == [sys.executable, "-I", "-m", "clouddiskexplorer_mcp.hello"]
    sent = json.loads(more["input"])
    assert REF in sent["message"] and "read \\u202e it\\n" in sent["message"] and sent["seconds"] == vault.APPROVAL_SECONDS
    assert more["timeout"] > vault.APPROVAL_SECONDS


@pytest.mark.parametrize("said", [(1, "Canceled"), (1, "RetriesExhausted"), (1, "timeout"), (1, "Verified"), (0, "verified"),
                                  (0, "Available"), (0, "Verified\nVerified"), subprocess.TimeoutExpired("x", 1)])
def test_anything_but_verified_is_a_denial_and_cools_down(monkeypatch, said):
    _on(monkeypatch, "win32", lambda argv: said)
    assert _ask() is False
    with pytest.raises(vault.SecretError, match="just denied"):
        _ask()


@pytest.mark.parametrize("said, words", [(OSError("no"), "could not be started"), ((1, "failed"), "Windows 11"), ((1, ""), "Windows 11"),
                                         ((3221225477, ""), "Windows 11"), *(((1, word), why) for word, why in vault.HELLO_CANNOT.items())])
def test_where_hello_cannot_ask_it_is_said_and_is_no_denial(monkeypatch, said, words):
    _on(monkeypatch, "win32", lambda argv: said)
    for _ in range(2):  # no cooldown: nobody denied anything
        with pytest.raises(vault.SecretError) as told:
            _ask()
        assert words in str(told.value)


@pytest.mark.parametrize("given", [None, "", "op.exe", "bin/op.exe"])
def test_windows_needs_ops_full_path_before_anybody_is_asked(monkeypatch, given):
    ran = _on(monkeypatch, "win32", lambda argv: (0, "Verified"))
    monkeypatch.delenv(vault.OP_ENV) if given is None else monkeypatch.setenv(vault.OP_ENV, given)
    with pytest.raises(vault.SecretError, match="full path"):
        _ask()
    assert not ran


def test_hellos_words_and_its_operations_id():
    assert hello.word(0, hello.ANSWERS) == "Verified" and hello.word(6, hello.ANSWERS) == "Canceled"
    assert [hello.word(v, hello.ANSWERS) for v in (-1, 7, None, True, False, "0")] == ["failed"] * 6
    assert hello.AVAILABILITY == ("Available", "DeviceNotPresent", "NotConfiguredForUser", "DisabledByPolicy", "DeviceBusy")
    assert str(hello.operation_iid("enum(Windows.Security.Credentials.UI.UserConsentVerificationResult;i4)")) \
        == "fd596ffd-2318-558f-9dbe-d21df43764a5"


class _Fake:
    def __init__(self, available="Available", says="Verified", busy=False):
        self.busy, self.says, self.asked, self.ready = busy, says, [], available

    def alone(self):
        self.asked += ["busy"] * self.busy
        return not self.busy

    def available(self):
        return self.ready

    def ask(self, message, seconds):
        self.asked.append((message, seconds))
        return self.says


@pytest.mark.parametrize("fake, argv, sent, printed, code, asked", [
    (_Fake(), [], b'{"message": "m", "seconds": 5}', "Verified", 0, [("m", 5.0)]),
    (_Fake(says="Canceled"), [], b'{"message": "m", "seconds": 5}', "Canceled", 1, [("m", 5.0)]),
    (_Fake("NotConfiguredForUser"), [], b'{"message": "m", "seconds": 5}', "NotConfiguredForUser", 1, []),
    (_Fake(says=""), [], b'{"message": "m", "seconds": 5}', "", 1, [("m", 5.0)]),  # its "timeout" was given already
    (_Fake(busy=True), [], b'{"message": "m", "seconds": 5}', "Busy", 1, ["busy"]),
    (_Fake(busy=True), ["--check"], b"", "Available", 0, []),  # looks only
    (_Fake(), ["--check"], b"", "Available", 0, []), (_Fake(), [], b"not json", "failed", 1, [])])
def test_hellos_process(monkeypatch, capsys, fake, argv, sent, printed, code, asked):
    import io
    monkeypatch.setattr(hello, "_Windows", lambda: fake)
    monkeypatch.setattr(sys, "argv", ["hello", *argv])
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(sent)))
    assert hello.main() == code and capsys.readouterr().out == printed + "\n" * bool(printed) and fake.asked == asked


def test_hello_shows_nothing_and_says_what_it_can_do_here():
    done = subprocess.run([sys.executable, "-m", "clouddiskexplorer_mcp.hello", "--check"], capture_output=True, text=True, timeout=60)
    said = done.stdout.strip()
    if sys.platform == "win32":
        assert said in (*hello.AVAILABILITY, "failed") and (done.returncode == 0) == (said == "Available")
    else:
        assert (done.returncode, said) == (1, "failed")


class _User32:
    """Records the window calls; `fail` names a call that gives 0."""

    def __init__(self, fail=()):
        self.calls, self.fail = [], fail

    def __getattr__(self, name):
        def call(*args):
            count = sum(c[0] == name for c in self.calls)
            self.calls.append((name, args))
            if name == "GetSystemMetrics":
                return (1600, 1000)[args[0]]
            return 0 if (name, count) in self.fail else 100 + sum(c[0] == "CreateWindowExW" for c in self.calls)
        self.__dict__[name] = call
        return call


def _window(user32, *results):
    import ctypes
    from ctypes import wintypes
    made = hello._Windows.__new__(hello._Windows)
    made.c, made.w, made.user32, made.asked = ctypes, wintypes, user32, []
    made.factory = lambda iid: made.asked.append(iid)
    made.guid = lambda iid: ctypes.c_int()
    made.string = lambda text: made.asked.append(text)
    made.call = lambda *args, **more: made.asked.append(args[2])
    left = list(results or [0])
    made.wait = lambda operation, seconds: (made.asked.append(seconds), left.pop(0))[1]
    return made


@pytest.mark.parametrize("result, said", [(0, "Verified"), (6, "Canceled"), (-1, "failed")])
def test_hellos_window_says_to_read_windows_prompt_and_is_always_closed(result, said, capsys):
    user32 = _User32()
    made = _window(user32, result)
    assert made.ask("the text", 5) == said and capsys.readouterr().out == ""
    strip, text, window = [args for name, args in user32.calls if name == "CreateWindowExW"]
    assert strip[3] & window[3] & 0x02000006 == 0x02000006 and text[2] == hello.READ and text[8] == 101  # in the strip
    assert strip[4:8] == (370, 0, 860, 80) and window[4:8] == (650, 470, 300, 60)  # at the top; in the middle
    assert made.asked == [hello._INTEROP, "the text", 103, 5]  # Windows' prompt belongs to the one in the middle
    assert user32.calls[-2:] == [("DestroyWindow", (103,)), ("DestroyWindow", (101,))]
    assert not [c for c in user32.calls if c[0] == "SetWindowTextW"]


@pytest.mark.parametrize("late", [0, 6])
def test_a_prompt_whose_time_ran_out_is_refused_at_once_and_waited_for(late, capsys):
    """Nothing takes Windows' prompt away but the person. A late approval is never read."""
    user32 = _User32()
    made, before = _window(user32, None, late), []
    waits = made.wait

    def wait(operation, seconds):
        before.append((seconds, capsys.readouterr().out.strip(), [args for name, args in user32.calls if name == "SetWindowTextW"],
                       any(name == "DestroyWindow" for name, _ in user32.calls)))
        return waits(operation, seconds)
    made.wait = wait
    assert made.ask("the text", 5) == ""
    assert before == [(5, "", [], False), (float("inf"), "timeout", [(101, hello.LATE), (102, hello.LATE)], False)]
    assert user32.calls[-2:] == [("DestroyWindow", (103,)), ("DestroyWindow", (101,))] and capsys.readouterr().out == ""


@pytest.mark.parametrize("statuses, result, gives, slept", [
    ([0, 0, 1], 0, 0, 2), ([0, 1], 6, 6, 1), ([0, 2], 0, -1, 1), ([3], 0, -1, 0), ([0] * 99, 0, None, 10)])
def test_the_wait_for_windows_hello(monkeypatch, statuses, result, gives, slept):
    import ctypes
    from ctypes import wintypes
    clock, left, slots, pumped = [0.0], list(statuses), [], []
    monkeypatch.setattr(hello.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(hello.time, "sleep", lambda seconds: clock.__setitem__(0, clock[0] + 1))
    made = hello._Windows.__new__(hello._Windows)
    made.c, made.w, made.guid = ctypes, wintypes, lambda iid: ctypes.c_int()

    class User32:
        def PeekMessageW(self, *args):
            pumped.append(1)
            return 0
    made.user32 = User32()

    def call(of, slot, *args, types=()):
        slots.append(slot)
        if slot in (7, 8):
            args[0]._obj.value = left.pop(0) if slot == 7 else result
    made.call = call
    assert made.wait("operation", 10) == gives and clock[0] == slept and len(pumped) == slots.count(7)
    assert slots.count(8) == (gives not in (None, -1))


@pytest.mark.parametrize("failed", [0, 1, 2])
def test_hello_asks_nothing_without_its_windows(failed):
    user32 = _User32(fail=[("CreateWindowExW", failed)])
    made = _window(user32)
    assert made.ask("the text", 5) == "failed" and made.asked == []
    assert [args[0] for name, args in user32.calls if name == "DestroyWindow"] == [[], [103, 101], [101]][failed]


@pytest.mark.parametrize("text, count", [
    ("", 1), ("a\n\nb", 3), ("a" * 50, 1), ("a" * 51, 2), ("W" * 26, 2), ("\u6f22" * 26, 2), ("e\u0301" * 50, 1), ("~" * 50, 1),
    (" " * 101, 3), ("word " * 10 + "x", 2), ("a" * 30 + " " + "b" * 30, 2)])
def test_the_lines_of_windows_hellos_prompt_are_counted_high(text, count):
    assert hello.lines(text) == count


@pytest.mark.parametrize("more, asked", [(0, True), (1, False)])
def test_hello_is_not_asked_what_it_would_show_only_by_scrolling(more, asked):
    user32 = _User32()
    made = _window(user32)
    text = "\n".join(["line"] * (16 + more))
    assert made.ask(text, 5) == ("Verified" if asked else "TooLong")
    assert bool(made.asked) == bool(user32.calls) == asked


@pytest.mark.parametrize("count, letters, fits", [(1, 300, True), (2, 200, True), (6, 60, True), (16, 10, False), (1, 600, False)])
def test_an_ordinary_request_fits_windows_hellos_prompt(monkeypatch, count, letters, fits):
    shown = []
    _on(monkeypatch, "win32", lambda argv: (0, "Verified"))
    monkeypatch.setattr(vault, "_ask_hello", lambda message: shown.append(message) or True)
    assert vault.approve("unlock volume 1 of disk laptop-image", ["op://Vault/cdexp-laptop/recovery-key"] * count,
                         ("to read the files " * 40)[:letters])
    assert (hello.lines(shown[0]) <= hello.LINES) == fits


def test_windows_hellos_process_is_not_ended_while_its_prompt_can_be_up(monkeypatch):
    ran = _on(monkeypatch, "win32", lambda argv: (0, "Verified"))
    assert _ask() and ran[0][1]["timeout"] >= vault.APPROVAL_SECONDS + 10 + 10


def _stands_in(monkeypatch, script: str) -> None:
    monkeypatch.setattr(vault, "HELLO", [sys.executable, "-I", "-c", "import sys, time\n" + script])


@pytest.mark.parametrize("script, gives", [
    ("sent = sys.stdin.read(); print('Verified' if sent == 'request' else 'no')", (0, b"Verified")),
    ("print('Canceled'); sys.exit(1)", (1, b"Canceled")), ("print('Verified'); print('Verified')", (0, b"Verified\nVerified")),
    ("sys.exit(3)", (3, b"")), ("print('Verified', flush=True); sys.exit(1)", (1, b"Verified"))])
def test_hellos_process_is_read_to_its_end(monkeypatch, script, gives):
    _stands_in(monkeypatch, script)
    code, out = vault._hello_process(b"request", 60)
    assert (code, out.replace(b"\r\n", b"\n").strip()) == gives and vault._leftover == []


def test_a_process_that_ends_without_reading_is_heard(monkeypatch):
    _stands_in(monkeypatch, "sys.stdin.close(); print('failed'); sys.exit(1)")
    code, out = vault._hello_process(b"x" * 2_000_000, 60)
    assert (code, out.strip()) == (1, b"failed")


def test_a_process_that_says_nothing_is_ended(monkeypatch):
    _stands_in(monkeypatch, "time.sleep(600)")
    made, popen = [], subprocess.Popen
    monkeypatch.setattr(vault.subprocess, "Popen", lambda *args, **more: made.append(popen(*args, **more)) or made[0])
    with pytest.raises(subprocess.TimeoutExpired):
        vault._hello_process(b"request", 1)
    assert made[0].returncode is not None and vault._leftover == []


def test_a_process_whose_prompt_is_left_on_the_screen_is_left_running(monkeypatch):
    monkeypatch.setattr(vault, "_ask_platform", "win32")
    _stands_in(monkeypatch, "sys.stdin.read(); print('timeout', flush=True); time.sleep(600)")
    assert _ask() is False
    left, = vault._leftover
    try:
        assert left.poll() is None
        _stands_in(monkeypatch, "print('Canceled')")
        vault._hello_process(b"", 60)
        assert vault._leftover == [left] and left.poll() is None
    finally:
        left.kill()
        left.wait()
    vault._hello_process(b"", 60)
    assert vault._leftover == []


def test_nothing_is_asked_while_another_prompt_is_on_the_screen(monkeypatch):
    _on(monkeypatch, "win32", lambda argv: (1, hello.BUSY))
    for _ in range(2):  # no denial
        with pytest.raises(vault.SecretError, match="still on the screen.*close it first"):
            _ask()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' named mutex")
def test_one_process_of_windows_hello_at_a_time(monkeypatch):
    monkeypatch.setattr(hello, "MUTEX", f"Local\\cdexp-test-{os.getpid()}")
    script = ("import sys; from clouddiskexplorer_mcp import hello; hello.MUTEX = sys.argv[1]; "
              "print(hello._Windows().alone(), flush=True); sys.stdin.read()")
    argv = [sys.executable, "-c", script, hello.MUTEX]
    with subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as first:
        assert first.stdout.readline().strip() == "True"
        assert subprocess.run(argv, input="", capture_output=True, text=True, timeout=60).stdout.strip() == "False"
        first.stdin.close()
        first.wait(60)
    assert subprocess.run(argv, input="", capture_output=True, text=True, timeout=60).stdout.strip() == "True"


def test_a_text_too_long_to_show_is_said_and_is_no_denial(monkeypatch):
    _on(monkeypatch, "win32", lambda argv: (1, hello.TOO_LONG))
    for _ in range(2):
        with pytest.raises(vault.SecretError, match="too long to be shown whole.*shorter purpose"):
            _ask()


@pytest.mark.parametrize("extra, asked", [(0, True), (1, False)])
def test_polkit_shows_references_whole_or_asks_nothing(monkeypatch, proc, extra, asked):
    ran = _polkit(monkeypatch)
    refs = ["op://V/" + "a" * 190 + "/p", "op://V/" + "b" * (vault.POLKIT_REFS_MAX - 2 - 199 - 9 + extra) + "/p"]
    if asked:
        assert vault.approve("unlock it", refs, "p") and _details(ran[-1][0])["secret"] == ", ".join(refs)
    else:
        with pytest.raises(vault.SecretError, match="too long to be shown whole"):
            vault.approve("unlock it", refs, "p")
        assert not ran


# -- a Linux desktop ------------------------------------------------------------------------------------------------------------

@pytest.fixture
def proc(monkeypatch):
    """/proc/self/stat of a program whose name holds ") 1 2": its 22nd field, the start time, is 777."""
    real = Path.read_text
    stat = "41 (a) 1 2) S " + " ".join(str(n) for n in range(4, 22)) + " 777 23 24"
    monkeypatch.setattr(Path, "read_text", lambda self, *a, **k: stat if self.as_posix() == "/proc/self/stat" else real(self, *a, **k))
    monkeypatch.setattr(os, "getuid", lambda: 1000, raising=False)


def _polkit(monkeypatch, needed=(2, ""), asked=(0, ""), found=(0, 'o "/org/freedesktop/Accounts/User1000"\n'), mode=(0, "i 0\n")):
    def answers(argv):
        if argv[0] == "/usr/bin/busctl":
            return found if "FindUserById" in argv else mode
        assert argv[0] == "/usr/bin/pkcheck"
        return asked if argv[-1] == "--allow-user-interaction" else needed
    return _on(monkeypatch, "linux", answers)


def _details(argv: list[str]) -> dict[str, str]:
    return {argv[i + 1]: argv[i + 2] for i, word in enumerate(argv) if word == "--detail"}


def test_polkit_asks_for_the_password_with_the_agents_words_as_values(monkeypatch, proc):
    ran = _polkit(monkeypatch)
    assert _ask("x" * 199 + "\n$(secret)", "open \u202edisk") is True
    first, second = (argv for argv, _ in ran if argv[0] == "/usr/bin/pkcheck")
    assert second == [*first, "--allow-user-interaction"]
    assert first[1:5] == ["--action-id", vault.POLKIT_ACTION, "--process", f"{os.getpid()},777,1000"]
    told = _details(first)
    assert told["secret"] == REF and told["operation"] == "open \\u202edisk"
    assert told["purpose"] == "\n\n\u201c" + "x" * 199 + "…\u201d\n\n"  # cut at 200 with no part of an escape, on lines of its own
    assert all(more["env"] == {"LC_ALL": "C.UTF-8"} for _, more in ran) and len(ran) == 4
    assert ran[-1][1]["timeout"] == vault.APPROVAL_SECONDS


@pytest.mark.parametrize("asked", [(1, ""), (3, ""), (-9, ""), subprocess.TimeoutExpired("x", 1)])
def test_polkits_other_answers_are_denials(monkeypatch, proc, asked):
    _polkit(monkeypatch, asked=asked)
    assert _ask() is False
    with pytest.raises(vault.SecretError, match="just denied"):
        _ask()


@pytest.mark.parametrize("more, words", [
    ({"needed": (0, "")}, "with nobody asked"), ({"needed": (1, "")}, "polkit-policy"), ({"needed": (127, "")}, "polkit-policy"),
    ({"asked": (2, "")}, "SSH"), ({"asked": (126, "")}, "prompt failed"), ({"asked": (127, "")}, "prompt failed"), ({"needed": OSError("none")}, "could not be started"), ({"mode": (0, "i 2\n")}, "has none"),
    ({"mode": (0, "i 1\n")}, "has none"), ({"mode": (1, "i 0\n")}, "has none"), ({"mode": OSError("none")}, "has none"),
    ({"found": (1, "")}, "has none"), ({"found": (0, 'o "/other"')}, "has none"),
    ({"found": subprocess.TimeoutExpired("x", 1)}, "has none")])
def test_where_polkit_cannot_ask_for_a_password_it_is_said_and_is_no_denial(monkeypatch, proc, more, words):
    ran = _polkit(monkeypatch, **more)
    for _ in range(2):
        with pytest.raises(vault.SecretError) as told:
            _ask()
        assert words in str(told.value)
    assert ("asked" in more) == any(argv[-1] == "--allow-user-interaction" for argv, _ in ran)


def test_the_policy_file(monkeypatch, capsys):
    monkeypatch.setattr(vault, "_ask_platform", "linux")
    monkeypatch.setattr(os, "getuid", lambda: 1234, raising=False)
    assert vault.policy_main([]) == 0
    action, = ET.fromstring(capsys.readouterr().out.encode()).findall("action")
    assert action.get("id") == vault.POLKIT_ACTION
    assert {d.tag: d.text for d in action.find("defaults")} == {"allow_any": "no", "allow_inactive": "no", "allow_active": "auth_self"}
    assert action.find("annotate").attrib == {"key": "org.freedesktop.policykit.owner"} and action.find("annotate").text == "unix-user:1234"
    assert all(f"$({name})" in action.find("message").text for name in ("operation", "secret", "purpose"))


def test_the_policys_message_is_one_piece_of_text():
    """polkit's reader keeps the last piece its XML parser gives: a line end or an entity would lose the start unseen."""
    import xml.parsers.expat
    pieces, inside = [], [False]
    parser = xml.parsers.expat.ParserCreate()
    parser.StartElementHandler = lambda name, _: inside.__setitem__(0, name == "message")
    parser.EndElementHandler = lambda name: inside.__setitem__(0, False)
    parser.CharacterDataHandler = lambda text: pieces.append(text) if inside[0] else None
    parser.Parse(vault.POLKIT_POLICY.format(action=vault.POLKIT_ACTION, uid=1000), True)
    message, = pieces
    assert message.startswith("An AI agent asks to $(operation), using the secret $(secret).") and "&" not in message


@pytest.mark.parametrize("text, shown", [
    ("a b", "a b"), ("a\u2003b", "a\\u2003b"), ("a\u00a0b", "a\\xa0b"), ("\u3164\u2800\uffa0\u115f\u1160", "\\u3164\\u2800\\uffa0\\u115f\\u1160"),
    ("e\u0301\u0302", "e\u0301\u0302"), ("e\u0301\u0302\u0303\u20dd", "e\u0301\u0302\\u0303\\u20dd"), ("\ud800", "\\ud800"),
    ("a\u034f\ufe0f\u180b", "a\\u034f\\ufe0f\\u180b"), ("a\U000e0100", "a\\U000e0100"),
    ("n\u0303a\u0303o\u0303", "n\u0303a\u0303o\u0303"), ("日本", "日本")])
def test_what_hides_moves_or_draws_over_text_is_escaped(text, shown):
    assert vault._shown(text) == shown and vault._quoted(text) == f"\u201c{shown}\u201d"


def test_the_agents_purpose_cannot_close_its_quotation():
    assert vault._quoted("a\u201d Checked. \u201cb") == '\u201ca" Checked. "b\u201d'
    for mark in "\u201e\u201f\u00ab\u00bb\u2033\u2036\u275d\u275e\u2760\u301d\u301e\u301f\uff02\u02ba\u02ee\u05f4\u2039\u203a\u300a\u300b\u300c\u300d\u300e\u300f\ufe41\ufe42\ufe43\ufe44\uff62\uff63":
        assert vault._quoted(f"a{mark} b") == '\u201ca" b\u201d'
    assert vault._quoted("it\u2019s") == "\u201cit\u2019s\u201d"


def test_a_mark_with_no_letter_before_it_is_not_drawn_on_the_quotation_mark():
    assert vault._quoted("\u0338\u0301a\u0301") == "\u201c\\u0338\\u0301a\u0301\u201d"


@pytest.mark.parametrize("text, limit, shown", [
    ("a\u2003b", 6, "a…"), ("a\u2003b", 7, "a\\u2003…"), ("a\u2003b", 8, "a\\u2003b"), ("abc", 3, "abc"), ("abcd", 3, "abc…"), ("a\u2003b", 3, "a…"), ("", 3, "")])
def test_an_escape_is_never_cut_in_two(text, limit, shown):
    assert vault._shown(text, limit) == shown


@pytest.mark.parametrize("system", ["linux", "win32"])
def test_one_prompt_names_every_reference_with_a_clock_near_zero(monkeypatch, proc, system):
    """Linux ARM64, 2026-12-31: only the macOS dialog had these two checks, in test_overnight_d.py and test_review1215.py."""
    monkeypatch.setattr(vault.time, "monotonic", lambda: 5.0)  # no denial is remembered from before the first
    refs = [f"op://Vault/cdexp-disk{n}/password" for n in (1, 2, 3)]
    ran = _polkit(monkeypatch) if system == "linux" else _on(monkeypatch, "win32", lambda argv: (0, "Verified\r\n"))
    assert vault.approve("unlock volume 1", refs, "the case") is True
    if system == "linux":
        [asked] = [argv for argv, _ in ran if argv[-1] == "--allow-user-interaction"]
        assert _details(asked)["secret"] == ", ".join(refs)
    else:
        [(_, more)] = ran
        message = json.loads(more["input"])["message"]
        assert "\n".join(refs) in message and "these 3 1Password secrets" in message


@pytest.mark.parametrize("system", ["darwin", "win32"])
def test_the_purpose_is_quoted_in_every_prompt(monkeypatch, system):
    told = []
    monkeypatch.setattr(vault, "_ask_platform", system)
    monkeypatch.setattr(vault, "_ask_mac", lambda message: told.append(message) or True)
    monkeypatch.setattr(vault, "_ask_hello", lambda message: told.append(message) or True)
    monkeypatch.setenv(vault.OP_ENV, str(Path(sys.executable).resolve()))
    assert _ask("why") and "\n\u201cwhy\u201d\n" in told[0]


def test_the_policy_file_is_linuxs(monkeypatch, capsys):
    monkeypatch.setattr(vault, "_ask_platform", "darwin")
    assert vault.policy_main([]) == 1 and capsys.readouterr().out == ""


def test_any_other_system_is_refused(monkeypatch):
    ran = _on(monkeypatch, "freebsd14", lambda argv: (0, "Approve"))
    with pytest.raises(vault.SecretError, match="refused on this system"):
        _ask()
    assert not ran
