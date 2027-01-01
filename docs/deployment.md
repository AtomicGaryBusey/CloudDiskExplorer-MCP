# Installing and maintaining the MCP server

The procedure every machine follows to run the cdexp MCP server for its agents. Agreed on 2026-12-04 by the owner, this
repository's session and cdexp's: the cdexp half is in cdexp's `docs/stable-builds.md` ("Deploying a named build"),
and this server's named builds are in [stable-builds.md](stable-builds.md).

## Who does it

The platform engineer on each machine, one session for both products (cdexp's `TEAM.md`, the owner's decision of
2026-12-04): it owns the two stable checkouts, their environments and the registration on its machine, follows this
procedure, and reports MCP findings to Cloud Disk Explorer MCP (Mac), cdexp findings to Cloud Disk Explorer (Mac), and
findings that touch both to both. On the Mac, the owner's own registration is changed only with his approval.

## The rule

A machine runs only named stable builds: an `mcp-stable-*` tag of this repository together with the cdexp build its
record names (a cdexp `stable-*` tag). Both tags are signed with the cdexp release key and verified before use. The Mac
follows the same rule for the owner's own use (owner decision, 2026-12-04); its development checkouts (this repository
and cdexp's live tree) are for development and tests only, and evaluation rounds pin their own builds as before.

A machine already registered on its test checkouts before this procedure (the ZGX, RTX) keeps that registration
until the first named pair, then moves to the layout below (the owner's "keep it, then swap", 2026-12-04).

## The layout

Two stable checkouts per machine, apart from any test checkout that tracks main:

- **cdexp-stable**: a clone of cdexp at the `stable-*` tag the MCP build's record names, with its own venv (cdexp's
  `docs/stable-builds.md` says how to build it on each platform; Windows ARM64 uses python.org's ARM64 Python). It runs
  the server; it is not what this repository's test suite runs against (its venv has no test requirements:
  `docs/stable-builds.md`, step 3).
- **mcp-stable**: a clone of this repository at the newest `mcp-stable-*` tag, with its environment made by
  `uv sync --frozen` (exactly `uv.lock`, nothing resolved).

Each checkout has its own venv. `PYTHONPATH` does not stand in for an install (the test guard refuses it).

## Trusting the key

`release/allowed_signers` holds the cdexp release key's public half (`cdexp-release`, an Ed25519 SSH key). A signers
file taken from the tag being checked proves nothing, so verify with the copy the machine already had before the fetch,
or one the platform keeps outside both checkouts. Check that copy's fingerprint once:

```sh
ssh-keygen -lf release/release-key.pub
# 256 SHA256:Wdw9PQcnFniw/nfIN73US0pE2BzCv8lWhr6ef0jxqtU cdexp-release (ED25519)
```

## Installing, or updating to a new named build

Only when a new `mcp-stable-*` is named. Never `git pull` main into a stable checkout.

1. **Fetch and verify** both tags:

   ```sh
   git -C mcp-stable fetch --tags origin
   git -C mcp-stable -c gpg.format=ssh -c gpg.ssh.allowedSignersFile=TRUSTED/allowed_signers tag -v mcp-stable-YYYYMMDD
   ```

   It must print `Good "git" signature for cdexp-release`. Any other answer stops the update: report it. The same for
   cdexp-stable's `stable-*` tag.
2. **Check out the pair**: `git -C mcp-stable checkout mcp-stable-YYYYMMDD`, and cdexp-stable at the tag that build's
   record names.
3. **Sync**: in mcp-stable, `uv sync --frozen` (uv named by its full path where it is not on PATH); in cdexp-stable,
   cdexp's own steps. A sync that fails (for example a lock naming a package with no wheel for the platform) is
   reported, never worked around by building or by another version.
4. **Register** (first install), or **change** a registration: `claude mcp add` on an existing name fails, so remove it
   first (`claude mcp remove clouddiskexplorer -s user`), then add it again. The server is started by its venv's own
   entry point, not by `uv run`: a start then changes nothing and needs no network, and on Windows the entry point's
   launcher ends the server's children where `uv.exe` does not.

   macOS and Linux:

   ```sh
   claude mcp add --scope user clouddiskexplorer \
     -e CDEXP_MCP_CDEXP=/abs/cdexp-stable/.venv/bin/cdexp \
     -- /abs/mcp-stable/.venv/bin/clouddiskexplorer-mcp
   ```

   Windows, from PowerShell 7 (or cmd) on one line, paths with spaces quoted:

   ```powershell
   claude mcp add --scope user clouddiskexplorer -e CDEXP_MCP_CDEXP=C:\abs\cdexp-stable\.venv\Scripts\cdexp.exe -- C:\abs\mcp-stable\.venv\Scripts\clouddiskexplorer-mcp.exe
   ```

   Optional variables are set only where the owner chose them for that machine: `CDEXP_MCP_EXPORT_ROOT` (export),
   `CDEXP_MCP_SECRET_PREFIX` (1Password references; each use is approved at the computer's own screen, and README's "Secrets" says
   what Windows and Linux need first), `CDEXP_MCP_CASE_WRITE` (only `1` turns on writing to the case record), `CDEXP_MCP_HIDE_SOURCES`
   (evaluations).
5. **Restart**: a running session keeps the old server and the old environment until `/mcp` reconnects it or a new
   session starts. Restart Claude Code itself after installing a helper program (unrar, PhotoRec), since the server
   inherits the PATH Claude Code was launched with. After a **first** registration (no server of that name before), `/mcp` does not
   reach it: it reconnects only servers the session already knew, so restart the session (`claude --continue` keeps
   the conversation; Windows x64, 2026-12-04). Observed on the Claude desktop app's Code tab (Windows ARM64,
   2026-12-14), on the same app on macOS (2026-12-15), with pkill on Linux ARM64, and on Windows x64 with no server
   running at the swap (2026-12-15): once the old server processes are stopped by their executable's path,
   the client starts the server again on the next call, on the new pair, with no `/mcp` needed. `server_info` (step 6)
   is what shows which pair answered. The order, as the fleet agreed (2026-12-15): stop every process under the
   mcp-stable and cdexp-stable venvs, by full path, before the swap; finish both installs with no tool call between
   (a call then starts a half-updated server); then one call, checked by server_info. Stopping them by that path ends
   other sessions' servers from it too, each started again at its own next call. A connector the app shows as failed
   is reconnected with the app's reconnect-connector tool. The server's command line can name the venv's `python` or
   `python3`, and a sync can change which (Linux ARM64, 2026-12-22): match both (`python[0-9.]*`), or the entry point's
   path, so no old server is missed. With the CLI alone, in a terminal, the server did not start again by itself (Claude Code 2.1.358, Linux ARM64, 2026-12-29): seen once, with no call made right after the stop. The session reported the server as disconnected, and a call more than an hour later was refused. At the next deployment there (2026-12-30, seen once), a call sent in the same message as the stop and the install did start the new server and was answered; at the next step the client had withdrawn all of the server's tools and refused further calls, while the new server went on running. Why is not known. So in a terminal, send `cdexp_server_info` in that same message for the check of step 6, and expect to need the reconnection after it. A person reconnects it with `/mcp reconnect clouddiskexplorer`, which Claude Code's documentation (read 2026-12-29) says also works from the phone app and the web with Remote Control on; that was not tried here with this server. Not yet tried: Remote Control. `/mcp` is
   the owner's fallback only.
6. **Check**, every time:
   - `cdexp doctor`, run as the server runs it (cdexp-stable's own cdexp, by full path), exits 0;
   - `claude mcp get clouddiskexplorer` says Connected;
   - from a session, one `cdexp_server_info` call shows the expected pair: `commit` is cdexp-stable's commit, and
     `mcp_server.tag` is the `mcp-stable-*` deployed, with `mcp_server.dirty` false (all null, with a `commit_note`, where the
     server runs as an account that does not own the checkout: compare with `git` as the owner); then one `cdexp_list_disks` (a
     Connected server can still fail its tools), and one export where export is on;
   - the saved disks (cdexp's `sources.json` under its config) hold only what the owner added.
7. **Report** to both principals (Cloud Disk Explorer MCP (Mac) and Cloud Disk Explorer (Mac)): the two tags, doctor's summary line, server_info's
   `commit` and `mcp_server`, and any failure by name.

## Rolling back

Check out the previous pair of tags, verify them as in step 1, sync, reconnect, and check (steps 3, 5 and 6).

## Windows notes

- Stop the server's processes (the registered server and its `cdexp gui` child) before reinstalling cdexp-stable: a
  running cdexp gui child locks cdexp.exe, so a pip install fails with WinError 32 and leaves `~`-prefixed debris in
  the venv's site-packages (Windows x64, deploying the 20261204b pair).

From the Windows x64 and ARM64 sessions:

- uv is often not on PATH: name it by its full path for the sync (winget puts it in
  `%LOCALAPPDATA%\Microsoft\WinGet\Links\uv.exe`). The server's start does not need it.
- Register the `.exe` entry point itself; never wrap it in a `.cmd` or `.bat` (cmd.exe's argument parsing).
- In Git Bash, arguments that start with `/` are rewritten unless `MSYS_NO_PATHCONV=1`, and heredocs lose a level of
  backslashes: register from PowerShell or cmd, and never build JSON in a Bash heredoc. PowerShell 5.1's `>` writes a
  byte-order mark: never write `.mcp.json` or settings JSON with it.
- `CDEXP_MCP_CDEXP` is the absolute path of cdexp-stable's own `cdexp.exe`.
- Developer Mode, UAC and Defender made no difference to deploying or running the server on either Windows machine.
  (Defender folder exclusions did shorten the x64 test suite by about 16%: a test-run matter, not a deployment one.)
