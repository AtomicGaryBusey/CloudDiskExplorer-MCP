# Set-up

You install two programs, each in its own folder: `cdexp` and the server.

## Before you start

Make sure that you have these items:

- A computer with macOS, Linux or Windows 11 (x64 or ARM64). We did the Linux tests on ARM64 and x64 computers with Ubuntu.
- Python 3.13, [uv](https://docs.astral.sh/uv/), and Git 2.34 or newer.
- On Windows 11 ARM64: the ARM64 version of Python 3.13 from [the Python downloads for Windows](https://www.python.org/downloads/windows/). The commands on this page can use an x64 version of Python if it is the only one on the computer.
- A client for the Model Context Protocol (MCP). We did tests with Claude Code only. The server uses MCP through standard input and output, thus other clients can possibly operate with it.

## 1. Select a version

The newest release of the server is 0.1.1. Its tag is `v0.1.1`. Use it with `cdexp` at the tag `stable-20270101b`, which is `cdexp` 0.1.2. The commands on this page use these two tags. The [releases page](https://github.com/AtomicGaryBusey/CloudDiskExplorer-MCP/releases) shows what is new in each release, and its known limits.

Between releases, there are named pairs. A named pair is one version of the server and one version of `cdexp` that passed our tests together. The [record of named pairs](../stable-builds.md) shows them all. The newest pair is at the top. To use a named pair, replace the two tags in the commands with the two tags of that pair.

## 2. Download the two programs

```sh
git clone https://github.com/AtomicGaryBusey/CloudDiskExplorer.git cdexp-stable
git clone https://github.com/AtomicGaryBusey/CloudDiskExplorer-MCP.git mcp-stable
```

## 3. Examine the signatures

One key signs the two tags.

1. Show the fingerprint of the key:

   ```sh
   ssh-keygen -lf mcp-stable/release/release-key.pub
   ```

2. Make sure that the fingerprint is `SHA256:Wdw9PQcnFniw/nfIN73US0pE2BzCv8lWhr6ef0jxqtU`.
3. Make a copy of the list of signers. A subsequent update cannot change this copy.

   ```sh
   cp mcp-stable/release/allowed_signers cdexp-allowed-signers
   ```

4. Examine the two tags with the copy:

   ```sh
   git -C mcp-stable -c gpg.ssh.allowedSignersFile="$PWD/cdexp-allowed-signers" tag -v v0.1.1
   git -C cdexp-stable -c gpg.ssh.allowedSignersFile="$PWD/cdexp-allowed-signers" tag -v stable-20270101b
   ```

5. Make sure that each command shows `Good "git" signature for cdexp-release`.
6. If a command does not show this text, stop. Do not install that version.

## 4. Install the two programs

On macOS and Linux, use these commands:

```sh
git -C cdexp-stable checkout stable-20270101b
cd cdexp-stable
python3.13 -m venv .venv
.venv/bin/pip install --only-binary :all: --require-hashes -r requirements.lock
.venv/bin/pip install --no-deps -e .
.venv/bin/cdexp doctor
cd ..

git -C mcp-stable checkout v0.1.1
cd mcp-stable
uv sync --frozen --no-dev
cd ..
```

On Windows, make these two changes:

- Replace `python3.13 -m venv .venv` with `py -3.13 -m venv .venv`.
- Replace `.venv/bin/` with `.venv\Scripts\`.

The command `cdexp doctor` shows which other programs `cdexp` found. Some of them can be missing. Each one is necessary only for the disks or files that the command shows with it.

## 5. Add the server to Claude Code

Use full paths in these commands.

On macOS and Linux:

```sh
claude mcp add --scope user clouddiskexplorer \
  -e CDEXP_MCP_CDEXP=/full/path/cdexp-stable/.venv/bin/cdexp \
  -- /full/path/mcp-stable/.venv/bin/clouddiskexplorer-mcp
```

On Windows, on one line:

```powershell
claude mcp add --scope user clouddiskexplorer -e CDEXP_MCP_CDEXP=C:\full\path\cdexp-stable\.venv\Scripts\cdexp.exe -- C:\full\path\mcp-stable\.venv\Scripts\clouddiskexplorer-mcp.exe
```

To change a setting, add one more `-e` to the command. For example, a setting lets agents export files. Refer to [Settings](settings.md).

1. Run `claude mcp get clouddiskexplorer`.
2. Make sure that it shows that the server is connected.
3. Start a new session of Claude Code. A session that was open before does not have the server.

## 6. Add a disk

1. Add the disk to `cdexp`. An agent cannot do this step.

   ```sh
   /full/path/cdexp-stable/.venv/bin/cdexp add web01 /cases/web01.vhd
   ```

2. Give the agent a task. For example: "Use Cloud Disk Explorer to examine the disk web01. Tell me what is on it."

For a large volume, the first index can be a long task.

On macOS, the privacy settings can prevent access to files in the Desktop, Documents and Downloads folders, and on removable disks. The error message is "Operation not permitted". Keep the disk images in a different folder. Alternatively, in **System Settings** > **Privacy & Security**, give access to the app that starts the server. Then start that app again.

## Install a new version

1. Select the new release or the new named pair.
2. In the two folders, run `git fetch --tags origin`.
3. Examine the two signatures with the copy of the list of signers. Refer to step 3 of this page.
4. Close all sessions that use the server. Windows cannot replace a program that is in operation.
5. Do step 4 of this page again with the new tags. Do not make the `.venv` folder again.
6. Start a new session.
7. Tell the agent to use `cdexp_server_info`. Make sure that it shows the new version or the new tag of the server. For a release, the tag is empty.

To install the version before it again, use the same procedure with the two tags of that version.
