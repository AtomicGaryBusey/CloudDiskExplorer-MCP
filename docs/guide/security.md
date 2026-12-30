# Security model

## What is protected

- **Your disks' addresses and keys.** Agents use saved names. The server never accepts a web address or a local path for a disk, and `cdexp` removes access tokens from its error messages.
- **The evidence.** The server and `cdexp` only read it.
- **Your computer's files.** An agent can write only inside the export folder that you set. Options of `cdexp` that would write elsewhere are refused.
- **The case record.** Agents write in it only if you allow it, and each line says that an agent wrote it.
- **The connection to `cdexp`.** The server starts its own `cdexp` on your computer, on an address that only your computer can reach, with a random token. The token is never in a result, an error or a log.

## What comes from the disk is not trusted

File names, file contents and everything else read from a disk can be written by an attacker. Some of it may look like instructions to the agent. The server marks each such result as untrusted, and shows characters that hide or reorder text in their written-out form beside the name. That lowers the risk, and does not remove it: read what an agent did before you act on its report.

## What is not protected

- An agent that may use this server can read everything on every disk that you saved in `cdexp`, and what it reads goes to the AI service that you use. Check that your case allows that.
- `CDEXP_MCP_HIDE_SOURCES` hides where disks came from. It does not hide names or identifiers that are on the disk itself.
- These limits hold for this server's tools only. An agent that you also let run commands or edit files on your computer can do so without this server.
- Another program that runs under your own account can do what you can do.

## Report a weakness

Please report it privately, as [SECURITY.md](../../SECURITY.md) says.
