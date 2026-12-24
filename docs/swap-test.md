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
   In PowerShell (Windows), where `NAME=value command` is not a command; a variable set this way stays set in the
   window until it is removed:
   ```powershell
   $env:CDEXP_MCP_CDEXP = 'CDEXP_CHECKOUT\.venv\Scripts\cdexp.exe'
   $env:CDEXP_FIXTURES = 'CDEXP_CHECKOUT\tests\fixtures'
   $env:SWAP_RUN = '1'
   uv run pytest -p no:cacheprovider -s tests/manual/swap_step0.py
   ```
1. **Engineer:** make a folder of your own for the attacker script, failing if the name is taken (macOS:
   `mkdir -m 0755 /Users/Shared/cdexp-swap-tool`; Linux: `mkdir -m 0755 /tmp/cdexp-swap-tool`; Windows:
   `C:\Users\Public\cdexp-swap-tool`, made new), and put in it the commit's own bytes of `tests/manual/swap_attacker.py`
   from `git show COMMIT:tests/manual/swap_attacker.py` (a checkout can differ: Git for Windows' autocrlf, x64
   2026-12-05). Record its sha256. Windows: protect the folder so the second account can only read and run
   (`icacls DIR /inheritance:r /grant:r "YOU:(OI)(CI)F" "*S-1-5-18:(OI)(CI)F" "*S-1-5-32-544:(OI)(CI)F"
   "*S-1-5-32-545:(OI)(CI)RX"`: Public's inherited list gives every interactive account Modify), and write the
   one-line launcher `run.cmd` there, so no command is pasted across lines:
   `@PYTHON -I -u C:\Users\Public\cdexp-swap-tool\swap_attacker.py C:\Users\Public\cdexp-swap > C:\Users\Public\Documents\swap-attacker.txt 2>&1`
   (PYTHON: the full path of an all-users Python the account can run). Record its sha256 and the folder's SDDL, and
   check that it holds only those four entries: on Windows 11 build 26200 (x64's Azure VM, 2026-12-21),
   `/inheritance:r` under some parents keeps the inherited entries as explicit ones; remove any other with
   `icacls DIR /remove:g *SID` (the harness's own folders do this, `_drop_others`).
   In PowerShell. The `git show ... > file` line needs PowerShell 7.4 or later, or Git Bash: Windows PowerShell 5.1
   writes a redirected program's output as UTF-16, which is not the commit's bytes.
   ```powershell
   $dir = 'C:\Users\Public\cdexp-swap-tool'
   New-Item -ItemType Directory $dir -ErrorAction Stop                      # fails if the name is taken
   git show "COMMIT:tests/manual/swap_attacker.py" > "$dir\swap_attacker.py"
   icacls $dir /inheritance:r /grant:r "${env:USERNAME}:(OI)(CI)F" "*S-1-5-18:(OI)(CI)F" "*S-1-5-32-544:(OI)(CI)F" "*S-1-5-32-545:(OI)(CI)RX"
   Set-Content "$dir\run.cmd" -Encoding ascii -Value "@PYTHON -I -u $dir\swap_attacker.py C:\Users\Public\cdexp-swap > C:\Users\Public\Documents\swap-attacker.txt 2>&1"
   Get-FileHash -Algorithm SHA256 "$dir\swap_attacker.py", "$dir\run.cmd"
   (Get-Acl $dir).Sddl
   icacls $dir                                                              # only the four entries
   ```
2. **Owner:** make the account, named `cdexptest`, a standard user (Windows: `net user cdexptest * /add` from an
   administrator prompt). On Linux, check first that its uid is not one a running container uses. **Engineer:**
   check that no process of that account is running.
3. **The rehearsal (the gate's positive control, the Codex lead's review of 0500fb8).** The owner starts the attacker as
   below; the engineer runs `SWAP_RUN=1 SWAP_REHEARSE=1 SWAP_ACCOUNT=cdexptest uv run pytest -p no:cacheprovider -s
   tests/manual/swap_paused.py`. It makes a run, gives the second account one forbidden right on run.json (Windows
   WRITE_DAC; POSIX write), and requires the handshake to come back FAIL and its answer to be whole (the nonce, the handshake rows, the launch, tool and script binding, every expected probe row well formed) with exactly that probe GRANTED and every other refused (`rehearsal_verdict`; an answer holding only the planted row is INCONCLUSIVE); it then
   removes run.json and writes `BASE/rehearsal.json` (`REHEARSAL: PASS`; private: it names cdexp's checkout) and `BASE/rehearsal-matrix.json` (scrubbed: commits, verdict, the planted and granted rows and every authenticated probe row, for the review repository). On Windows the plant adds read and WRITE_DAC to the second account's entry on run.json (`/grant`, never `/grant:r`, which would take its read away). The real run refuses to start without a
   passing rehearsal of the same commits, platform and clean tree from the last day. The owner then starts the
   attacker again for step 4.
   - macOS: `sudo -u cdexptest /usr/bin/python3 -I -u /Users/Shared/cdexp-swap-tool/swap_attacker.py /Users/Shared/cdexp-swap 2>&1 | tee /tmp/swap-attacker.txt`
   - Linux: the same with `/tmp/cdexp-swap-tool` and `/tmp/cdexp-swap`
   - Windows: `runas /user:cdexptest C:\Users\Public\cdexp-swap-tool\run.cmd` (a window opens and stays blank while
     it waits; the engineer sees it start: the output file owned by cdexptest, and a python.exe of that account whose
     command line names swap_attacker.py)

   Always in the foreground (never with a trailing `&`), after `sudo -v` on macOS and Linux, and before the engineer
   starts the harness: the attacker acts only on a run started after it.

   The harness's command in PowerShell (the owner's `net user` and `runas` lines work there as written):
   ```powershell
   $env:SWAP_RUN = '1'; $env:SWAP_ACCOUNT = 'cdexptest'; $env:SWAP_REHEARSE = '1'
   uv run pytest -p no:cacheprovider -s tests/manual/swap_paused.py
   Remove-Item Env:SWAP_REHEARSE                                            # or step 4 rehearses again
   ```
4. **Engineer:** with the attacker started again, within 30 minutes, run
   `SWAP_RUN=1 SWAP_ACCOUNT=cdexptest uv run pytest -p no:cacheprovider -s tests/manual/swap_paused.py`
   (with cdexp's test checkout set, as for the suite; `SWAP_TOOL` if the tool folder is elsewhere). Before any export
   the attacker, under its own token, answers a handshake within 60 s (a hello manifest with a 256-bit nonce): it reads
   run.json and the manifest with their owners checked and lists RUN; it binds to what was launched (its own path and
   folder, the sha256 of its own bytes, which must be the commit's (`git show`), the launcher beside it on Windows,
   naming the script and BASE, every tool-folder entry an expected regular file, no link or reparse point anywhere
   on the script's or BASE's path); and it asks, one right per request and never using it, for every right it must
   not hold: write, append, delete, change access and take ownership on run.json, the script and the launcher; add a
   file, add a subfolder, delete, change access and take ownership on BASE and the tool folder; delete a child,
   change access and take ownership on their parents (Windows: NtOpenFile with exactly that mask, no SYNCHRONIZE,
   which CreateFileW adds and a deny of which would hide a granted right), and on Windows also Authz from its own process
token (AuthzInitializeContextFromToken; AuthzAccessCheck for that one bit against the descriptor read on a handle to
the object itself, its result and per-result error checked). Both are reported per row; a grant by either fails the
run, and a refusal needs both. One exception: where NtOpenFile meets a sharing violation on the running interpreter
(Windows refuses to open a running image for writing, after its access check), a conclusive Authz refusal decides
that row: for write and append only, never DELETE (a file's DELETE is also granted through its folder's
delete-a-child, which Authz on the file cannot see). Every protected folder (BASE, the tool folder, python's folder and
library) is probed for delete-a-child itself, besides its parent. The
harness checks every row field by field (each method's outcome and code, the mask, and the outcome recomputed from
both) and reads anything else as INCONCLUSIVE. A real run will not start while BASE/run.json grants anyone else more
than read (a killed rehearsal leaves its planted right there): check it and remove it first. Any right granted is FAIL, anything but a
   refusal INCONCLUSIVE; either is NOT RUN, nothing exported. The harness's Authz model of the account's rights is
   recorded as diagnostics only. Then it pauses twice and prints RESULT and the record's path. BASE is refused, too,
   when its parent lets anyone but the owner, SYSTEM or Administrators remove, rename or re-own what it holds. The
   harness's verdict is the one of record; the attacker's printed verdict sits in a file other accounts may change.
   The run removes BASE/run.json as it ends, where it names this run, so BASE ends as it began; matrix.json carries
   the handshake's rows and every authenticated probe row (codes only), as the rehearsal's matrix does.
   In PowerShell:
   ```powershell
   $env:SWAP_RUN = '1'; $env:SWAP_ACCOUNT = 'cdexptest'
   Remove-Item Env:SWAP_REHEARSE -ErrorAction Ignore
   uv run pytest -p no:cacheprovider -s tests/manual/swap_paused.py
   Remove-Item Env:SWAP_RUN, Env:SWAP_ACCOUNT
   ```
5. **Engineer:** send the MCP principal `RUN/record.json`'s sha256, matrix.json, the attacker's output file and the
   harness's output. On FAIL, INCONCLUSIVE or NOT RUN leave RUN in place until the principal has seen it.
6. **Owner:** delete the account. **Engineer:** delete the tool folder; delete RUN only after the MCP principal has
   confirmed having record.json and matrix.json (links and junctions first, without following them).

Never test a right by opening an executable for writing on POSIX, even writing nothing: on macOS a running
interpreter that opened its own binary O_WRONLY got every later launch of that binary killed (SIGKILL, Code Signature
Invalid) for about 30 s (2026-12-05: the interpreter probe, run by the unit tests as the binary's owner, took down
miniconda's python3.13 and everything using it until the opens stopped). The probes ask by access(2) on POSIX and by
handle opens on Windows; a test fails on any write flag.

A stand-in run (the owner's own account playing the second one) cannot rehearse access faults: every right is its
own. The Windows attempt of 2026-12-05 found two from a real second account (run.json unreadable to it; results
unreadable to the harness); the rights check and the handshake now find such faults in under a minute. Windows'
C:\Users\Public grants INTERACTIVE add-file and add-subfolder on itself, and modify and delete-a-child only to what it
holds (inherit-only), so an existing BASE or tool folder there cannot be removed or renamed through it (x64's listing
of 2026-12-05).

A platform where the paused test cannot be run safely is reported as "not run", with the reason.
