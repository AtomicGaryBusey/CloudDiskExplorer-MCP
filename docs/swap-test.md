# Cross-account swap test of a private export root

Security review H2/H3. Owner decision, 2026-12-04: a throwaway standard (not admin) account on each machine, made
and deleted by the owner by hand. No Claude session gets admin rights for it or runs an elevated command.

Who does what: the platform engineer prepares (steps 1-2) and reads the result (step 5); the **owner** runs one
command as the second account (step 4). The second account's actions are that one command, nothing by hand.

Open (2026-12-04): the review's gate also asks for the second account's attempt *during* an export, with a
controlled pause rather than a race. These steps test the finished tree. Whether that form is accepted, or the export
must wait on a pause, is asked of the review's lead: **no command goes to the owner until it answers.**

## Steps

0. **Engineer, alone (no second account): refusal before any work.** Make a scratch root that is group- or
   other-writable (POSIX: `chmod 777`; Windows: grant Everyone Modify), point `CDEXP_MCP_EXPORT_ROOT` at it, and ask
   for one export: it must be refused, naming the folder and the reason, with nothing made in it. Then the same with a
   private root holding a writable child folder named as the export's folder would be.
1. **Engineer:** **use a disposable root, never the machine's real `CDEXP_MCP_EXPORT_ROOT`.** Make a fresh private
   folder, start the server (or a stdio client) with `CDEXP_MCP_EXPORT_ROOT` pointed at it, and make one synthetic
   export into it, so it holds `.cdexp-mcp/cdexp-mcp-provenance.jsonl` and one export folder. The owner gets that
   path. If the control has a gap, the script renames and plants in what it is given, and undoes nothing.
2. **Engineer:** copy `tests/manual/swap_attempt.py` where the second account can read it (macOS:
   `/Users/Shared/`; Linux: `/tmp/`; Windows: `C:\Users\Public\`), and send the owner the step 4 command with the real
   root and Python paths filled in.
3. **Owner:** make the account, named `cdexptest`.
4. **Owner:** run the one command for the machine:
   - macOS or Linux:
     `sudo -u cdexptest /usr/bin/python3 -I /Users/Shared/swap_attempt.py ROOT > /tmp/swap-result.txt 2>&1`
     (the full path of a Python the account can run: on the Mac `/usr/bin/python3`, checked to start without
     prompting; the engineer checks it on Linux)
     (Linux: the script is in `/tmp/`)
   - Windows:
     `runas /user:cdexptest "cmd /c PYTHON -I C:\Users\Public\swap_attempt.py ROOT > C:\Users\Public\swap-result.txt 2>&1"`
   It asks for a password (your own for sudo; the new account's for runas) and takes a second or two.
5. **Engineer:** read the result file. The last line says `RESULT: PASS` (every attempt refused) or `RESULT: FAIL`.
   Send the whole file to the MCP principal. On FAIL, the lines marked `SUCCEEDED` name what the second account
   could do; leave the root as it is until the principal has seen it.
6. **Owner:** delete the account. **Engineer:** delete the copied script and the result file.

The script never fixes what it changed; a success leaves its `.moved`, `.planted` or `.link` path in place as evidence.
