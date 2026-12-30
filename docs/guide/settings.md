# Settings

Settings are environment variables of the server. Give each with `-e NAME=value` when you add the server to your client ([Set up](setup.md), step 5). To change one in Claude Code, remove the server with `claude mcp remove clouddiskexplorer -s user`, add it again, and start a new session.

The server's tools cannot change them. (An agent that you also let run commands on your computer could, as it could change your other files.) Export, carving, notes and secrets are off until you turn them on.

| Setting | What it does | If not set |
|---|---|---|
| `CDEXP_MCP_CDEXP` | The full path of the `cdexp` program | `cdexp` from your `PATH` |
| `CDEXP_MCP_EXPORT_ROOT` | An existing folder, by its full path, that agents may export into. Only your account may have access to it. See [Export and provenance](export.md) | Agents cannot export |
| `CDEXP_MCP_CARVE` | `1` lets agents recover files by their content with PhotoRec. It needs the export folder too | Refused |
| `CDEXP_MCP_CASE_WRITE` | `1` lets agents add notes and bookmarks to the case that is open in `cdexp`. Each is marked as an agent's, and none can be taken back | Agents can only read them |
| `CDEXP_MCP_HIDE_SOURCES` | `1` hides from the agent where each disk came from, and the case details in an image, for an examination that must be blind | Shown |
| `CDEXP_MCP_SECRET_PREFIX` | How the 1Password references that agents may use must begin. See [Secrets](secrets.md) | Secrets are off |
| `CDEXP_MCP_OP` | The program that reads 1Password. See [Secrets](secrets.md) | `~/.local/bin/op-agents` |
| `CDEXP_MCP_STATE_DIR` | A folder, by its full path, for the record of the job numbers given out. Give all servers on one computer the same one, and do not delete the record | `.clouddiskexplorer-mcp` in your home folder |
| `CDEXP_CONFIG`, `CDEXP_CACHE` | Where `cdexp` keeps its saved disks and keys, and its cache and indexes | `cdexp`'s own folders |
