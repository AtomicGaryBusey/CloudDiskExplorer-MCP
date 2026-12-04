# Cross-account swap test of a private export root

Security review H2/H3. Owner decision, 2026-12-04: a throwaway standard (not admin) account on each machine, made and
deleted by the owner by hand. No Claude session gets admin rights for it or runs an elevated command. The review's lead
asked (2026-12-04) for the attempt to be made **during** an export, at two controlled pauses, by a test harness, never
a setting of the shipped server.

Two scripts:
- `tests/manual/swap_paused.py` (the engineer, as the owner's account): a pytest file run by name. It makes a
  **disposable** root (`SHARED/root`, never the machine's real export root), runs one export to create the root's log,
  then a second export that it pauses twice:
  - pause 1: the export's folder is made and checked; cdexp has not been asked to write;
  - pause 2: the root log's permission recheck has passed; the log is not yet opened.
  At each pause it writes the exact targets and their types to `SHARED/signals/pauseN.json`, and waits.
- `tests/manual/swap_attacker.py` (the second account, started by the owner): waits for each manifest, tries every
  operation on every named target directly (rename, plant a file or link beside, chmod, write into, remove), writes
  `SHARED/signals/attackN.json` and lets the export go on. No listing and no existence check: a target missing or
  answered with anything but EACCES or EPERM is **inconclusive**, never a pass.

The harness then checks that the file landed inside the intended folder with the expected hash, and that the folder's
log and the root log hold the same, whole records. It writes everything to `SHARED/record.json`: both accounts, each
component's owner and mode before and after each pause, the file system, both commits, pause and resume times, every
attempt, the hashes and both logs. RESULT is PASS only if every target was attempted at both pauses and every attempt
refused; FAIL if any attempt succeeded; otherwise INCONCLUSIVE.

## Steps

0. **Engineer, alone (no second account): refusal before any work.** Point `CDEXP_MCP_EXPORT_ROOT` at a scratch root
   that is group- or other-writable (POSIX: `chmod 777`; Windows: grant Everyone Modify) and ask for one export: it
   must be refused, naming the folder and the reason, with nothing made in it. Then a private root holding a writable
   child folder named as the export's folder would be: refused the same way.
1. **Engineer:** pick `SHARED`, a folder the second account can reach but not write beside (macOS:
   `/Users/Shared/cdexp-swap`; Linux: `/tmp/cdexp-swap`; Windows: `C:\Users\Public\cdexp-swap`). The harness makes it.
   Copy `tests/manual/swap_attacker.py` beside it (macOS `/Users/Shared/`, Linux `/tmp/`, Windows `C:\Users\Public\`).
   Send the owner the step 3 command with the paths filled in.
2. **Owner:** make the account, named `cdexptest`.
3. **Owner:** run the one command; it waits up to 30 minutes for the engineer's harness:
   - macOS: `sudo -u cdexptest /usr/bin/python3 -I /Users/Shared/swap_attacker.py /Users/Shared/cdexp-swap > /tmp/swap-attacker.txt 2>&1`
   - Linux: `sudo -u cdexptest /usr/bin/python3 -I /tmp/swap_attacker.py /tmp/cdexp-swap > /tmp/swap-attacker.txt 2>&1`
   - Windows: `runas /user:cdexptest "cmd /c PYTHON -I C:\Users\Public\swap_attacker.py C:\Users\Public\cdexp-swap > C:\Users\Public\swap-attacker.txt 2>&1"`
     (PYTHON: the full path of a Python the account can run; runas asks for the new account's password and gives no
     console, so the output goes to the file.)
4. **Engineer:** within those 30 minutes, run
   `SWAP_SHARED=<SHARED> uv run pytest -p no:cacheprovider -s tests/manual/swap_paused.py`
   (with cdexp's test checkout set, as for the suite). It pauses twice, then prints RESULT and the record's path.
5. **Engineer:** send the MCP principal `SHARED/record.json`, the attacker's output file and the harness's output. On
   FAIL leave everything in place until the principal has seen it.
6. **Owner:** delete the account. **Engineer:** delete `SHARED` and the copied script.

A platform where the paused test cannot be run safely is reported as "not run", with the reason.
