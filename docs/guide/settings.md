# Settings

A setting is an environment variable of the server. To give a setting, add the server to your client with the setting as `-e NAME=value`. Refer to step 5 of [Set-up](setup.md).

To change a setting in Claude Code:

1. Run `claude mcp remove clouddiskexplorer -s user`.
2. Add the server again with the new setting.
3. Start a new session.

The tools of the server cannot change the settings. But if you let an agent run commands on your computer, the agent can change them with a command.

| Setting | Function | If you do not set it |
|---|---|---|
| `CDEXP_MCP_CDEXP` | The full path of the `cdexp` program | The server uses the `cdexp` that is on your `PATH` |
| `CDEXP_MCP_EXPORT_ROOT` | The full path of the export folder. The folder must be there before you start the server, and no other account can have permission to change it. Refer to [Export and provenance](export.md) | Agents cannot export |
| `CDEXP_MCP_CARVE` | `1` lets agents recover files from their contents with the program PhotoRec. The export folder is also necessary | Agents cannot do this |
| `CDEXP_MCP_CASE_WRITE` | `1` lets agents add notes and bookmarks to the open case. Each one shows that an agent wrote it. You cannot remove them | Agents can only read the notes and bookmarks |
| `CDEXP_MCP_HIDE_SOURCES` | `1` does not let the agent see the address of a disk or the data about the case in a disk image. The agent also cannot read the notes of the open case. If the agent must not know which case it examines, use this setting | The agent can see this data |
| `CDEXP_MCP_SECRET_PREFIX` | The first part that each reference of a secret must have. Refer to [Secrets](secrets.md) | Agents cannot use secrets |
| `CDEXP_MCP_OP` | The full path of the program that reads 1Password. Refer to [Secrets](secrets.md) | The server uses `~/.local/bin/op-agents` |
| `CDEXP_MCP_KEEPASS_DB` | The full path of the KeePass database for secrets. Refer to [Secrets](secrets.md) | Agents cannot use secrets from KeePass |
| `CDEXP_MCP_KEEPASS_KEY` | The full path of the key file that opens the KeePass database | Agents cannot use secrets from KeePass |
| `CDEXP_MCP_KEEPASS_CLI` | The full path of the program `keepassxc-cli` of KeePassXC | The server looks in the usual folders of macOS and Linux. On Windows, this setting is necessary |
| `CDEXP_MCP_STATE_DIR` | The full path of the folder for the record of analysis numbers. Use the same folder for all servers on one computer. Do not delete the record | The server uses `.clouddiskexplorer-mcp` in your home folder |
| `CDEXP_ALLOW_SLEEP` | `1` lets the computer go to sleep automatically while the agent waits for a tool, and during the work of `cdexp`. | macOS and Windows do not go to sleep automatically while the agent waits for a tool for more than one minute. `cdexp` 0.1.2 and later versions do the same for their work |
| `CDEXP_CONFIG`, `CDEXP_CACHE` | The folders where `cdexp` keeps its saved disks and keys, and its cache | `cdexp` uses its usual folders |
