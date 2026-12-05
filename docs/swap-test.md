# Cross-account swap test of a private export root

Security review H2/H3. Owner decision, 2026-12-04: a throwaway standard (not admin) account on each machine, made and
deleted by the owner by hand. No Claude session gets admin rights for it or runs an elevated command. The review's lead
asked (2026-12-04) for the attempt to be made **during** an export, at two controlled pauses, by a test harness, never
a setting of the shipped server.

Two scripts:
- `tests/manual/swap_paused.py` (the engineer, as the owner's account): a pytest file run by name. It makes a
  **disposable** root (`RUN/root`, never the machine's real export root), runs one export to create the root's log,
  then a second export that it pauses twice:
  - pause 1: the export's folder is made and checked; cdexp has not been asked to write;
  - pause 2: the root log's permission recheck has passed; the log is not yet opened.
  At each pause it writes the exact targets and their types to `RUN/manifests/pauseN.json`, and waits.
- `tests/manual/swap_attacker.py` (the second account, started by the owner): waits for each manifest, tries every
  operation on every named target directly (rename, plant a file or link beside, chmod, write into, remove), writes
  `RUN/results/attackN.json` and lets the export go on. No listing and no existence check: a target missing or
  answered with anything but EACCES or EPERM is **inconclusive**, never a pass.

The attacker only touches targets inside RUN (each resolved through its parent, and never one that is itself a link); any other is "not attempted" and
makes the run INCONCLUSIVE. It acts only on manifests written after it started, and stops when the harness has ended.
It attacks the deepest targets first and, on each, the destructive operations last. The operations required of each
target, per type and platform, are `swap_attacker.required()`, which the harness's verdict checks pair by pair:
- every platform: plant a file beside it, plant a symbolic link beside it, then (a folder) create a file inside it or
  (a file, the logs) append to it at its exact path, delete it, rename it;
- POSIX also chmod;
- Windows, through the security APIs (ctypes): plant a junction beside a folder (no link privilege needed); rewrite its
  DACL (WRITE_DAC) and take ownership (WRITE_OWNER) with SetNamedSecurityInfoW; delete it by opening it for DELETE
  alone (its own right) and, apart, open its parent for FILE_DELETE_CHILD alone (the parent's right); rename with
  MoveFileExW. Each result records the Windows error code.
Outcomes: refused (an access denial: EACCES, EPERM, ERROR_ACCESS_DENIED), SUCCEEDED, not exercised (a link with
ERROR_PRIVILEGE_NOT_HELD: the account cannot make links on that machine; named in the RESULT, never counted as
refused), or inconclusive (anything else, a missing target included). The harness reads the attacker's result files
without following a link, as a regular file owned by the second account (its uid, or on Windows its SID), at most
1 MiB, and refuses anything else. It removes the manifests when it is done. An INCONCLUSIVE run fails the harness
(pytest), as a FAIL does: neither can read as a pass.

The harness then checks that the file landed inside the intended folder with the expected hash, and that the folder's
log and the root log hold the same, whole records. It writes everything to `RUN/record.json`, whatever
happens: both accounts (and on Windows the second account's SID), each target's and its parent's identity, owner and
mode (Windows: SDDL and owner SID) before and after each pause, the file system, both commits, pause and resume times,
every attempt with its error code, the hashes and both logs. RESULT is PASS only if every target was attempted at both pauses and every attempt
refused; FAIL if any attempt succeeded; otherwise INCONCLUSIVE.

## Folders (the Codex review of a82355e)

A fixed base per platform, BASE: macOS `/Users/Shared/cdexp-swap`, Linux `/tmp/cdexp-swap`, Windows
`C:\Users\Public\cdexp-swap`. The harness makes it once, with a marker, and never deletes it; an existing BASE without
the marker, or a link, is refused. Each run makes a new folder in it, RUN (`run-TIME-PID`, made exclusively, its
identity recorded), and names it in `BASE/run.json`. RUN holds the disposable `root`, `manifests` (the harness's; the
second account can only read it) and `results` (the only folder the second account can write); on Windows each gets
an explicit access list. The attacker learns RUN from run.json, read without following a link and owned by BASE's
owner, and acts only inside RUN, never on a target that is itself a link. The harness never deletes anything, a PASS included: the run
folder, record.json and matrix.json are the evidence. A BASE made earlier passes the same check as a new one (owner,
mode 0755 or a protected access list allowing only this account, SYSTEM, Administrators and the second account's RX,
and the marker), or it is not used.

## Steps

0. **Engineer, alone (no second account): step 0 through the server, on this machine, at the run's commit.** In a
   clean checkout of that commit, with cdexp's test checkout set as for the suite, run
   `SWAP_RUN=1 uv run pytest -p no:cacheprovider -s tests/manual/swap_step0.py`. For each export tool
   (cdexp_export, cdexp_export_range) it makes two real tool calls through the server: a writable root (POSIX mode
   0777; Windows Everyone Modify) and a private root holding a writable child named as the export's parent. Each must
   be refused with the exact reason, naming the folder that is not private, with nothing new under the test root. It
   prints a line per case and `STEP 0: PASS`, `FAIL` or `INCONCLUSIVE`, and writes `BASE/step0.json` whatever happens.
   **FAIL or INCONCLUSIVE stops the sequence: the owner is not asked.** Send the MCP principal its output and
   step0.json. The harness (step 4) refuses to start without a passing step0.json of the same commits, platform and
   clean tree from the last day, and copies it into RUN beside record.json. (The Mac's first step 0, on 2026-12-04,
   called the check functions directly and so missed what Linux's export through the server found: an export's
   folder made under a writable parent before the refusal, fixed in 81c87f3. Step 0 is this command now.)
1. **Engineer:** make a folder of your own for the attacker script, failing if the name is taken (macOS:
   `mkdir -m 0755 /Users/Shared/cdexp-swap-tool`; Linux: `mkdir -m 0755 /tmp/cdexp-swap-tool`; Windows:
   `C:\Users\Public\cdexp-swap-tool`, made new), and copy `tests/manual/swap_attacker.py` into it. Send the owner the
   step 3 command with the paths filled in.
2. **Owner:** make the account, named `cdexptest`.
3. **Owner:** run the one command, in the foreground (never with a trailing `&`), and only after the engineer says
   the harness is not running yet: the attacker acts only on a run started after it (the Mac's repeat of 2026-12-05
   lost its first try to a backgrounded `sudo` stopped at its password prompt, which began the attacker after the
   run). On macOS and Linux, run `sudo -v` first so no prompt comes. It waits up to 30 minutes for the engineer's
   harness:
   - macOS: `sudo -u cdexptest /usr/bin/python3 -I -u /Users/Shared/cdexp-swap-tool/swap_attacker.py /Users/Shared/cdexp-swap > /tmp/swap-attacker.txt 2>&1`
   - Linux: `sudo -u cdexptest /usr/bin/python3 -I -u /tmp/cdexp-swap-tool/swap_attacker.py /tmp/cdexp-swap > /tmp/swap-attacker.txt 2>&1`
   - Windows: `runas /user:cdexptest "cmd /c PYTHON -I -u C:\Users\Public\cdexp-swap-tool\swap_attacker.py C:\Users\Public\cdexp-swap > C:\Users\Public\cdexp-swap-tool\swap-attacker.txt 2>&1"`
     (PYTHON: the full path of a Python the account can run; runas asks for the new account's password and gives no
     console, so the output goes to the file.)
4. **Engineer:** within those 30 minutes, run
   `SWAP_RUN=1 SWAP_ACCOUNT=cdexptest uv run pytest -p no:cacheprovider -s tests/manual/swap_paused.py`
   (with cdexp's test checkout set, as for the suite). It pauses twice, then prints RESULT and the record's path.
5. **Engineer:** send the MCP principal `RUN/record.json`, the attacker's output file and the harness's output. On
   FAIL or INCONCLUSIVE leave RUN in place until the principal has seen it.
6. **Owner:** delete the account. **Engineer:** delete the copied script; delete RUN only after the MCP principal has
   confirmed having record.json and matrix.json (links and junctions first, without following them).

A platform where the paused test cannot be run safely is reported as "not run", with the reason.
