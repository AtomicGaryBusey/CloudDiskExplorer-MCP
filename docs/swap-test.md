# Cross-account swap test of a private export root

Security review H2/H3. Owner decision, 2026-12-04: a throwaway standard (not admin) account on each machine, made
and deleted by the owner by hand. No Claude session gets admin rights for it or runs an elevated command.

Who does what: the platform engineer prepares (steps 1-2) and reads the result (step 5); the **owner** runs one
command as the second account (step 4). The second account's actions are that one command, nothing by hand.

## Steps

1. **Engineer:** make one export with this server into the machine's `CDEXP_MCP_EXPORT_ROOT`, so the root holds
   `.cdexp-mcp/cdexp-mcp-provenance.jsonl` and one export folder.
2. **Engineer:** copy `tests/manual/swap_attempt.py` where the second account can read it (macOS:
   `/Users/Shared/`; Linux: `/tmp/`; Windows: `C:\Users\Public\`), and send the owner the step 4 command with the real
   root and Python paths filled in.
3. **Owner:** make the account, named `cdexptest`.
4. **Owner:** run the one command for the machine:
   - macOS or Linux:
     `sudo -u cdexptest python3 -I /Users/Shared/swap_attempt.py ROOT > /tmp/swap-result.txt 2>&1`
     (Linux: the script is in `/tmp/`)
   - Windows:
     `runas /user:cdexptest "cmd /c PYTHON -I C:\Users\Public\swap_attempt.py ROOT > C:\Users\Public\swap-result.txt 2>&1"`
   It asks for a password (your own for sudo; the new account's for runas) and takes a second or two.
5. **Engineer:** read the result file. The last line says `RESULT: PASS` (every attempt refused) or `RESULT: FAIL`.
   Send the whole file to the MCP principal. On FAIL, the lines marked `SUCCEEDED` name what the second account
   could do; leave the root as it is until the principal has seen it.
6. **Owner:** delete the account. **Engineer:** delete the copied script and the result file.

The script never fixes what it changed; a success leaves its `.moved`, `.planted` or `.link` path in place as evidence.
