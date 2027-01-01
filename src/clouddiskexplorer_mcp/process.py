"""Run `cdexp gui --no-browser --port 0` as a child process and hold its session token.

The token is printed once on the child's stdout, in the URL fragment. It stays in this object only:
never in a log line, an exception message, a repr, or a tool result (SECURITY.md, "The local GUI
server"). The child's stdout is a pipe, never ours: on stdio transport our stdout is the MCP channel.
"""

from __future__ import annotations

import os
import queue
import re
import shutil
import signal
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Callable

from .jobnumbers import STATE_ENV, NumbersError

STARTUP_SECONDS = 30.0
ENDING_POLL = 0.1  # seconds between looks at whether this server ends, while a start is under way
STOPPING = "the MCP server is stopping: cdexp gui is not started again"
_URL_LINE = re.compile(r"running at (http://127\.0\.0\.1:(\d+))/#token=([A-Za-z0-9_-]+)")


class CdexpStartError(RuntimeError):
    pass


def find_cdexp() -> str:
    """$CDEXP_MCP_CDEXP, else `cdexp` on PATH."""
    configured = os.environ.get("CDEXP_MCP_CDEXP")
    if configured:
        path = Path(configured).expanduser()
        if not path.is_file() or not os.access(path, os.X_OK):
            raise CdexpStartError(f"CDEXP_MCP_CDEXP is not an executable file: {path}")
        return str(path)
    found = shutil.which("cdexp")
    if not found:
        raise CdexpStartError("cdexp not found: set CDEXP_MCP_CDEXP to the cdexp executable, or put it on PATH")
    return found


def exits_on_stdin_eof(executable: str, ending: Callable[[], bool] = lambda: False,
                       env: dict[str, str] | None = None) -> bool:
    """Whether this cdexp has `gui --exit-on-stdin-eof` (cdexp ff519d1 and later). CdexpStartError where it gave no
    whole answer, which says nothing of it: taken for an older cdexp, the gui would outlive this process. Given up once
    `ending` says that this server ends. env: the settings that the gui will have, so that it is asked of the same cdexp."""
    # Into a file, not a pipe: behind a wrapper script the timeout ends the wrapper alone, and reading a pipe to its
    # end then waits, without a limit, for the program behind it (subprocess.run does so on Windows).
    with tempfile.TemporaryFile() as answer:
        try:
            proc = subprocess.Popen([executable, "gui", "--help"], stdin=subprocess.DEVNULL, stdout=answer,
                                    stderr=subprocess.DEVNULL, env=env)
        except OSError as exc:
            raise _cannot_run(executable, exc) from None
        deadline = time.monotonic() + STARTUP_SECONDS
        while True:
            try:
                code = proc.wait(timeout=ENDING_POLL)
                break
            except subprocess.TimeoutExpired:
                if not ending() and time.monotonic() < deadline:
                    continue
            proc.kill()
            proc.wait()
            raise CdexpStartError(STOPPING if ending() else f"cdexp gui --help did not answer within "
                                  f"{STARTUP_SECONDS:.0f} s; the next call tries again")
        if code:
            raise CdexpStartError(f"cdexp gui --help exited with status {code}; the next call tries again")
        answer.seek(0)
        return b"--exit-on-stdin-eof" in answer.read()


def _cannot_run(executable: str, exc: OSError) -> CdexpStartError:
    # os.access says every file is executable on Windows: only a start finds out.
    return CdexpStartError(f"the system cannot run {executable}: {exc.strerror or type(exc).__name__}")


class CdexpServer:
    """One `cdexp gui` process, started on first use and restarted if it has exited.

    `generation` counts the starts. Job IDs restart at 1 in each process, so callers tag them with it
    to tell a job of this process from a same-numbered one of an earlier process. main() has the numbers reserved
    (`numbers`), so that a job ID kept from another server names no job of this one.
    """

    def __init__(self, executable: str | None = None, env: dict[str, str] | None = None,
                 watch_parent: bool | None = None):
        """watch_parent: use --exit-on-stdin-eof; None asks the cdexp in use whether it has it."""
        self._executable = executable
        self._env = env
        self._lock = threading.Lock()
        self._proc: subprocess.Popen[str] | None = None
        self._base_url = ""
        self._token = ""
        self._watches_parent = watch_parent
        self.generation = 0
        self.started_at: float | None = None  # time.monotonic() when the running one had started
        self.numbers: Callable[[], tuple[int, int]] | None = None  # reserves a block of generations: (start, end)
        self.last_generation: int | None = None  # the end of the block: the numbers past it can be another server's
        self.starting = False  # a cdexp gui is being started, by another thread's call of connection()
        self.closing = False  # set as the MCP server ends: no cdexp gui is started from then on

    def __repr__(self) -> str:
        state = "running" if self.running else "stopped"
        return f"<CdexpServer {state} {self._base_url or '-'}>"

    @property
    def watches_parent(self) -> bool:
        """Whether the cdexp gui stops by itself when this process dies (known once it has started)."""
        return bool(self._watches_parent)

    @property
    def running(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def connection(self) -> tuple[str, str, int]:
        """(base URL, token, generation), starting the server if needed. Blocking."""
        with self._lock:
            if not self.running:
                if self.closing:
                    raise CdexpStartError(STOPPING)
                self.starting = True
                try:
                    self._start()
                    self.started_at = time.monotonic()
                finally:
                    self.starting = False
            return self._base_url, self._token, self.generation

    def _start(self) -> None:
        if self.numbers is not None and (self.last_generation is None or self.generation >= self.last_generation):
            try:
                self.generation, self.last_generation = self.numbers()
            except NumbersError as exc:
                raise CdexpStartError(f"cdexp is not started: {exc}. Without it, a job of another server could be taken for one "
                                      f"of this one. A person can name another folder for it in {STATE_ENV}") from None
        executable = self._executable or find_cdexp()
        if self._watches_parent is None:
            self._watches_parent = exits_on_stdin_eof(executable, lambda: self.closing, self._env)
        # With --exit-on-stdin-eof, cdexp's stdin is a pipe whose write end only this process holds and never
        # writes to: when this process ends, however it ends (SIGKILL included), the pipe closes and cdexp
        # stops and cleans up. Older cdexp has no such option; signals and the lifespan then stop it.
        command = [executable, "gui", "--no-browser", "--port", "0"]
        if self._watches_parent:
            command.append("--exit-on-stdin-eof")
        try:
            proc = subprocess.Popen(
                command,
                stdin=subprocess.PIPE if self._watches_parent else subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                # Inherit file descriptor 2, the MCP client's log: cdexp scrubs its own error lines, but a job's
                # unexpected exception is printed as a raw traceback (reported upstream). Not `sys.stderr`:
                # a host may have replaced it with an object that has no file descriptor (io.UnsupportedOperation).
                stderr=None,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=self._env,
            )
        except OSError as exc:
            raise _cannot_run(executable, exc) from None
        lines: queue.Queue[str | None] = queue.Queue()
        started = threading.Event()

        def pump() -> None:
            # Hand over lines until the URL is found, then only drain, so the child never blocks on a full
            # pipe. Nothing read here is printed.
            assert proc.stdout is not None
            for line in proc.stdout:
                if not started.is_set():
                    lines.put(line)
            lines.put(None)

        threading.Thread(target=pump, name="cdexp-gui-stdout", daemon=True).start()
        deadline = time.monotonic() + STARTUP_SECONDS
        while True:
            try:
                line = lines.get(timeout=min(ENDING_POLL, max(0.0, deadline - time.monotonic())))
            except queue.Empty:
                line = ""
            if line is None:
                code = proc.wait()
                raise CdexpStartError(f"cdexp gui exited with status {code} before it was ready")
            match = _URL_LINE.search(line)
            if match:
                break
            if self.closing or time.monotonic() >= deadline:  # stop() waits for this start's lock
                _close_stdin(proc)  # behind a wrapper script, kill ends the wrapper alone: cdexp stops by its stdin
                proc.kill()
                proc.wait()
                raise CdexpStartError(STOPPING if self.closing else
                                      f"cdexp gui printed no session URL within {STARTUP_SECONDS:.0f} s")
        started.set()
        self._proc = proc
        self._base_url, self._token = match.group(1), match.group(3)
        self.generation += 1

    def stop(self) -> None:
        with self._lock:
            proc, self._proc = self._proc, None
            self._token = ""
            _end(proc)

    def stop_from_signal(self) -> None:
        """stop() for a signal handler: takes no lock, which the interrupted code might hold."""
        self.closing = True
        _end(self._proc)


def _end(proc: subprocess.Popen[str] | None) -> None:
    if proc is None:
        return
    try:
        _signalled(proc)
    finally:
        # Behind a wrapper script the signals end the wrapper alone, and cdexp waited on for its stdin to close: until this
        # process ended (seen on macOS, 2026-12-23). After them, so that a cdexp started directly has one stop, not two. On
        # Windows that was the first step already.
        try:
            if os.name != "nt":
                _close_stdin(proc)
        except (ValueError, OSError):
            pass


def _signalled(proc: subprocess.Popen[str]) -> None:
    # SIGINT first: cdexp catches KeyboardInterrupt, and its finally block closes the disks, ends the
    # analyses and removes their result files. SIGTERM would skip that. Windows has no SIGINT for a child
    # (Popen.send_signal takes only SIGTERM and the console events, and raises ValueError otherwise), so
    # there the first step closes cdexp's stdin: with --exit-on-stdin-eof it then cleans up and exits.
    first = _close_stdin if os.name == "nt" else (lambda p: p.send_signal(signal.SIGINT))
    for send in (first, subprocess.Popen.terminate, subprocess.Popen.kill):
        try:
            send(proc)
        except (ValueError, OSError):  # a step this platform refuses, or a child that has just gone
            continue
        try:
            proc.wait(timeout=5)
            return
        except subprocess.TimeoutExpired:
            continue


def _close_stdin(proc: subprocess.Popen[str]) -> None:
    """End cdexp's stdin: a child started with --exit-on-stdin-eof stops as it would on SIGINT."""
    if proc.stdin is not None:
        proc.stdin.close()
