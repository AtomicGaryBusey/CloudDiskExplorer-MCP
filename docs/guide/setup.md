# Set up

You need two programs, each in its own folder: `cdexp`, and this server.

## What you need

- macOS, Linux or Windows 11 (x64 or ARM64). Linux was tested on ARM64.
- Python 3.13, [uv](https://docs.astral.sh/uv/) and Git 2.34 or later.
- An MCP client. Claude Code is the only one this server was tested with. The server speaks MCP over stdio, so other clients should work, but none was tested.

## 1. Choose a named pair

Install a named build of the server with the `cdexp` build that it was tested with. [stable-builds.md](../stable-builds.md) lists the named builds, newest first. Each entry gives the server's tag (`mcp-stable-` and a date) and the `cdexp` tag (`stable-` and a date).

The commands below use `mcp-stable-YYYYMMDD` and `stable-YYYYMMDD`. Put the two tags of one entry in their place.

## 2. Get both programs

```sh
git clone https://github.com/AtomicGaryBusey/CloudDiskExplorer.git cdexp-stable
git clone https://github.com/AtomicGaryBusey/CloudDiskExplorer-MCP.git mcp-stable
```

## 3. Check the signatures

Both tags are signed with one key. Check the key's fingerprint first:

```sh
ssh-keygen -lf mcp-stable/release/release-key.pub
```

It must show `SHA256:Wdw9PQcnFniw/nfIN73US0pE2BzCv8lWhr6ef0jxqtU`. Then copy the list of signers out of the checkout, so that a later update cannot replace it, and check both tags with the copy:

```sh
cp mcp-stable/release/allowed_signers cdexp-allowed-signers
git -C mcp-stable -c gpg.ssh.allowedSignersFile="$PWD/cdexp-allowed-signers" tag -v mcp-stable-YYYYMMDD
git -C cdexp-stable -c gpg.ssh.allowedSignersFile="$PWD/cdexp-allowed-signers" tag -v stable-YYYYMMDD
```

Each must say `Good "git" signature for cdexp-release`. If one does not, stop: do not install it.

## 4. Install

macOS and Linux:

```sh
git -C cdexp-stable checkout stable-YYYYMMDD
cd cdexp-stable
python3.13 -m venv .venv
.venv/bin/pip install --only-binary :all: --require-hashes -r requirements.lock
.venv/bin/pip install --no-deps -e .
.venv/bin/cdexp doctor
cd ..

git -C mcp-stable checkout mcp-stable-YYYYMMDD
cd mcp-stable
uv sync --frozen
cd ..
```

On Windows, use `py -3.13 -m venv .venv`, and `.venv\Scripts\` in place of `.venv/bin/`.

`cdexp doctor` lists what `cdexp` found. A program that it calls missing is needed only for the kind of disk or file it names.

## 5. Add it to Claude Code

Use full paths. On macOS and Linux:

```sh
claude mcp add --scope user clouddiskexplorer \
  -e CDEXP_MCP_CDEXP=/full/path/cdexp-stable/.venv/bin/cdexp \
  -- /full/path/mcp-stable/.venv/bin/clouddiskexplorer-mcp
```

On Windows, on one line:

```powershell
claude mcp add --scope user clouddiskexplorer -e CDEXP_MCP_CDEXP=C:\full\path\cdexp-stable\.venv\Scripts\cdexp.exe -- C:\full\path\mcp-stable\.venv\Scripts\clouddiskexplorer-mcp.exe
```

`claude mcp get clouddiskexplorer` must then say that it is connected. A Claude Code session that was open before does not have the server: start a new one.

To let agents export files, or to change another setting, add it here with one more `-e`. See [Settings](settings.md).

## 6. Add a disk, and ask

You add disks, not the agent:

```sh
/full/path/cdexp-stable/.venv/bin/cdexp add web01 /cases/web01.vhd
```

Then ask, for example: "Use Cloud Disk Explorer to look at the disk web01. What is on it?" The first index of a large volume can take a long time.

## Update

1. Choose the new pair, and run `git fetch --tags origin` in both folders.
2. Check both signatures with the copy of the signers that you made in step 3.
3. Close the sessions that use the server. On Windows this is required: a program that is running cannot be replaced.
4. Do step 4 again with the new tags. The `venv` command is not needed again.
5. Start a new session, and ask the agent for `cdexp_server_info`. It shows the tag of the server and the commit of `cdexp`.

To go back, do the same with the two tags of the earlier pair.
